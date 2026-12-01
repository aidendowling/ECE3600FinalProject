# Powering the Peach State

**Data center energy use in Georgia · ECE 3600 final project**

A transparent scenario model of how proposed data-center demand could affect Georgia’s electricity use, carbon emissions, cooling water consumption, and generation needs. This repository accompanies the *Powering the Peach State* presentation.

## Key results

For the presentation’s assumed **7 GW** of new demand:

| Scenario | Load factor | Annual electricity | Relative to 2024 retail sales |
| --- | ---: | ---: | ---: |
| Low | 60% | 36.8 TWh | 24.5% |
| Mid | 75% | 46.0 TWh | 30.7% |
| High | 90% | 55.2 TWh | 36.8% |

The mid case implies approximately 14–17 million metric tonnes of annual CO₂ under the two modeled emission factors. Direct water consumption ranges from about 5 to 63 million gallons per day across cooling assumptions; the separate national-average electricity-generation factor implies about 150 MGD indirectly. These are conditional estimates, not measured site impacts.

At 300 MW and 90% capacity factor, the mid case is equivalent to about 19.4 SMRs by annual energy, or 23.3 by nameplate capacity. Neither comparison establishes reliable hourly supply or a construction recommendation.

## Quick start

Python 3.10 or newer. The scenario model uses only the standard library:

```bash
python3 model.py
python3 model.py --load-gw 5 --output-dir outputs/custom
python3 -m unittest discover -s tests -v
```

Each run prints a scenario table and writes `results.json` (full results and units) and `scenarios.csv` (scalar results). Calculations retain full precision; display values are rounded.

### Optional EIA trend analysis

```bash
python3 -m venv .venv
source .venv/bin/activate
python3 -m pip install -r requirements.txt
export EIA_API_KEY="your-key"
python3 eia_ga_commercial.py
```

Get a key from [EIA Open Data](https://www.eia.gov/opendata/register.php). The script exports monthly commercial sales and trailing 12-month totals to CSV and PNG. Commercial electricity sales cover many businesses and cannot isolate data-center consumption.

## Repository guide

| File | Purpose |
| --- | --- |
| `model.py` | Energy, carbon, water, and SMR scenarios; JSON/CSV exports |
| `eia_ga_commercial.py` | Optional commercial-sector trend download and plot |
| `docs/methodology.md` | Equations, units, interpretation, and limits |
| `docs/sources.md` | Input provenance and reference review status |
| `docs/project-inventory.csv` | Presentation’s selected Georgia campus inventory |
| `tests/test_model.py` | Numerical and boundary checks |

## Study scope

The presentation follows six parts: problem description, prior work, approach, results, critiques, and references. This code implements the first-order calculations in the approach and results sections. It does not model construction schedules, hourly dispatch, transmission, tariffs, employment, tax policy, or local hydrology.

Read the [methodology](docs/methodology.md) before interpreting the results and the [source notes](docs/sources.md) before citing the inputs. Presentation-derived project and policy claims are recorded as supplied, with independent verification still required.

## Contributing

Keep assumptions explicit and units visible. When updating an input, record its source and reporting period in `docs/sources.md`, rerun the tests, and regenerate results. Keep API keys and generated output out of version control. No software license has been selected; add one only with the authors’ approval.
