# Powering the Peach State

**Data center energy use in Georgia · ECE 3600 final project (Option 1)**

How much electricity would proposed data centers add to Georgia's energy use, peak demand, emissions and water use, and can efficiency and flexible scheduling reduce what has to be built? The slides (`ECE3600_Powering_the_Peach_State.pdf`) present the research; this repository holds the data, code and results behind them.

**Recorded presentation:** <!-- Add the YouTube link here --> [YouTube](https://www.youtube.com/)

## Contents

| Path | Contents |
| --- | --- |
| `ECE3600_Powering_the_Peach_State.pdf` | Presentation |
| `references/` | Reference documents (PDF): the five reference papers (1–5) and other public documents cited (6–10) |
| `data/` | Raw data (see below) |
| `model.py` | Annual energy, CO2, water and SMR scenarios |
| `history.py` | Georgia retail sales, generation mix and capacity since 1990 |
| `efficiency.py` | PUE and network energy, leaf-spine spine gating with N-1 reliability, cooling water break-even |
| `flexibility.py` | Peak- and carbon-aware LP scheduling on 2025 hourly grid data, forecast robustness, curtailment headroom |
| `figures.py` | Figures in `figures/` from `results/` |
| `eia_ga_commercial.py` | Optional commercial-sector trend download (needs an EIA API key) |
| `results/`, `figures/` | Generated outputs used in the slides |

## Data

| File | Contents | Source |
| --- | --- | --- |
| `data/soco_2025_hourly.csv` | Hourly demand, day-ahead demand forecast and net generation by fuel (MW), 2025, for the Southern Company Services balancing authority (SOCO), which covers most of Georgia plus Alabama and parts of neighboring states | EIA-930 [six-month BALANCE files](https://www.eia.gov/electricity/gridmonitor/sixMonthFiles/) |
| `data/ga_electricity_annual.csv` | Georgia retail sales by sector, net generation by fuel (MWh) and summer capacity (MW), 1990–2025 | EIA [state data files](https://www.eia.gov/electricity/data/state/): HS861 1990–2009 and 2010–, annual_generation_state.xlsx, existcapacity_annual.xlsx |
| `data/project-inventory.csv` | Georgia data center sites with published power, investment or job figures | Company and utility releases (URL per row) |

Both data files are reduced from public downloads that need no API key. To rebuild them:

```bash
python3 flexibility.py --extract EIA930_BALANCE_2025_Jan_Jun.csv EIA930_BALANCE_2025_Jul_Dec.csv
python3 history.py --extract <folder with the four EIA spreadsheets>   # also needs pandas and openpyxl
```

EIA-930 stamps each hour by its UTC end; the code labels hours by their Eastern start. In 4 of 8,760 hours the reported fuel mix differs from net generation by more than 3 GW (for example 70 GW of gas in a 31 GW hour); the code replaces the series that jump in those hours by interpolation and leaves the raw file unchanged.

## How to run

Python 3.10 or newer. `model.py` uses only the standard library; the other scripts need NumPy, SciPy and Matplotlib.

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt

python3 model.py --output-dir results   # annual scenarios
python3 history.py                      # Georgia trends, 1990-2025
python3 efficiency.py                   # PUE, network policies, cooling water trade-off
python3 flexibility.py                  # scheduling on 2025 hourly data (~4 minutes)
python3 figures.py                      # figures/ from results/
```

Each script prints a summary and writes CSV files to `results/`. Rerunning them reproduces the committed `results/` exactly. `flexibility.py` checks every schedule for deadlines, completed work and the contract cap, and stops if one fails.

## Method

**Annual scenario.** For contracted demand P and load factor LF: energy E = P × LF × 8760 h. CO2 uses Georgia's 2024 average of 672 lb/MWh or 0.37 t/MWh for new gas. Site water is (E / PUE) × WUE, because WUE is litres per IT kWh; power-plant water is E × 4.52 L/kWh. SMR equivalents are E / (300 MW × 90% × 8760 h) by energy and P / 300 MW, rounded up, by capacity.

**Efficiency.** IT energy is E / PUE and the network is 3% of facility energy. New energy is E' = PUE' × (other IT + network × (1 − 50% eligible × saving)). The network model is a 16-leaf, 8-spine, 400G leaf-spine fabric with ECMP. The N-1 policy keeps the fewest spines k such that the busiest leaf's traffic D ≤ 0.8·k·400G and D ≤ (k − 1)·400G, so losing any spine still carries the load. Switches idle at 75% of full power and sleeping spines draw 10%; the burst test assumes full delivery at 100% link load. Waterless cooling that avoids w L/kWh of site water but raises PUE by Δ saves water only if Δ < w / 4.52.

**Flexibility.** The new load is flat (2025 IRP: large loads run around the clock). A share f of each hour's work is a job released at t with deadline t + D. A linear program (SciPy HiGHS) minimizes the peak of grid plus data center load z, subject to:

- every job finishing by its deadline;
- facility load staying at or below the 7 GW contract;
- grid demand plus facility load staying at or below z.

A second stage fills valleys at that peak. The compared methods are:

- **None:** no flexibility.
- **Threshold:** a causal demand-response rule that defers work when the day-ahead forecast exceeds the trailing 30-day 95th percentile of demand.
- **Day-ahead:** each day solves the LP on that day's published forecast, commits the day and carries leftover work forward; hours past midnight reuse the previous day's values.
- **Offline:** a full year of actual demand, which gives the lower bound.
- **Carbon-first:** minimizes CO2 using the hourly average emissions factor.

The offline bound is reached when all flexible load (f·P0 = 1.05 GW) leaves the single peak hour. The OpenAI case treats its 1 GW of flexible demand as a 42% flexible share of the 3.2 GW contract. A fabric that follows the scheduled load changes network energy by under 20 GWh/yr, so the efficiency and scheduling results can be added.

Emission signals are an hourly average factor (EIA national per-fuel rates applied to SOCO's fuel mix) and a marginal factor. The marginal factor is the slope of hourly CO2 changes on fossil generation changes in 96 season × hour bins, after Siler-Evans et al. (2012); the bins span 0.46–0.78 t/MWh. Curtailment headroom is the flat load the 2025 system could add without exceeding its observed peak if that load were curtailed when needed (Norris et al. 2025).

## Key results (7 GW, 75% load)

| | Value |
| --- | --- |
| Annual energy | 46.0 TWh (36.8–55.2 across load factors), 30% of Georgia's 2025 retail sales |
| CO2 / site water / power-plant water | 14–17 Mt/yr / 4–45 MGD / about 150 MGD |
| SMRs | 19.4 by energy; 24 to cover 7 GW (30 with a 26% reserve margin); $90–129B at TVA's draft cost |
| PUE 1.40 → 1.20 | −14.3% energy (0–9% for hyperscale sites already at 1.08–1.22); spine gating −0.2–0.3% |
| Added 2025 SOCO peak | none 5.25 GW; threshold 5.09; day-ahead 4.20 (= offline bound); with efficiency 3.59 |
| Carbon-aware shifting | ≤ 0.7–1.4% CO2 saving; carbon-first raises the added peak to 6.37 GW |
| Headroom | 2.7 GW at 0.25% curtailment, 5.8 GW at 1% |
| Efficiency + day-ahead scheduling | energy −14.4% (39.3 TWh), added peak −32% (5.25 → 3.59 GW), CO2 14.0 → 12.0 Mt, power-plant water 150 → 129 MGD; bills −$479–722M/yr at the PUE 1.40 baseline |

**What is new.** Each method (peak-minimizing LP, carbon-aware shifting, ElasticTree-style spine gating, curtailment headroom) is established. Our contribution is applying them together to measured 2025 Georgia-area grid data. That shows where a simple threshold rule fails (multi-hour summer plateaus), that the utility's day-ahead forecast is enough to reach the offline bound, and how small the carbon and network levers are next to cooling and the peak.

## Assumptions

| Input | Value | Basis |
| --- | --- | --- |
| New data center demand | 7 GW | Scenario: about 85% of the 2025 IRP's 8,200 MW winter peak growth to 2030/31, about 80% from data centers |
| Load factors | 0.60 / 0.75 / 0.90 | Assumption |
| PUE baseline / target | 1.40 / 1.20 | LBNL 2024 U.S. 2023 average / inside LBNL's 2028 range (1.15–1.35) |
| Network share; gateable share | 3%; 50% | LBNL 2024; assumption |
| Fabric size, switch power, traffic profiles | 16 × 8 × 400G; illustrative | Synthetic, swept in `results/network_sweep.csv` |
| Site WUE | 0.15 / 0.36 / 1.9 L per IT kWh | AWS 2024 / LBNL 2023 / illustrative high case |
| Power-plant water | 4.52 L/kWh | LBNL 2024 (national) |
| CO2 | 672 lb/MWh; 0.37 t/MWh; 2.31 / 0.96 / 2.46 lb/kWh coal / gas / oil | EIA Georgia 2024; assumption for new gas; EIA FAQ 74 |
| Flexible share; deadline | 20%; 4 h | Assumption, swept 10–40% and 2–24 h |
| SMR | 300 MW, 90% capacity factor, $17,949/kW first unit, $3.7B later units | IAEA ARIS; assumption; TVA draft 2025 IRP as reported in news; later-unit cost is an analyst estimate |
| Capital costs | CT $836, combined cycle $868, 4-h battery $1,744, SMR $8,936 per kW (2023$) | EIA / Sargent & Lundy 2024 |
| Reserve margin | 26% winter, 20% summer | 2025 IRP |
| Lead times | SMR 66, combined cycle 40–42, CT 40, battery 18 months | EIA / Sargent & Lundy 2024 |
| Electricity price | 7.21–10.87 ¢/kWh | EIA-861 Georgia 2024 industrial–commercial |

## Limitations

- **Data scope.** One weather year (2025) of a multi-state balancing authority. The data centers are flat loads added to that year, ignoring other load growth. Real AI training loads can swing quickly, a separate stability concern.
- **Flexibility assumptions.** Jobs are treated as divisible. The day-ahead method assumes the utility shares its forecast, which EIA publishes only on the operating day. Large uncorrelated forecast errors create new peaks (`results/flexibility_forecast_robustness.csv`), so a real scheduler needs a margin.
- **Peak is not capacity.** A lower peak in one year is not accredited capacity. The model has no transmission, reserve or dispatch, so capital-cost equivalents are indicative only.
- **PUE baseline.** The 14% efficiency saving assumes a national-average baseline; hyperscale sites would save far less.
- **Emissions and water factors.** They use national per-fuel rates and ignore imports and heat-rate differences. The marginal factor is a statistical estimate built from fixed per-fuel rates, so it mostly measures the coal share of hourly fossil changes; slope standard errors are in `results/marginal_emissions.csv`. Indirect water uses a national factor.
- **Network model.** Synthetic, with perfect ECMP balance, single failures and instant wake-up.
- **Reported figures.** Company figures are self-reported, several project figures are announcements, and SMR costs are planning estimates.

## References

Reference documents (`references/`), the five reference papers first:

1. Georgia Power, *2025 Integrated Resource Plan*, Georgia PSC Docket 56002, January 2025.
2. A. Shehabi et al., *2024 United States Data Center Energy Usage Report*, Lawrence Berkeley National Laboratory, December 2024.
3. Amazon, *2024 Sustainability Report*.
4. IAEA ARIS, *Status Report: BWRX-300*, 2024.
5. Carl Vinson Institute of Government, *Tax Incentive Evaluation: Georgia Data Center Sales & Use Tax Exemption*, December 2025.
6. U.S. Energy Information Administration and Sargent & Lundy, *Capital Cost and Performance Characteristics for Utility-Scale Electric Power Generating Technologies* (AEO2025), January 2024.
7. U.S. Energy Information Administration, *Form EIA-930: Hourly and Daily Balancing Authority Operations Report, Instructions*.
8. Georgia Public Service Commission, news release on new rules for large-load customers (contracts and minimum bills above 100 MW), 23 January 2025.
9. Georgia Public Service Commission, news release on certification of 9,885 MW of new resources, Dockets 56298 and 56310, 19 December 2025.
10. Georgia Department of Audits and Accounts, *Tax Incentive Evaluation: Georgia Data Center Sales & Use Tax Exemption*, summary, December 2025, revised January 2026 (but-for job counts 8,505 construction and 1,641 operations).

Other sources:

- **EIA data and figures:**
  - EIA-930 Hourly Electric Grid Monitor (<https://www.eia.gov/electricity/gridmonitor/>);
  - EIA state electricity data and the Georgia 2024 profile (150.0 TWh sales, 672 lb CO2/MWh);
  - EIA-861 2024 prices;
  - EIA FAQ 74, CO2 per kWh by fuel (<https://www.eia.gov/tools/faqs/faq.php?id=74>).
- **Company reports** (global fleet totals):
  - Google 2026 Environmental Report and efficiency page (42.4 TWh data centers in 2025, up from 30.6 TWh in 2024 and equal to 28% of Georgia's retail sales; PUE 1.09; about 65% hourly carbon-free energy);
  - Microsoft 2026 Environmental Data Fact Sheet and datacenter efficiency page (37.0 TWh FY2025, up from 29.8 TWh; 93% renewable match; PUE 1.17, WUE 0.30 L/kWh);
  - Meta 2026 Sustainability Report (24.8 TWh in 2025, up from 18.4 TWh; PUE 1.08, WUE 0.14; Stanton Springs 1.51 TWh);
  - TSMC 2024 annual and sustainability reports (about 25.6 TWh, derived from its renewable share).
- **Georgia projects:**
  - Georgia Power and OpenAI, July 2026 (3,200 MW Project Camellia, up to 1,000 MW flexible demand);
  - company releases for the AWS, Google, Meta, Microsoft and QTS sites (`data/project-inventory.csv`).
- **Georgia supply plans:** 2025 IRP coal extensions (Bowen 1–4; about 1,100 MW at Scherer and Gaston) and up to 400 MW of uprates at Hatch, Vogtle and McIntosh; the 9,885 MW certified in December 2025 includes about 3,700 MW of combined cycle and 3,000 MW of batteries.
- **SMR and nuclear:**
  - TVA draft 2025 IRP BWRX-300 cost ($17,949/kW), as reported by the Southern Alliance for Clean Energy and the Knoxville News Sentinel;
  - OPG Darlington (C$20.9B for four units; first unit delayed past October 2030), World Nuclear News, 2025–2026;
  - NuScale/UAMPS cancellation (2023);
  - Vogtle 3 and 4 (EIA Today in Energy);
  - Lazard *LCOE+*, version 19, 2026 (unsubsidized $/MWh: nuclear 175–255, combined cycle 51–129, utility solar 40–98, wind 37–99).
- **Literature:**
  - B. Heller et al., "ElasticTree: Saving Energy in Data Center Networks," NSDI 2010;
  - T. Benson, A. Akella and D. Maltz, "Network Traffic Characteristics of Data Centers in the Wild," IMC 2010;
  - A. Radovanović et al., "Carbon-Aware Computing for Datacenters," IEEE Trans. Power Systems 38(2), 2023;
  - K. Siler-Evans, I. Azevedo and M. G. Morgan, "Marginal Emissions Factors for the U.S. Electricity System," Environ. Sci. Technol. 46(9), 2012;
  - T. Norris et al., *Rethinking Load Growth*, Duke Nicholas Institute, 2025.
- **News (secondary):** PSC staff estimate of about $20/month residential impact (GPB/AJC, November 2025); Georgia drought emergency (April 2026); Coweta County Project Sail referendum (January 2027).

Optional: `export EIA_API_KEY=...; python3 eia_ga_commercial.py` downloads monthly commercial sales (key from [EIA Open Data](https://www.eia.gov/opendata/register.php)). Commercial sales cannot isolate data-center use.
