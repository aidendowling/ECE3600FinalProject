"""Facility energy decomposition, cooling water trade-offs and energy-aware leaf-spine networking."""
import argparse
import csv
from pathlib import Path

import model

ROOT = Path(__file__).resolve().parent

# ---- Inputs (sourced) ----
PUE_GOOGLE_2024 = 1.09              # Google efficiency page: 2024 fleet average annual PUE
NETWORK_SHARE = 0.03                # LBNL 2024 report fig. 5.6: networking ~3% of data center electricity
WUE_MICROSOFT = 0.30                # Microsoft, Dec 2024: fleet WUE; its zero-water designs raise PUE
PRICE_USD_PER_KWH = {"industrial": 0.0721, "commercial": 0.1087}   # EIA-861, Georgia 2024 averages
CAPEX_USD_PER_KW = {"simple_cycle_ct": 836, "combined_cycle": 868,
                    "battery_4h": 1744, "smr": 8936}   # EIA/Sargent & Lundy for AEO2025, 2023$ overnight

# ---- Assumptions ----
PUE_TARGET = 1.20                   # inside LBNL's projected 2028 U.S. average range (1.15-1.35)
ELIGIBLE_NETWORK = 0.5              # share of network energy in fabrics that can power-gate spines
LEAVES, SPINES, LINK_GBPS = 16, 8, 400
UTIL_TARGET = 0.8                   # normal-operation link utilization ceiling
SWITCH_W = {"leaf": 1500, "spine": 2000}   # full-load switch power excluding optics (illustrative)
OPTIC_W = 12                        # per 400G transceiver (illustrative)
IDLE_FRACTION = 0.75                # power drawn at zero traffic / full-load power
STANDBY_FRACTION = 0.10             # sleeping spine power / full-load power
BURST = 1.25                        # unforecast traffic surge used in the robustness test
POLICIES = ("all_active", "min_active", "n1_reliable")

# Uplink utilization of a typical leaf with all spines active, and a hotspot multiplier on leaf 0.
# Both profiles are synthetic: a diurnal cloud service and a steadily loaded AI training fabric.
TRAFFIC = {
    "cloud_diurnal": ([0.18, 0.15, 0.12, 0.10, 0.12, 0.15, 0.22, 0.32, 0.42, 0.50, 0.55, 0.65,
                       0.72, 0.70, 0.72, 0.65, 0.58, 0.55, 0.48, 0.43, 0.36, 0.28, 0.24, 0.20],
                      [1.0] * 15 + [1.15, 1.2, 1.25, 1.1] + [1.0] * 5),
    "ai_training": ([0.60] * 24, [1.0] * 24),
}


def decompose(energy_twh, pue=model.PUE, network_share=NETWORK_SHARE):
    """Split facility energy into IT, network and infrastructure; network share is of facility energy."""
    it = energy_twh / pue
    network = network_share * energy_twh
    if network > it:
        raise ValueError("Network share exceeds IT energy")
    return {"facility_twh": energy_twh, "it_twh": it, "network_twh": network,
            "other_it_twh": it - network, "infrastructure_twh": energy_twh - it}


def revised_energy(energy_twh, pue0, pue1, network_saving=0.0, eligible=ELIGIBLE_NETWORK,
                   network_share=NETWORK_SHARE):
    """Facility energy after a PUE change and network savings, holding the IT workload fixed."""
    d = decompose(energy_twh, pue0, network_share)
    return pue1 * (d["other_it_twh"] + d["network_twh"] * (1 - eligible * network_saving))


def required_spines(busiest, policy, util=UTIL_TARGET, spines=SPINES, link=LINK_GBPS):
    if policy == "all_active":
        return spines
    for k in range(1, spines + 1):
        normal_ok = busiest <= util * k * link + 1e-9
        # N-1: the surviving k - 1 spines must still carry the busiest leaf's traffic in full.
        if normal_ok and (policy == "min_active" or (k >= 2 and busiest <= (k - 1) * link + 1e-9)):
            return k
    return spines


def fabric(rho, hotspot, policy, idle=IDLE_FRACTION, util=UTIL_TARGET):
    """Fluid model of a leaf-spine fabric with ECMP splitting each leaf's traffic over active spines."""
    capacity = SPINES * LINK_GBPS
    out = [rho * capacity * (hotspot if i == 0 else 1.0) for i in range(LEAVES)]
    inc = [sum(out[j] / (LEAVES - 1) for j in range(LEAVES) if j != i) for i in range(LEAVES)]
    busiest = max(out + inc)
    k = required_spines(busiest, policy, util)
    delivered = min(1.0, k * LINK_GBPS / busiest) if busiest else 1.0
    leaf_w = sum(SWITCH_W["leaf"] * (idle + (1 - idle) * delivered * (o + n) / (2 * capacity))
                 for o, n in zip(out, inc))
    spine_util = delivered * sum(out) / (k * LEAVES * LINK_GBPS)
    spine_w = k * SWITCH_W["spine"] * (idle + (1 - idle) * spine_util)
    standby_w = (SPINES - k) * SWITCH_W["spine"] * STANDBY_FRACTION
    optics_w = 2 * LEAVES * k * OPTIC_W
    after_failure = min(1.0, (k - 1) * LINK_GBPS / busiest) if busiest else 1.0
    burst = min(1.0, k * LINK_GBPS / (BURST * busiest)) if busiest else 1.0
    after_burst = min(1.0, (k - 1) * LINK_GBPS / (BURST * busiest)) if busiest else 1.0
    return {"active_spines": k, "max_utilization": delivered * busiest / (k * LINK_GBPS),
            "delivered": delivered, "delivered_burst": burst, "delivered_after_failure": after_failure,
            "delivered_after_failure_and_burst": after_burst,
            "power_w": leaf_w + spine_w + standby_w + optics_w}


def network_policies(idle=IDLE_FRACTION, util=UTIL_TARGET):
    rows = []
    for profile, (load, hot) in TRAFFIC.items():
        base = sum(fabric(r, h, "all_active", idle, util)["power_w"] for r, h in zip(load, hot))
        for policy in POLICIES:
            hours = [fabric(r, h, policy, idle, util) for r, h in zip(load, hot)]
            energy = sum(x["power_w"] for x in hours)
            rows.append({"profile": profile, "policy": policy, "idle_fraction": idle,
                         "util_target": util, "daily_kwh": energy / 1000,
                         "saving_pct": 100 * (1 - energy / base),
                         "spine_hours": sum(x["active_spines"] for x in hours),
                         "full_delivery_hours": sum(x["delivered"] >= 1 - 1e-9 for x in hours),
                         "burst_full_delivery_hours": sum(x["delivered_burst"] >= 1 - 1e-9 for x in hours),
                         "n1_full_delivery_hours": sum(x["delivered_after_failure"] >= 1 - 1e-9 for x in hours),
                         "n1_burst_full_delivery_hours": sum(x["delivered_after_failure_and_burst"] >= 1 - 1e-9
                                                             for x in hours),
                         "worst_n1_burst_delivery_pct": 100 * min(x["delivered_after_failure_and_burst"]
                                                                  for x in hours)})
    return rows


def network_saving(profile, policy="n1_reliable", idle=IDLE_FRACTION):
    return next(r["saving_pct"] for r in network_policies(idle) if r["profile"] == profile
                and r["policy"] == policy) / 100


def network_sweep():
    rows = []
    for idle in (0.6, 0.75, 0.9):
        for util in (0.6, 0.7, 0.8, 0.9):
            rows += [r for r in network_policies(idle, util) if r["policy"] != "all_active"]
    return rows


def cooling_tradeoff(it_twh, extra_pue, wue_saved, grid_l_per_kwh=model.INDIRECT_L_PER_KWH,
                     co2_lb_per_mwh=model.GA_CO2_LB_PER_MWH):
    """Swap evaporative for waterless cooling: site water falls, electricity and grid water rise."""
    extra_twh = it_twh * extra_pue
    site = -model.mgd(it_twh * 1e9 * wue_saved)
    grid = model.mgd(extra_twh * 1e9 * grid_l_per_kwh)
    return {"extra_pue": extra_pue, "wue_saved": wue_saved, "grid_l_per_kwh": grid_l_per_kwh,
            "extra_twh": extra_twh, "site_water_mgd": site, "grid_water_mgd": grid,
            "net_water_mgd": site + grid, "extra_co2_mt": extra_twh * co2_lb_per_mwh * 0.000453592,
            "breakeven_extra_pue": wue_saved / grid_l_per_kwh}


def ablation(lf=0.75, load_gw=model.DC_NEW_GW, pue0=model.PUE, pue1=PUE_TARGET, profile="cloud_diurnal"):
    base = model.twh(load_gw, lf)
    saving = network_saving(profile)
    cases = {"baseline": (pue0, 0.0), "network_only": (pue0, saving),
             "pue_only": (pue1, 0.0), "pue_and_network": (pue1, saving)}
    rows, d = [], decompose(base, pue0)
    for name, (pue, s) in cases.items():
        energy = revised_energy(base, pue0, pue, s)
        it = d["other_it_twh"] + d["network_twh"] * (1 - ELIGIBLE_NETWORK * s)
        rows.append({"case": name, "load_factor": lf, "pue": pue, "network_profile": profile,
                     "network_saving_pct": 100 * s, "energy_twh": energy, "it_twh": it,
                     "saved_twh": base - energy, "saved_pct": 100 * (1 - energy / base)})
    return rows


def pue_sensitivity(lf=0.75, load_gw=model.DC_NEW_GW):
    base = model.twh(load_gw, lf)
    return [{"baseline_pue": p0, "target_pue": p1, "energy_twh": revised_energy(base, p0, p1),
             "saved_twh": base - revised_energy(base, p0, p1), "saved_pct": 100 * (1 - p1 / p0)}
            for p0 in (1.40, 1.30, 1.20, 1.10) for p1 in (1.30, 1.20, PUE_GOOGLE_2024) if p1 < p0]


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    it_mid = decompose(model.twh(model.DC_NEW_GW, 0.75))["it_twh"]
    cooling = [cooling_tradeoff(it_mid, dp / 100, dw / 10, grid)
               for grid in (2.0, model.INDIRECT_L_PER_KWH) for dp in range(0, 31, 2) for dw in range(0, 21, 2)]
    outputs = {"network_policies": network_policies(), "network_sweep": network_sweep(),
               "efficiency_ablation": ablation() + ablation(profile="ai_training"),
               "pue_sensitivity": pue_sensitivity(), "cooling_tradeoff": cooling}
    for name, rows in outputs.items():
        write_csv(args.output_dir / f"{name}.csv", rows)
    for r in outputs["network_policies"]:
        print(f"{r['profile']:<14} {r['policy']:<12} saving {r['saving_pct']:5.1f}%  "
              f"N-1 {r['n1_full_delivery_hours']:>2}/24  N-1+burst {r['n1_burst_full_delivery_hours']:>2}/24")
    for r in outputs["efficiency_ablation"]:
        print(f"{r['network_profile']:<14} {r['case']:<16} {r['energy_twh']:6.2f} TWh  saved {r['saved_pct']:5.2f}%")
    print(f"Saved efficiency results to {args.output_dir}")


if __name__ == "__main__":
    main()
