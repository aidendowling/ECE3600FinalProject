"""Georgia electricity sales, generation and capacity since 1990 from EIA state data files."""
import argparse
import csv
from pathlib import Path

import model

ROOT = Path(__file__).resolve().parent
ANNUAL_CSV = ROOT / "data" / "ga_electricity_annual.csv"
EIA_FILES = {  # https://www.eia.gov/electricity/data/state/ (no API key needed)
    "sales_old": "HS861 1990-2009.xlsx", "sales_new": "HS861 2010-.xlsx",
    "generation": "annual_generation_state.xlsx", "capacity": "existcapacity_annual.xlsx"}
SECTORS = {"residential": 3, "commercial": 7, "industrial": 11}   # sheet column of MWh sales
GEN = {"coal": "Coal", "gas": "Natural Gas", "nuclear": "Nuclear",
       "hydro": "Hydroelectric Conventional", "solar": "Solar Thermal and Photovoltaic"}
CAP = {"coal": "Coal", "gas": "Natural Gas", "nuclear": "Nuclear", "hydro": "Hydroelectric",
       "solar": "Solar Thermal and Photovoltaic"}


def extract(raw_dir, output=ANNUAL_CSV):
    """Reduce the EIA spreadsheets to Georgia totals; needs pandas and openpyxl."""
    import pandas as pd
    raw = Path(raw_dir)
    sales = []
    for key, total_col in (("sales_old", 23), ("sales_new", 19)):
        d = pd.read_excel(raw / EIA_FILES[key], sheet_name="Total Electric Industry", header=None, skiprows=3)
        d = d[d[1] == "GA"]
        frame = pd.DataFrame({f"sales_{s}_mwh": pd.to_numeric(d[c]) for s, c in SECTORS.items()})
        frame["sales_total_mwh"] = pd.to_numeric(d[total_col])
        sales.append(frame.set_index(d[0].astype(int)))
    out = pd.concat(sales)
    g = pd.read_excel(raw / EIA_FILES["generation"], header=1)
    g = g[(g.STATE == "GA") & (g["TYPE OF PRODUCER"] == "Total Electric Power Industry")]
    g = g.pivot_table(index="YEAR", columns="ENERGY SOURCE", values="GENERATION (Megawatthours)", aggfunc="sum")
    out["gen_total_mwh"] = g["Total"]
    for k, v in GEN.items():
        out[f"gen_{k}_mwh"] = g[v].fillna(0)
    c = pd.read_excel(raw / EIA_FILES["capacity"], header=1)
    c = c[(c["State Code"] == "GA") & (c["Producer Type"] == "Total Electric Power Industry")]
    c = c.pivot_table(index="Year", columns="Fuel Source", values="Summer Capacity (Megawatts)", aggfunc="sum")
    out["cap_total_mw"] = c["All Sources"]
    for k, v in CAP.items():
        out[f"cap_{k}_mw"] = c[v].fillna(0)
    out.index.name = "year"
    out.sort_index().to_csv(output)
    return len(out)


def load(path=ANNUAL_CSV):
    with Path(path).open(newline="") as stream:
        return {int(r["year"]): {k: float(v) if v else None for k, v in r.items() if k != "year"}
                for r in csv.DictReader(stream)}


def summarize(data, first=2015, last=2025):
    a, b = data[first], data[last]
    growth = lambda k, y0=first: 100 * (b[k] / data[y0][k] - 1)
    added = b["sales_total_mwh"] - a["sales_total_mwh"]
    mid = model.twh(model.DC_NEW_GW, model.LOAD_FACTORS["mid"]) * 1e6
    rows = [("sales_total_twh", b["sales_total_mwh"] / 1e6, f"{last} retail sales"),
            ("sales_growth_pct", growth("sales_total_mwh"), f"{first}-{last}"),
            ("commercial_growth_pct", growth("sales_commercial_mwh"), f"{first}-{last}; includes most data centers"),
            ("commercial_growth_since_2019_pct", growth("sales_commercial_mwh", 2019), f"2019-{last}"),
            ("residential_growth_pct", growth("sales_residential_mwh"), f"{first}-{last}"),
            ("industrial_growth_pct", growth("sales_industrial_mwh"), f"{first}-{last}"),
            ("net_import_share_pct", 100 * (1 - b["gen_total_mwh"] / b["sales_total_mwh"]),
             f"{last}; sales minus in-state generation, ignores losses"),
            ("mid_scenario_vs_decade_growth", mid / added, f"46.0 TWh mid case / {first}-{last} sales growth"),
            ("mid_scenario_share_pct", 100 * mid / b["sales_total_mwh"], f"of {last} sales")]
    for year in (2005, first, last):
        for fuel in GEN:
            rows.append((f"gen_share_{fuel}_{year}_pct", 100 * data[year][f"gen_{fuel}_mwh"] /
                         data[year]["gen_total_mwh"], "of in-state net generation"))
    return [{"metric": m, "value": v, "note": n} for m, v, n in rows]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--extract", type=Path, help="folder holding the four EIA spreadsheets")
    parser.add_argument("--output-dir", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    if args.extract:
        print(f"Wrote {extract(args.extract)} years to {ANNUAL_CSV}")
    rows = summarize(load())
    args.output_dir.mkdir(parents=True, exist_ok=True)
    with (args.output_dir / "ga_history_summary.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    for r in rows[:9]:
        print(f"{r['metric']:<34} {r['value']:>8.2f}  {r['note']}")
    print(f"Saved ga_history_summary.csv to {args.output_dir}")


if __name__ == "__main__":
    main()
