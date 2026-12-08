"""Grid-aware data-center load flexibility on measured 2025 Southern Company hourly demand."""
import argparse
import csv
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
from scipy.optimize import linprog
from scipy.sparse import coo_matrix, csr_matrix, vstack

import efficiency
import model

ROOT = Path(__file__).resolve().parent
GRID_CSV = ROOT / "data" / "soco_2025_hourly.csv"
EASTERN = ZoneInfo("America/New_York")

# ---- Inputs (sourced) ----
CO2_T_PER_MWH = {"coal": 2.31 * 0.453592, "gas": 0.96 * 0.453592,
             "oil": 2.46 * 0.453592}   # EIA FAQ 74: U.S. 2023 CO2 per kWh generated, by fuel
OPENAI_DR_GW = 1.0                     # Georgia Power, Jul 2026: "up to 1,000 MW of flexible demand response"

# ---- Assumptions ----
FLEX_SHARE = 0.20                      # share of facility load that may be deferred
DEADLINE_H = 4                         # maximum deferral
THRESHOLD_PCT = 95                     # trailing 30-day demand percentile that triggers deferral
RHO_AT_CONTRACT = 0.6                  # fabric uplink utilization when the facility draws its contract
METHODS = ("none", "threshold", "day_ahead_forecast", "day_ahead_perfect", "offline_peak", "offline_carbon")
FUELS = {"coal": "Coal", "gas": "Natural Gas", "nuclear": "Nuclear", "oil": "All Petroleum Products",
         "hydro": "Hydropower Excluding Pumped Storage",
         "solar": "Solar without Integrated Battery Storage|Solar witho Integrated Battery Storage",
         "wind": "Wind without Integrated Battery Storage|Wind with Integrated Battery Storage",
         "storage": "Pumped Storage|Battery Storage|Other Energy Storage|Unknown Energy Storage",
         "other": "Other Fuel Sources|Unknown Fuel Sources|Geothermal"}   # exact EIA-930 column names
MISMATCH_GW = 3.0                      # fuel sum vs reported net generation; larger gaps are data errors


def extract(paths, ba="SOCO", output=GRID_CSV):
    """Reduce EIA-930 six-month BALANCE files to one balancing authority's hourly series in MW."""
    output, rows = Path(output), []
    for path in paths:
        with open(path, newline="") as stream:
            for r in csv.DictReader(stream):
                if r["Balancing Authority"] != ba:
                    continue
                r = {" ".join(k.split()): v.replace(",", "") for k, v in r.items()}
                value = lambda k: float(r[k]) if r.get(k) else 0.0
                fuel_cols = {k.removeprefix("Net Generation (MW) from ").removesuffix(" (Adjusted)"): k
                             for k in r if k.startswith("Net Generation (MW) from ") and k.endswith(" (Adjusted)")}
                row = {"utc_end": datetime.strptime(r["UTC Time at End of Hour"], "%m/%d/%Y %I:%M:%S %p")
                       .strftime("%Y-%m-%dT%H:00Z"),
                       "demand_mw": value("Demand (MW) (Adjusted)"),
                       "forecast_mw": value("Demand Forecast (MW)"),
                       "net_generation_mw": value("Net Generation (MW) (Adjusted)")}
                for fuel, names in FUELS.items():
                    row[f"{fuel}_mw"] = sum(value(fuel_cols[n]) for n in names.split("|") if n in fuel_cols)
                rows.append(row)
    rows.sort(key=lambda r: r["utc_end"])
    if len({r["utc_end"] for r in rows}) != len(rows):
        raise ValueError("Duplicate hours in EIA-930 extract")
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    return len(rows)


def load_grid(path=GRID_CSV):
    """Hourly series in GW with Eastern hour-beginning times, average and marginal CO2 intensity."""
    with Path(path).open(newline="") as stream:
        rows = list(csv.DictReader(stream))
    utc = [datetime.strptime(r["utc_end"], "%Y-%m-%dT%H:00Z").replace(tzinfo=timezone.utc) for r in rows]
    if any(b - a != timedelta(hours=1) for a, b in zip(utc, utc[1:])):
        raise ValueError("Hourly grid data must be consecutive")
    g = {k: np.array([float(r[k]) for r in rows]) / 1000 for k in rows[0] if k.endswith("_mw")}
    # EIA-930 stamps each hour by its UTC end; label it by its Eastern start (DST-safe).
    local = [(t - timedelta(hours=1)).astimezone(EASTERN) for t in utc]
    # Repair hours whose fuel mix is far from net generation by interpolating the series that jump.
    fuels = [f"{f}_mw" for f in FUELS]
    bad = np.abs(sum(g[f] for f in fuels) - g["net_generation_mw"]) > MISMATCH_GW
    good = np.flatnonzero(~bad)
    for f in fuels + ["net_generation_mw", "demand_mw"]:
        fill = np.interp(np.flatnonzero(bad), good, g[f][good])
        g[f][bad] = np.where(np.abs(g[f][bad] - fill) > MISMATCH_GW, fill, g[f][bad])
    # Missing forecast hours fall back to the previous day's demand.
    fc = g["forecast_mw"].copy()
    for t in np.flatnonzero(fc <= 0):
        fc[t] = g["demand_mw"][t - 24] if t >= 24 else g["demand_mw"][t]
    fossil = g["coal_mw"] + g["gas_mw"] + g["oil_mw"]
    co2 = sum(g[f"{f}_mw"] * CO2_T_PER_MWH[f] for f in CO2_T_PER_MWH)
    grid = {"local": local, "hour": np.array([t.hour for t in local]),
            "month": np.array([t.month for t in local]), "demand": g["demand_mw"], "forecast": fc,
            "aef": co2 / g["net_generation_mw"], "fossil": fossil, "co2": co2, "repaired_hours": int(bad.sum()), **g}
    grid["mef"], grid["mef_bins"] = marginal_factors(grid)
    return grid


def season(month):
    return ("winter", "spring", "summer", "fall")[(month % 12) // 3]


def marginal_factors(grid):
    """Slope of hourly CO2 changes on fossil generation changes by season and hour (Siler-Evans et al. 2012)."""
    d_co2, d_gen = np.diff(grid["co2"]), np.diff(grid["fossil"])
    seasons = np.array([season(m) for m in grid["month"]])
    mef, bins = np.zeros(len(grid["co2"])), []
    for s in ("winter", "spring", "summer", "fall"):
        for h in range(24):
            mask = (seasons[1:] == s) & (grid["hour"][1:] == h)
            fit, cov = np.polyfit(d_gen[mask], d_co2[mask], 1, cov=True)
            slope = fit[0]
            value = float(np.clip(slope, CO2_T_PER_MWH["gas"], CO2_T_PER_MWH["coal"]))
            mef[np.flatnonzero(mask) + 1] = value
            bins.append({"season": s, "hour": h, "raw_slope_t_per_mwh": slope, "mef_t_per_mwh": value,
                         "standard_error_t_per_mwh": float(np.sqrt(cov[0, 0])), "observations": int(mask.sum())})
    mef[0] = mef[1]
    return mef, bins


def solve(jobs, base, grid, cap, carbon=None, peak_limit=None):
    """LP over divisible jobs (amount, earliest, latest): minimize the system peak, then fill valleys at it;
    with a carbon signal, minimize CO2 (optionally under a peak limit), then the peak at that CO2."""
    pairs = [(j, h) for j, (_, e, l) in enumerate(jobs) for h in range(e, l + 1)]
    n, T = len(pairs), len(base)
    j_idx = np.array([j for j, _ in pairs])
    h_idx = np.array([h for _, h in pairs])
    a_eq = coo_matrix((np.ones(n), (j_idx, np.arange(n))), shape=(len(jobs), n + 1)).tocsr()
    rows = np.concatenate([h_idx, T + h_idx, [T + t for t in range(T)]])
    cols = np.concatenate([np.arange(n), np.arange(n), np.full(T, n)])
    vals = np.concatenate([np.ones(2 * n), -np.ones(T)])
    a_ub = coo_matrix((vals, (rows, cols)), shape=(2 * T, n + 1)).tocsr()
    b_ub = np.concatenate([cap - base, -grid - base])
    b_eq = np.array([a for a, _, _ in jobs])

    def run(c, z_max, fixed=None):
        a, b = a_ub, b_ub
        if fixed is not None:
            a, b = vstack([a_ub, csr_matrix(fixed[0])]), np.r_[b_ub, fixed[1]]
        res = linprog(c, A_ub=a, b_ub=b, A_eq=a_eq, b_eq=b_eq,
                      bounds=[(0, None)] * n + [(None, z_max)], method="highs")
        if res.status != 0:
            raise RuntimeError(f"LP failed: {res.message}")
        return res.x

    if carbon is None:
        x = run(np.r_[np.zeros(n), 1.0], None)
        x = run(np.r_[grid[h_idx], 0.0], x[-1] + 1e-5)
    else:
        c = np.r_[carbon[h_idx], 0.0]
        x = run(c, peak_limit)
        x = run(np.r_[np.zeros(n), 1.0], peak_limit, (c, c @ x + 1e-6 * abs(c @ x) + 1e-6))
    load = base + np.bincount(h_idx, weights=x[:n], minlength=T)
    return load, [(j, h, v) for (j, h), v in zip(pairs, x[:n]) if v > 1e-9]


def offline(base, flex, deadline, grid, cap, carbon=None, peak_limit=None):
    T = len(flex)
    jobs = [(flex[i], i, min(T - 1, i + deadline)) for i in range(T)]
    return solve(jobs, base, grid, cap, carbon, peak_limit)


def day_ahead(base, flex, deadline, signal, cap):
    """Each day solve the peak LP on that day's forecast, commit the day and carry unfinished work forward.
    Tomorrow's forecast is not yet published, so hours past midnight reuse the signal from 24 h earlier."""
    T = len(base)
    load, allocs, backlog = base.copy(), [], []
    for t0 in range(0, T, 24):
        t1, end = min(T, t0 + 24), min(T, t0 + 24 + deadline)
        jobs = backlog + [[i, flex[i], min(T - 1, i + deadline)] for i in range(t0, t1)]
        window = base[t0:end].copy()
        window[t1 - t0:] += flex[t1:end]
        known = np.r_[signal[t0:t1], signal[t1 - 24:end - 24]]
        _, out = solve([(a, max(r, t0) - t0, l - t0) for r, a, l in jobs], window, known, cap)
        for j, h, v in out:
            if t0 + h < t1:
                load[t0 + h] += v
                allocs.append((jobs[j][0], t0 + h, v))
                jobs[j][1] -= v
        backlog = [job for job in jobs if job[1] > 1e-9]
        if any(job[2] < t1 for job in backlog):
            raise RuntimeError("Day-ahead schedule missed a deadline")
    return load, allocs


def events(actual, forecast, pct=THRESHOLD_PCT, history=720):
    """Hours whose day-ahead forecast exceeds the trailing 30-day percentile of observed demand."""
    return np.array([t >= 168 and forecast[t] > np.percentile(actual[max(0, t - history):t], pct)
                     for t in range(len(actual))])


def threshold(base, flex, deadline, actual, forecast, cap, pct=THRESHOLD_PCT):
    """Causal rule: defer new work during forecast events, otherwise run the backlog earliest deadline first."""
    T = len(base)
    load, allocs, backlog = base.copy(), [], []
    for t, event in enumerate(events(actual, forecast, pct)):
        backlog.append([t, flex[t], min(T - 1, t + deadline)])
        room = cap - load[t]
        for job in backlog:
            if job[2] == t or not event:
                run = job[1] if job[2] == t else min(job[1], room)
                if run > 0:
                    load[t] += run
                    room -= run
                    job[1] -= run
                    allocs.append((job[0], t, run))
        backlog = [j for j in backlog if j[1] > 1e-12]
    return load, allocs


def validate(load, allocs, base, flex, deadline, cap):
    """Check work conservation, release times, deadlines, hourly consistency and the facility cap."""
    T = len(base)
    done, executed = np.zeros(T), np.zeros(T)
    for r, h, v in allocs:
        if not r <= h <= min(T - 1, r + deadline) or v < -1e-9:
            raise AssertionError(f"Allocation {r}->{h} violates release time or deadline")
        done[r] += v
        executed[h] += v
    if not np.allclose(done, flex, atol=1e-6):
        raise AssertionError("Flexible work not conserved")
    if not np.allclose(load, base + executed, atol=1e-6) or load.max() > cap + 1e-6:
        raise AssertionError("Hourly load inconsistent or above the contract")


def network_energy_change(load, cap, energy_twh, pue):
    """Facility GWh/yr change in network energy when an N-1 reliable fabric tracks the schedule,
    relative to a flat schedule with the same energy. Traffic is assumed proportional to IT load."""
    cache = {}

    def power(p):
        rho = round(RHO_AT_CONTRACT * p / cap, 3)
        if rho not in cache:
            cache[rho] = efficiency.fabric(rho, 1.0, "n1_reliable")["power_w"]
        return cache[rho]

    ratio = sum(power(p) for p in load) / (len(load) * power(load.mean()))
    network_twh = efficiency.NETWORK_SHARE * energy_twh
    return 1000 * pue * network_twh * efficiency.ELIGIBLE_NETWORK * (ratio - 1)


def metrics(load, allocs, grid, cap):
    demand = grid["demand"]
    total = demand + load
    top = np.sort(total)[-100:].mean() - np.sort(demand)[-100:].mean()
    shifted = [(h - r, v) for r, h, v in allocs if h > r]
    moved = sum(v for _, v in shifted)
    return {"energy_twh": load.sum() / 1000, "system_peak_gw": total.max(),
            "incremental_peak_gw": total.max() - demand.max(), "top100_increment_gw": top,
            "peak_hour_eastern": grid["local"][int(total.argmax())].strftime("%Y-%m-%d %H:00"),
            "co2_average_mt": (load * grid["aef"]).sum() / 1000,
            "co2_marginal_mt": (load * grid["mef"]).sum() / 1000,
            "shifted_twh": moved / 1000, "mean_delay_h": sum(d * v for d, v in shifted) / moved if moved else 0.0}


def run_method(name, base, flex, deadline, grid, cap):
    if name == "none":
        load, allocs = base + flex, [(t, t, v) for t, v in enumerate(flex)]
    elif name == "threshold":
        load, allocs = threshold(base, flex, deadline, grid["demand"], grid["forecast"], cap)
    elif name == "day_ahead_forecast":
        load, allocs = day_ahead(base, flex, deadline, grid["forecast"], cap)
    elif name == "day_ahead_perfect":
        load, allocs = day_ahead(base, flex, deadline, grid["demand"], cap)
    elif name == "offline_peak":
        load, allocs = offline(base, flex, deadline, grid["demand"], cap)
    elif name == "offline_carbon":
        load, allocs = offline(base, flex, deadline, grid["demand"], cap, carbon=grid["aef"])
    else:
        raise ValueError(f"Unknown method {name}")
    validate(load, allocs, base, flex, deadline, cap)
    return load, allocs


def facility_load(energy_twh, flex_share, hours):
    # New data centers are modeled as flat around-the-clock loads (2025 IRP p. 36).
    p0 = energy_twh * 1000 / model.HOURS
    return np.full(hours, p0 * (1 - flex_share)), np.full(hours, p0 * flex_share)


def compare(grid, energy_twh, cap, flex_share=FLEX_SHARE, deadline=DEADLINE_H, methods=METHODS, pue=model.PUE):
    rows, loads = [], {}
    base, flex = facility_load(energy_twh, flex_share, len(grid["demand"]))
    for name in methods:
        load, allocs = run_method(name, base, flex, deadline, grid, cap)
        loads[name] = load
        rows.append({"method": name, "contract_gw": cap, "flex_share": flex_share, "deadline_h": deadline,
                     **metrics(load, allocs, grid, cap),
                     "network_delta_gwh": network_energy_change(load, cap, energy_twh, pue)})
    return rows, loads


def pareto(grid, energy_twh, cap, points=9):
    """Epsilon-constraint frontier: minimum CO2 for each allowed system peak, under the hourly
    average and the binned marginal emission signals."""
    base, flex = facility_load(energy_twh, FLEX_SHARE, len(grid["demand"]))
    low = offline(base, flex, DEADLINE_H, grid["demand"], cap)[0]
    rows = []
    for signal in ("aef", "mef"):
        high = offline(base, flex, DEADLINE_H, grid["demand"], cap, carbon=grid[signal])[0]
        lo, hi = (grid["demand"] + low).max(), (grid["demand"] + high).max()
        for limit in np.linspace(lo + 1e-4, max(hi, lo + 1e-4), points):
            load, allocs = offline(base, flex, DEADLINE_H, grid["demand"], cap, grid[signal], limit)
            validate(load, allocs, base, flex, DEADLINE_H, cap)
            rows.append({"signal": signal, "peak_limit_gw": limit, **metrics(load, allocs, grid, cap)})
    return rows


def peak_width(demand, local, days=5, band=0.97):
    """Mean hours within 3% of the daily maximum on the highest-demand days; sharp peaks are easier to
    avoid with short deferrals than broad plateaus."""
    by_day = {}
    for d, t in zip(demand, local):
        by_day.setdefault(t.date(), []).append(d)
    top = sorted(by_day.values(), key=max)[-days:]
    return float(np.mean([sum(v >= band * max(day) for v in day) for day in top]))


def monthly(grid, loads):
    flagged = events(grid["demand"], grid["forecast"])
    starts = np.flatnonzero(flagged & ~np.r_[False, flagged[:-1]])
    durations = np.zeros(len(flagged))
    for t in starts:
        end = t
        while end < len(flagged) and flagged[end]:
            end += 1
        durations[t] = end - t
    rows = []
    for m in range(1, 13):
        mask = grid["month"] == m
        peak = grid["demand"][mask].max()
        row = {"month": m, "grid_peak_gw": peak,
               "grid_peak_hour_eastern": grid["local"][int(np.flatnonzero(mask)[grid["demand"][mask].argmax()])]
               .strftime("%Y-%m-%d %H:00"), "mean_aef_t_per_mwh": grid["aef"][mask].mean(),
               "mean_mef_t_per_mwh": grid["mef"][mask].mean(), "event_hours": int(flagged[mask].sum()),
               "longest_event_h": int(durations[mask].max()),
               "peak_width_h": peak_width(grid["demand"][mask], [t for t, k in zip(grid["local"], mask) if k])}
        for name, load in loads.items():
            row[f"{name}_increment_gw"] = (grid["demand"][mask] + load[mask]).max() - peak
        rows.append(row)
    return rows


def forecast_robustness(grid, energy_twh, cap, shifts=12, seeds=3):
    """Day-ahead scheduling under other forecasts: perfect, persistence, the utility's errors moved or scaled,
    and seeded random hourly errors."""
    d, err = grid["demand"], grid["forecast"] - grid["demand"]
    base, flex = facility_load(energy_twh, FLEX_SHARE, len(d))
    signals = {"utility_forecast": grid["forecast"], "perfect": d,
               "same_hour_yesterday": np.r_[d[:24], d[:-24]], "same_hour_last_week": np.r_[d[:168], d[:-168]]}
    signals.update({f"utility_errors_shifted_{30 * k}d": d + np.roll(err, 24 * 30 * k) for k in range(1, shifts)})
    signals.update({f"utility_errors_x{k}": d + k * err for k in (2, 3)})
    rng = np.random.default_rng(0)
    signals.update({f"random_errors_{pct}pct_seed{k}": d * (1 + pct / 100 * rng.standard_normal(len(d)))
                    for pct in (2, 5) for k in range(seeds)})
    rows = []
    for name, signal in signals.items():
        load, allocs = day_ahead(base, flex, DEADLINE_H, signal, cap)
        validate(load, allocs, base, flex, DEADLINE_H, cap)
        total = d + load
        rows.append({"forecast": name, "mean_abs_error_pct": 100 * np.mean(np.abs(signal - d) / d),
                     "incremental_peak_gw": total.max() - d.max(),
                     "top100_increment_gw": np.sort(total)[-100:].mean() - np.sort(d)[-100:].mean()})
    return rows


def headroom(grid):
    """Curtailment needed to add a flat load without exceeding the observed 2025 peak (Norris et al. 2025)."""
    demand, peak = grid["demand"], grid["demand"].max()
    rows = []
    for new in np.arange(0.5, 15.01, 0.5):
        excess = np.clip(demand + new - peak, 0, None)
        count, run = 0, 0
        for e in excess > 0:
            count += e and not run
            run = e
        rows.append({"new_load_gw": new, "curtailed_energy_pct": 100 * excess.sum() / (new * len(demand)),
                     "curtailed_hours": int((excess > 0).sum()), "events": int(count),
                     "max_curtailment_gw": excess.max(),
                     "max_curtailment_share_pct": 100 * excess.max() / new})
    return rows


def integrated(grid, profile="ai_training", lf=0.75, load_gw=model.DC_NEW_GW):
    """Baseline versus efficiency and flexibility on the same 7 GW mid scenario, fed back into model.py."""
    base_twh = model.twh(load_gw, lf)
    saving = efficiency.network_saving(profile)
    efficient_twh = efficiency.revised_energy(base_twh, model.PUE, efficiency.PUE_TARGET, saving)
    cases = [("baseline", base_twh, model.PUE, "none"),
             ("efficiency", efficient_twh, efficiency.PUE_TARGET, "none")]
    cases += [(f"efficiency+{m}", efficient_twh, efficiency.PUE_TARGET, m)
              for m in ("threshold", "day_ahead_forecast", "offline_peak", "offline_carbon")]
    it_twh = {model.PUE: base_twh / model.PUE, efficiency.PUE_TARGET: efficient_twh / efficiency.PUE_TARGET}
    runs = {}
    rows = []
    for name, energy, pue, method in cases:
        if (energy, method) not in runs:
            runs[energy, method] = compare(grid, energy, load_gw, methods=(method,), pue=pue)[0][0]
        r = runs[energy, method]
        inherited = model.calculate(load_gw, {"x": energy * 1000 / (load_gw * model.HOURS)})["scenarios"]["x"]
        rows.append({"case": name, "pue": pue, "energy_twh": energy,
                     "share_of_2024_sales_pct": inherited["share_of_2024_sales_pct"],
                     "incremental_peak_gw": r["incremental_peak_gw"], "top100_increment_gw": r["top100_increment_gw"],
                     "co2_mt_grid_average": inherited["co2_mt_grid_average"],
                     "co2_mt_new_gas": inherited["co2_mt_new_gas"],
                     "direct_water_mgd_wue_036": model.mgd(it_twh[pue] * 1e9 * 0.36),
                     "indirect_water_mgd": inherited["indirect_water_mgd"],
                     "smr_energy_equivalents": inherited["smr_energy_equivalent_units"], "mean_delay_h": r["mean_delay_h"]})
    base = rows[0]
    economics = []
    for r in rows[1:]:
        saved_twh = base["energy_twh"] - r["energy_twh"]
        peak_cut = base["incremental_peak_gw"] - r["incremental_peak_gw"]
        economics.append({"case": r["case"], "energy_saved_twh": saved_twh,
                          **{f"bill_saved_musd_{k}": saved_twh * 1e9 * v / 1e6
                             for k, v in efficiency.PRICE_USD_PER_KWH.items()},
                          "smr_energy_equivalents_saved": base["smr_energy_equivalents"] - r["smr_energy_equivalents"],
                          "incremental_peak_reduction_gw": peak_cut,
                          **{f"capex_equivalent_busd_{k}": peak_cut * 1e6 * v / 1e9
                             for k, v in efficiency.CAPEX_USD_PER_KW.items()}})
    return rows, economics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", nargs="+", type=Path, help="EIA-930 BALANCE CSVs to rebuild the data file")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    if args.extract:
        print(f"Wrote {extract(args.extract)} hours to {GRID_CSV}")
    grid = load_grid()
    out = args.output_dir
    print(f"SOCO 2025: peak {grid['demand'].max():.1f} GW at "
          f"{grid['local'][int(grid['demand'].argmax())]:%Y-%m-%d %H:00} Eastern; "
          f"mean CO2 {grid['aef'].mean():.3f} t/MWh average, {grid['mef'].mean():.3f} t/MWh marginal")
    methods, loads = [], {}
    for case, lf in model.LOAD_FACTORS.items():
        rows, l = compare(grid, model.twh(model.DC_NEW_GW, lf), model.DC_NEW_GW)
        methods += [{"case": f"7gw_{case}", "load_factor": lf, **r} for r in rows]
        if case == "mid":
            loads = l
    energy = model.twh(model.OPENAI_GW, 0.75)
    share = OPENAI_DR_GW / (energy * 1000 / model.HOURS)
    rows, _ = compare(grid, energy, model.OPENAI_GW, flex_share=share,
                      methods=("none", "threshold", "day_ahead_forecast", "offline_peak"))
    methods += [{"case": "openai_3.2gw", "load_factor": 0.75, **r} for r in rows]
    sensitivity = []
    for f in (0.1, 0.2, 0.3, 0.4):
        for d in (2, 4, 8, 24):
            rows, _ = compare(grid, model.twh(model.DC_NEW_GW, 0.75), model.DC_NEW_GW, f, d,
                              ("threshold", "day_ahead_forecast", "offline_peak"))
            sensitivity += rows
    integrated_rows, economics = integrated(grid)
    hourly = [{"hour_eastern": t.strftime("%Y-%m-%d %H:00"), "demand_gw": d, "forecast_gw": f,
               "aef_t_per_mwh": a, "mef_t_per_mwh": m, **{k: v[i] for k, v in loads.items()}}
              for i, (t, d, f, a, m) in enumerate(zip(grid["local"], grid["demand"], grid["forecast"],
                                                      grid["aef"], grid["mef"]))]
    outputs = {"flexibility_methods": methods, "flexibility_pareto": pareto(grid, model.twh(model.DC_NEW_GW, 0.75),
                                                                            model.DC_NEW_GW),
               "flexibility_sensitivity": sensitivity, "flexibility_monthly": monthly(grid, loads),
               "flexibility_hourly": hourly, "headroom": headroom(grid), "marginal_emissions": grid["mef_bins"],
               "integrated_comparison": integrated_rows, "economics": economics,
               "flexibility_forecast_robustness": forecast_robustness(grid, model.twh(model.DC_NEW_GW, 0.75),
                                                                      model.DC_NEW_GW)}
    for name, rows in outputs.items():
        efficiency.write_csv(out / f"{name}.csv", rows)
    for r in methods:
        if r["case"] in ("7gw_mid", "openai_3.2gw"):
            print(f"{r['case']:<13} {r['method']:<19} +{r['incremental_peak_gw']:.2f} GW peak  "
                  f"top-100 +{r['top100_increment_gw']:.2f} GW  {r['co2_average_mt']:.2f} Mt CO2")
    print(f"Saved flexibility results to {out}")


if __name__ == "__main__":
    main()
