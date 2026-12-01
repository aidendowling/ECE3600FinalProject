"""Optional experiment: pull Georgia's monthly commercial-sector electricity sales from EIA
(data centers are billed in the commercial class) and plot the trend since 2015.

Setup: get a free key at https://www.eia.gov/opendata/register.php, then
    pip install requests matplotlib
    EIA_API_KEY=your_key python3 eia_ga_commercial.py
"""
import os
import requests
import matplotlib.pyplot as plt

def main():
    KEY = os.environ.get("EIA_API_KEY")
    if not KEY:
        raise SystemExit("Set EIA_API_KEY before running; see README.md")
    url = "https://api.eia.gov/v2/electricity/retail-sales/data/"
    params = {
        "api_key": KEY,
        "frequency": "monthly",
        "data[0]": "sales",                 # million kWh
        "facets[stateid][]": "GA",
        "facets[sectorid][]": "COM",
        "start": "2015-01",
        "sort[0][column]": "period",
        "sort[0][direction]": "asc",
        "length": 5000,
    }
    try:
        response = requests.get(url, params=params, timeout=60)
        response.raise_for_status()
        rows = sorted(response.json()["response"]["data"], key=lambda r: r["period"])
        if not rows:
            raise ValueError("No data")
    except (requests.RequestException, ValueError, KeyError):
        raise SystemExit("EIA download failed; check your key and connection") from None
    indices = [int(r["period"][:4]) * 12 + int(r["period"][5:7]) for r in rows]
    if any(b - a != 1 for a, b in zip(indices, indices[1:])):
        raise SystemExit("EIA data contain missing or duplicate months")
    periods = [r["period"] for r in rows]
    sales_twh = [float(r["sales"]) / 1000 for r in rows]
    
    # 12-month rolling total to remove seasonality
    roll = [sum(sales_twh[i - 11:i + 1]) if i >= 11 else None for i in range(len(sales_twh))]
    
    with open("ga_commercial_sales.csv", "w") as f:
        f.write("period,sales_twh,rolling_12mo_twh\n")
        for p, s, r in zip(periods, sales_twh, roll):
            f.write(f"{p},{s:.3f},{'' if r is None else f'{r:.2f}'}\n")
    
    plt.figure(figsize=(10, 4.5))
    plt.plot(periods, roll, color="#B4531F", lw=2.5)
    plt.xticks(periods[::12], [p[:4] for p in periods[::12]], rotation=0)
    plt.ylabel("TWh, trailing 12 months")
    plt.title("Georgia commercial-sector electricity sales (includes data centers)")
    plt.grid(axis="y", alpha=0.3)
    plt.tight_layout()
    plt.savefig("ga_commercial_sales.png", dpi=200)
    print("Saved ga_commercial_sales.csv and ga_commercial_sales.png")
    if len(roll) >= 72:
        print(f"Latest 12-month total: {roll[-1]:.1f} TWh; 5 years earlier: {roll[-61]:.1f} TWh")
    elif len(roll) >= 12:
        print(f"Latest 12-month total: {roll[-1]:.1f} TWh")
    plt.close()


if __name__ == "__main__":
    main()
