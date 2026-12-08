"""First-order Georgia data-center energy scenarios; see README.md."""
import argparse
import csv
import json
import math
from pathlib import Path

HOURS = 8760

# ---- Inputs (sourced) ----
GA_RETAIL_2024_TWH = 150.0          # EIA Georgia State Electricity Profile 2024 (150,003,965 MWh)
GA_CO2_LB_PER_MWH = 672             # EIA Georgia 2024 average emissions rate
DC_NEW_GW = 7.0                     # scenario: ~85% of the 2025 IRP's ~8,200 MW peak growth to 2030/31, ~80% data centers
OPENAI_GW = 3.2                     # Georgia Power-OpenAI contract, Effingham Co., phased 2028-2032
PUE = 1.40                          # LBNL 2024 report fig. 4.6: U.S. average PUE in 2023
WUE = {"AWS fleet avg 2024 (0.15)": 0.15,
       "US avg 2023, LBNL (0.36)": 0.36,
       "Evaporative-heavy (1.9)": 1.9}  # L per IT kWh, site (direct) water; 1.9 is an illustrative high case
INDIRECT_L_PER_KWH = 4.52           # LBNL 2024 report: 2023 water consumed per kWh used by U.S. data centers
SMR_MW, SMR_CF = 300, 0.90          # BWRX-300 nameplate; CF is an assumption typical of US nuclear
SMR_FOAK_B = 17949 * SMR_MW / 1e6   # TVA draft 2025 IRP (news reports): $17,949/kW for a first unit, ~$5.4B
SMR_NOAK_B = 3.7                    # later units ~$3.7B (analyst-derived, same reports)

# ---- Assumptions ----
LOAD_FACTORS = {"low": 0.60, "mid": 0.75, "high": 0.90}   # average draw / contracted peak
NGCC_T_PER_MWH = 0.37               # typical combined-cycle gas plant (assumption)

def twh(gw, lf):
    return gw * lf * HOURS / 1000


def mgd(liters_per_year):
    return liters_per_year / 3.78541 / 365 / 1e6


def calculate(load_gw=DC_NEW_GW, load_factors=None):
    """Return annual scenarios. Retain full precision until presentation."""
    factors = LOAD_FACTORS if load_factors is None else load_factors
    if load_gw < 0 or not factors or any(not 0 <= lf <= 1 for lf in factors.values()):
        raise ValueError("Load must be nonnegative and load factors must be between 0 and 1")
    scenarios = {}
    smr_energy = SMR_MW * SMR_CF * HOURS / 1e6
    for name, lf in factors.items():
        energy = twh(load_gw, lf)
        units = energy / smr_energy
        # Whole units to cover the contracted load; energy equivalence alone would not meet the peak.
        cost_units = math.ceil(load_gw * 1000 / SMR_MW - 1e-9)
        scenarios[name] = {
            "load_factor": lf,
            "energy_twh": energy,
            "share_of_2024_sales_pct": energy / GA_RETAIL_2024_TWH * 100,
            "co2_mt_grid_average": energy * GA_CO2_LB_PER_MWH * 0.000453592,
            "co2_mt_new_gas": energy * NGCC_T_PER_MWH,
            # WUE is per IT kWh (LBNL 2024), so divide facility energy by PUE.
            "direct_water_mgd": {label: mgd(energy / PUE * 1e9 * wue) for label, wue in WUE.items()},
            "indirect_water_mgd": mgd(energy * 1e9 * INDIRECT_L_PER_KWH),
            "smr_energy_equivalent_units": units,
            "smr_capacity_equivalent_units": load_gw * 1000 / SMR_MW,
            "smr_units_used_for_cost": cost_units,
            "smr_cost_all_foak_billion_usd": cost_units * SMR_FOAK_B,
            "smr_cost_first_foak_rest_noak_billion_usd": (SMR_FOAK_B + (cost_units - 1) * SMR_NOAK_B) if cost_units else 0,
        }
    return {
        "inputs": {"new_load_gw": load_gw, "baseline_sales_twh": GA_RETAIL_2024_TWH,
                   "hours_per_year": HOURS, "pue": PUE, "smr_mw": SMR_MW, "smr_capacity_factor": SMR_CF},
        "scenarios": scenarios,
        "openai_reference": {"contract_gw": OPENAI_GW, "load_factor": 0.75,
                             "energy_twh": twh(OPENAI_GW, 0.75),
                             "share_of_2024_sales_pct": twh(OPENAI_GW, 0.75) / GA_RETAIL_2024_TWH * 100},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--load-gw", type=float, default=DC_NEW_GW)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs"))
    args = parser.parse_args()
    try:
        results = calculate(args.load_gw)
    except ValueError as exc:
        parser.error(str(exc))
    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "results.json").write_text(json.dumps(results, indent=2) + "\n")
    rows = [{"scenario": name, **{k: v for k, v in values.items() if not isinstance(v, dict)}}
            for name, values in results["scenarios"].items()]
    with (args.output_dir / "scenarios.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print("Scenario   Energy (TWh/yr)   Share of 2024 sales")
    for name, values in results["scenarios"].items():
        print(f"{name:<10} {values['energy_twh']:>8.1f}           {values['share_of_2024_sales_pct']:>5.1f}%")
    print(f"Saved results.json and scenarios.csv to {args.output_dir}")


if __name__ == "__main__":
    main()
