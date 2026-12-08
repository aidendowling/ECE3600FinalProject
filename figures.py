"""Regenerate the research figures from results/ and data/."""
import argparse
import csv
import textwrap
from datetime import datetime
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm

import efficiency
import history
import model

ROOT = Path(__file__).resolve().parent
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2"]
GRAY, INK = "#8c8c8c", "#191919"
LABELS = {"none": "No flexibility", "threshold": "Threshold DR (online)",
          "day_ahead_forecast": "Day-ahead LP, utility forecast", "day_ahead_perfect": "Day-ahead LP, actual demand",
          "offline_peak": "Offline LP, full-year foresight", "offline_carbon": "Offline LP, carbon-first"}
plt.rcParams.update({"font.size": 10, "axes.spines.top": False, "axes.spines.right": False,
                     "axes.edgecolor": GRAY, "axes.grid": True, "grid.color": "#e5e5e5", "grid.linewidth": 0.6,
                     "axes.axisbelow": True, "text.color": INK, "axes.labelcolor": INK, "legend.frameon": False})


def read(results, name):
    with (results / f"{name}.csv").open(newline="") as stream:
        return list(csv.DictReader(stream))


def save(fig, out, name, note):
    note = textwrap.fill(note, int(fig.get_figwidth() * 15))
    fig.text(0.01, 0.005, note, fontsize=8, color=GRAY, ha="left", va="bottom")
    fig.tight_layout(rect=(0, 0.035 * (note.count("\n") + 1), 1, 1))
    fig.savefig(out / f"{name}.png", dpi=200)
    plt.close(fig)


def georgia_trend(out):
    data = history.load()
    years = sorted(data)
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.2))
    for i, s in enumerate(("residential", "commercial", "industrial")):
        a.plot(years, [data[y][f"sales_{s}_mwh"] / 1e6 for y in years], color=COLORS[i], lw=2)
        a.annotate(s.capitalize(), (years[-1], data[years[-1]][f"sales_{s}_mwh"] / 1e6), xytext=(4, 0),
                   textcoords="offset points", va="center", fontsize=9)
    a.set_xlim(years[0], years[-1] + 7)
    a.set_xticks(range(1990, 2026, 5))
    a.set_ylim(0, 70)
    a.set_ylabel("Retail sales (TWh/yr)")
    a.set_title("Georgia retail electricity sales by sector")
    fuels = ("coal", "gas", "nuclear", "hydro", "solar")
    shares = np.array([[100 * data[y][f"gen_{f}_mwh"] / data[y]["gen_total_mwh"] for y in years] for f in fuels])
    b.stackplot(years, shares, colors=COLORS[:5], edgecolor="white", linewidth=0.5)
    for f, s, c in zip(fuels, np.cumsum(shares, axis=0), shares):
        if c[-1] > 1.5:
            b.text(years[-1] + 0.5, s[-1] - c[-1] / 2, f.capitalize(), va="center", fontsize=9)
    b.set_xlim(years[0], years[-1] + 6)
    b.set_xticks(range(1990, 2026, 5))
    b.set_ylim(0, 100)
    b.set_ylabel("Share of in-state net generation (%)")
    b.set_title("Georgia generation mix")
    save(fig, out, "georgia_trend", "Source: EIA-861 and EIA-923 state files, 1990-2025 (2025 may be revised). "
         "Remainder of generation: petroleum, biomass, other.")


def grid_heatmap(out, grid):
    demand = grid["demand_gw"]
    days = len(demand) // 24
    # The series starts at 01:00 on 1 January; pad midnight so each row is one calendar day.
    image_data = np.r_[np.nan, demand][:days * 24].reshape(days, 24).T
    fig, ax = plt.subplots(figsize=(11, 3.8))
    image = ax.imshow(image_data, aspect="auto", origin="lower",
                      cmap=LinearSegmentedColormap.from_list("blue", ["#f2f7fd", "#257de0", "#0b2f5c"]),
                      extent=(0, days, 0, 24))
    peak = int(np.argmax(demand)) + 1
    ax.plot(peak // 24 + 0.5, peak % 24 + 0.5, "o", mfc="none", mec=COLORS[1], mew=2, ms=10)
    ax.annotate(f"Annual peak {demand.max():.1f} GW\n{grid['hour'][peak - 1]} Eastern", (peak // 24, peak % 24),
                xytext=(20, -2), textcoords="offset points", fontsize=9)
    ax.set_xticks([datetime(2025, m, 1).timetuple().tm_yday - 1 for m in range(1, 13)],
                  [datetime(2025, m, 1).strftime("%b") for m in range(1, 13)])
    ax.set_yticks([0, 6, 12, 18, 24])
    ax.set_ylabel("Hour (Eastern)")
    ax.grid(False)
    fig.colorbar(image, ax=ax, label="Demand (GW)", pad=0.01)
    ax.set_title("Southern Company balancing authority hourly demand, 2025: winter-morning and summer-afternoon peaks")
    save(fig, out, "grid_heatmap", "Source: EIA-930 hourly demand (SOCO). SOCO spans Georgia, Alabama and parts of "
         "neighboring states; it is not Georgia-only.")


def network(out, results):
    rows = read(results, "network_policies")
    names = {"all_active": "All spines on", "min_active": "Fewest spines (no spare)",
             "n1_reliable": "Fewest spines, N-1 safe"}
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    for ax, profile, title in zip(axes, ("cloud_diurnal", "ai_training"),
                                  ("Diurnal cloud traffic", "Steady AI-training traffic")):
        subset = [r for r in rows if r["profile"] == profile]
        bars = ax.bar(range(3), [float(r["saving_pct"]) for r in subset], color=[GRAY, COLORS[1], COLORS[0]],
                      width=0.6)
        for bar, r in zip(bars, subset):
            ax.text(bar.get_x() + bar.get_width() / 2, bar.get_height() + 0.4,
                    f"{float(r['saving_pct']):.1f}%\nfailure: {r['n1_full_delivery_hours']}/24 h\n"
                    f"failure+burst: {r['n1_burst_full_delivery_hours']}/24 h", ha="center", va="bottom", fontsize=8.5)
        ax.set_xticks(range(3), [names[r["policy"]] for r in subset], fontsize=9)
        ax.set_title(title)
        ax.set_ylim(0, 24)
    axes[0].set_ylabel("Network energy saved vs. all spines on (%)")
    save(fig, out, "network_policies", "Synthetic 16-leaf / 8-spine 400G fabric, illustrative switch power. "
         "Hours with full delivery after losing one active spine, and after that plus a 25% traffic burst. "
         "Network is ~3% of facility energy (LBNL 2024).")


def water(out, results):
    grid_l, wue = model.INDIRECT_L_PER_KWH, efficiency.WUE_MICROSOFT
    rows = [r for r in read(results, "cooling_tradeoff") if abs(float(r["grid_l_per_kwh"]) - grid_l) < 1e-9]
    x = sorted({float(r["extra_pue"]) for r in rows})
    y = sorted({float(r["wue_saved"]) for r in rows})
    z = np.array([[next(float(r["net_water_mgd"]) for r in rows if float(r["extra_pue"]) == i
                        and float(r["wue_saved"]) == j) for i in x] for j in y])
    fig, ax = plt.subplots(figsize=(8, 4.8))
    cmap = LinearSegmentedColormap.from_list("div", [COLORS[0], "#e5e5e5", COLORS[1]])
    image = ax.pcolormesh(x, y, z, cmap=cmap, norm=TwoSlopeNorm(0, z.min(), z.max()), shading="nearest")
    ax.plot(x, [grid_l * v for v in x], color=INK, lw=1.5)
    ax.text(0.02, 1.0, f"Break-even line:\nWUE avoided = extra PUE x {grid_l}", fontsize=9)
    ax.plot(wue / grid_l, wue, "o", mfc="white", mec=INK, ms=8)
    ax.annotate(f"Microsoft fleet WUE {wue:.2f} breaks even\nat +{wue / grid_l:.3f} PUE", (wue / grid_l, wue), xytext=(12, -22),
                textcoords="offset points", fontsize=9)
    ax.set_xlabel("Extra PUE from waterless cooling")
    ax.set_ylabel("Site WUE avoided (L per IT kWh)")
    ax.grid(False)
    fig.colorbar(image, ax=ax, label="Net water change (MGD); blue saves, orange adds")
    ax.set_title("Waterless cooling moves water use to power plants (7 GW, 75% load)")
    save(fig, out, "cooling_water_tradeoff", "Net change = power-plant water for the extra electricity (LBNL, 4.52 L/kWh) "
         "minus site water avoided. Every +0.01 PUE also adds ~0.10 Mt CO2/yr at Georgia's 2024 average rate.")


def flexibility(out, results):
    rows = [r for r in read(results, "flexibility_methods") if r["case"] == "7gw_mid"]
    fig, ax = plt.subplots(figsize=(9, 4))
    values = [float(r["incremental_peak_gw"]) for r in rows]
    top = [float(r["top100_increment_gw"]) for r in rows]
    yy = np.arange(len(rows))[::-1]
    ax.barh(yy + 0.18, values, height=0.34, color=COLORS[0], label="Annual system peak")
    ax.barh(yy - 0.18, top, height=0.34, color=COLORS[2], label="Mean of top-100 hours")
    for i, (v, t) in enumerate(zip(values, top)):
        ax.text(v + 0.05, yy[i] + 0.18, f"{v:.2f}", va="center", fontsize=8.5)
        ax.text(t + 0.05, yy[i] - 0.18, f"{t:.2f}", va="center", fontsize=8.5)
    ax.set_yticks(yy, [LABELS[r["method"]] for r in rows])
    ax.set_xlabel("Increase in SOCO 2025 demand from 7 GW of new data centers (GW)")
    ax.set_xlim(0, 9)
    ax.legend(loc="upper right")
    ax.set_title("Deferring 20% of load up to 4 h: forecast-driven LP matches the offline optimum")
    save(fig, out, "flexibility_methods", "7 GW contract at 75% average load (5.25 GW flat). Measured 2025 SOCO demand; "
         "the data-center load and its flexibility are modeled assumptions.")


def peak_days(out, results):
    rows = read(results, "flexibility_hourly")
    stamps = [r["hour_eastern"] for r in rows]
    fig, axes = plt.subplots(1, 2, figsize=(11, 4), sharey=True)
    for ax, (start, label) in zip(axes, (("2025-01-21 18:00", "22 Jan 2025: annual peak, short morning spike"),
                                         ("2025-07-28 06:00", "28 Jul 2025: broad afternoon plateau"))):
        i = stamps.index(start)
        window = rows[i:i + 24]
        h = np.arange(24)
        deferring = [float(r["threshold"]) < float(r["none"]) - 1e-9 for r in window]
        for k in h[deferring]:
            ax.axvspan(k - 0.5, k + 0.5, color="#e5e5e5", lw=0)
        ax.plot(h, [float(r["demand_gw"]) for r in window], color=GRAY, lw=1.5, label="SOCO demand only")
        for c, m in ((COLORS[1], "none"), (COLORS[3], "threshold"), (COLORS[0], "day_ahead_forecast")):
            ax.plot(h, [float(r["demand_gw"]) + float(r[m]) for r in window], color=c, lw=2, label=LABELS[m])
        ax.set_xticks(range(0, 24, 3), [stamps[i + k][11:13] + "h" for k in range(0, 24, 3)])
        ax.set_xlabel("Hour (Eastern)")
        ax.set_title(label, fontsize=10)
    axes[0].set_ylabel("System demand incl. new data centers (GW)")
    axes[0].legend(loc="lower right", fontsize=8.5)
    save(fig, out, "peak_days", "Shaded: hours the threshold rule defers work. In July the event outlasts the 4 h "
         "deadline, so deferred work comes due at 17:00, near the peak.")


def headroom(out, results, peak):
    rows = read(results, "headroom")
    x = [float(r["new_load_gw"]) for r in rows]
    y = [float(r["curtailed_energy_pct"]) for r in rows]
    fig, ax = plt.subplots(figsize=(7.5, 4))
    ax.plot(x, y, color=COLORS[0], lw=2, marker="o", ms=4)
    for level in (0.25, 1.0):
        gw = np.interp(level, y, x)
        ax.plot([0, gw, gw], [level, level, 0], color=GRAY, lw=0.8, ls="--")
        ax.text(0.2, level + 0.12, f"{gw:.1f} GW at {level}% curtailment", fontsize=9)
    mid = model.twh(model.DC_NEW_GW, model.LOAD_FACTORS["mid"]) * 1000 / model.HOURS
    ax.axvline(mid, color=COLORS[1], lw=1.2)
    ax.text(mid + 0.1, max(y) * 0.8, f"7 GW mid case\n({mid:.2f} GW average)", fontsize=9)
    ax.set_xlabel("New flat load added to SOCO (GW)")
    ax.set_ylabel("Share of its energy curtailed (%)")
    ax.set_xlim(0, max(x))
    ax.set_ylim(0, max(y))
    ax.set_title("Load the 2025 system could absorb without exceeding its observed peak")
    save(fig, out, "curtailment_headroom", f"Curtail whenever demand + new load > 2025 SOCO peak ({peak:.1f} GW). Ignores "
         "reserve margins, outages and transmission; not a substitute for a resource adequacy study.")


def integrated(out, results):
    rows = read(results, "integrated_comparison")
    names = {"baseline": "Baseline\nPUE 1.40", "efficiency": "PUE 1.20\n+ network",
             "efficiency+threshold": "+ threshold\nDR", "efficiency+day_ahead_forecast": "+ day-ahead\nLP",
             "efficiency+offline_peak": "+ offline\noptimum", "efficiency+offline_carbon": "+ carbon-\nfirst LP"}
    fig, (a, b) = plt.subplots(1, 2, figsize=(11, 4.4), gridspec_kw={"width_ratios": [1, 2]})
    energy = [r for r in rows if r["case"] in ("baseline", "efficiency")]
    bars = a.bar(range(2), [float(r["energy_twh"]) for r in energy], color=[GRAY, COLORS[0]], width=0.55)
    a.bar_label(bars, fmt="%.1f TWh", padding=3, fontsize=9)
    a.set_xticks(range(2), [names[r["case"]] for r in energy])
    a.set_ylabel("Annual electricity (TWh)")
    a.set_ylim(0, 52)
    a.set_title("Energy: efficiency changes it, scheduling does not")
    bars = b.bar(range(len(rows)), [float(r["incremental_peak_gw"]) for r in rows],
                 color=[GRAY, COLORS[0]] + [COLORS[2]] * (len(rows) - 2), width=0.6)
    b.bar_label(bars, fmt="%.2f", padding=3, fontsize=9)
    b.set_xticks(range(len(rows)), [names[r["case"]] for r in rows], fontsize=8.5)
    b.set_ylabel("Increase in SOCO 2025 annual peak (GW)")
    b.set_ylim(0, 6.5)
    b.set_title("Peak: efficiency lowers it and scheduling lowers it further")
    save(fig, out, "integrated_comparison", "7 GW at 75% average load added to measured 2025 SOCO demand; 20% of load "
         "deferrable up to 4 h. The efficiency step assumes a U.S.-average starting PUE of 1.40; hyperscale sites near "
         "1.1 would save little. Carbon-first scheduling raises the peak.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--results-dir", type=Path, default=ROOT / "results")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "figures")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    hourly = read(args.results_dir, "flexibility_hourly")
    grid = {"demand_gw": np.array([float(r["demand_gw"]) for r in hourly]), "hour": [r["hour_eastern"] for r in hourly]}
    georgia_trend(args.output_dir)
    grid_heatmap(args.output_dir, grid)
    network(args.output_dir, args.results_dir)
    water(args.output_dir, args.results_dir)
    flexibility(args.output_dir, args.results_dir)
    peak_days(args.output_dir, args.results_dir)
    headroom(args.output_dir, args.results_dir, grid["demand_gw"].max())
    integrated(args.output_dir, args.results_dir)
    print(f"Saved figures to {args.output_dir}")


if __name__ == "__main__":
    main()
