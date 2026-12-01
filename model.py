"""Back-of-envelope model: what Georgia's planned data-center load means in energy,
emissions, water, and SMR-equivalents. Every input is listed with its source/assumption."""
import json

HOURS = 8760

# ---- Inputs (sourced) ----
GA_RETAIL_2024_TWH = 150.0          # EIA Georgia State Electricity Profile 2024 (150,003,965 MWh)
GA_CO2_LB_PER_MWH = 672             # EIA Georgia 2024 average emissions rate
DC_NEW_GW = 7.0                     # ~80-90% of Georgia Power's ~8.2-8.5 GW load growth by 2031 (IRP / NRDC testimony "nearly 7 GW")
OPENAI_GW = 3.2                     # Georgia Power-OpenAI contract, Effingham Co., phased 2028-2032
WUE = {"AWS fleet avg 2024 (0.15)": 0.15,
       "US avg 2023, LBNL (0.36)": 0.36,
       "Evaporative-heavy (1.9)": 1.9}  # L/kWh, site (direct) water
INDIRECT_L_PER_KWH = 4.52           # LBNL 2023 national avg water consumed per kWh generated
SMR_MW, SMR_CF = 300, 0.90          # BWRX-300 nameplate; CF is an assumption typical of US nuclear
SMR_FOAK_B, SMR_NOAK_B = 5.4, 3.7   # TVA draft 2025 IRP: first unit ~$5.4B, later units ~$3.7B

# ---- Assumptions ----
LOAD_FACTORS = {"low": 0.60, "mid": 0.75, "high": 0.90}   # average draw / contracted peak
NGCC_T_PER_MWH = 0.37               # typical combined-cycle gas plant (assumption)

def twh(gw, lf):
    return gw * lf * HOURS / 1000

out = {}
out["dc_energy_twh"] = {k: round(twh(DC_NEW_GW, lf), 1) for k, lf in LOAD_FACTORS.items()}
out["dc_share_of_2024_sales_pct"] = {k: round(100 * v / GA_RETAIL_2024_TWH, 1) for k, v in out["dc_energy_twh"].items()}
mid = out["dc_energy_twh"]["mid"]
out["openai_twh_mid"] = round(twh(OPENAI_GW, LOAD_FACTORS["mid"]), 1)
out["openai_share_pct"] = round(100 * out["openai_twh_mid"] / GA_RETAIL_2024_TWH, 1)

ga_t_per_mwh = GA_CO2_LB_PER_MWH * 0.000453592
out["co2_mt_mid"] = {"GA 2024 grid avg": round(mid * ga_t_per_mwh, 1),
                     "New gas combined cycle": round(mid * NGCC_T_PER_MWH, 1)}

def mgd(liters_per_year):
    return liters_per_year / 3.78541 / 365 / 1e6

out["water_direct_mgd_mid"] = {k: round(mgd(mid * 1e9 * w), 1) for k, w in WUE.items()}
out["water_indirect_mgd_mid"] = round(mgd(mid * 1e9 * INDIRECT_L_PER_KWH), 0)

smr_twh = SMR_MW * SMR_CF * HOURS / 1e6
out["smr_twh_each"] = round(smr_twh, 2)
out["smr_units_energy_mid"] = round(mid / smr_twh, 1)
out["smr_units_capacity"] = round(DC_NEW_GW * 1000 / SMR_MW, 1)
n = round(mid / smr_twh)
out["smr_cost_b"] = {"all FOAK": round(n * SMR_FOAK_B), "1 FOAK + rest NOAK": round(SMR_FOAK_B + (n - 1) * SMR_NOAK_B)}
out["smr_units_used_for_cost"] = n

print(json.dumps(out, indent=2))
json.dump(out, open("/home/claude/analysis/results.json", "w"), indent=2)
