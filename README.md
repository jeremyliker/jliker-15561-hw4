# Boston crime by the calendar

Linear regression on 317,245 Boston Police Department incident reports (January 2023 – November 2026). The models measure how much of the variation in **daily and monthly counts** of all incident reports, crimes, and shootings is explained by the calendar: month, day of week, day of year, federal holidays, and a long-term trend. Every model is compared with two non-AI approaches on the same held-out test data.

**Webpage:** `docs/index.html` (served with GitHub Pages from the `docs/` folder).
**Course:** MIT 15.561, Fall 2026, HW 4: AI-Assisted Machine Learning Project.

## Main results (test set = random 30% of days or months)

| Scope | View | Test R² | 5-fold CV R² | Test MAE | Training-mean MAE | Lookup-rule MAE |
|---|---|---|---|---|---|---|
| All incident reports | Combined daily | 0.36 | 0.38 ± 0.02 | 18.2 / day | 25.3 | 20.8 |
| All incident reports | Monthly | 0.63 | 0.55 ± 0.28 | 193 / month | 372 | 316 |
| Crimes only | Combined daily | 0.33 | 0.32 ± 0.03 | 10.8 / day | 13.8 | 11.6 |
| Crimes only | Monthly | 0.70 | 0.46 ± 0.26 | 103 / month | 198 | 118 |
| Shootings | Combined daily | 0.11 | 0.08 ± 0.03 | 1.00 / day | 1.10 | 1.08 |
| Shootings | Monthly | 0.52 | −0.51 ± 1.01 | 6.7 / month | 10.5 | 9.2 |

All observations are kept (including the 8–13 March 2024 recording outage). The full results for every scenario and view are in `figures/scenario_comparison.csv`.

## Reproduce the results

### 1. Requirements
- Python 3.12 (3.10 or later should work)
- About 2.5 minutes of run time and 1 GB of free memory

```powershell
python -m venv .venv
.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
```

`requirements.txt` pins the exact versions that produced the published numbers. `geopandas` is needed only for adding ZIP codes; the regressions themselves use pandas, NumPy, scikit-learn and matplotlib.

### 2. Data
Both input files are included in this repository, so the results reproduce exactly. They are not edited by any script.

The crime data is stored **zipped** (`Boston_Crime_incident_reports.zip`, 13.7 MB) because the CSV is too large for GitHub's 25 MB browser-upload limit. **You don't need to unzip it:** the scripts use `Boston_Crime_incident_reports.csv` if it's in the folder, and otherwise read the CSV straight from the .zip (pandas reads zipped CSVs directly). Both give identical results.

| File | Source | Notes |
|---|---|---|
| `Boston_Crime_incident_reports.zip` (13.7 MB; holds `Boston_Crime_incident_reports.csv`, 58 MB) | [Analyze Boston: Crime Incident Reports](https://data.boston.gov/dataset/crime-incident-reports-august-2015-to-date-source-new-system), Boston Police Department | Retrieved December 2026. 317,245 rows, 18 columns, incidents from 1 Jan 2023 to 7 Dec 2026. License: Open Data Commons PDDL. |
| `zip_boundaries/zipcodes_nt.zip` (2.6 MB) | [MassGIS: ZIP Codes (5-Digit) from HERE](https://www.mass.gov/info-details/massgis-data-zip-codes-5-digit-from-here-navteq) ([direct download](https://s3.us-east-1.amazonaws.com/download.massgis.digital.mass.gov/shapefiles/state/zipcodes_nt.zip)) | Massachusetts ZIP boundary polygons. Boston boundaries revised against USPS in March 2024. Used to add the `ZIPCODE` column. |

**If the zipped CSV in this repository is not available,** download it directly from Analyze Boston and save it in the project folder as `Boston_Crime_incident_reports.csv`:

- Direct CSV download: <https://data.boston.gov/dataset/6220d948-eae2-4e4b-8723-2dc8e67722a3/resource/b973d8cb-eeb2-4e7e-99da-c92938efc9c0/download/tmpu8d7xj3l.csv>
- Resource page (use this if the direct link changes): <https://data.boston.gov/dataset/crime-incident-reports-august-2015-to-date-source-new-system/resource/b973d8cb-eeb2-4e7e-99da-c92938efc9c0>

```powershell
Invoke-WebRequest -Uri "https://data.boston.gov/dataset/6220d948-eae2-4e4b-8723-2dc8e67722a3/resource/b973d8cb-eeb2-4e7e-99da-c92938efc9c0/download/tmpu8d7xj3l.csv" -OutFile "Boston_Crime_incident_reports.csv"
```
On macOS/Linux: `curl -L -o Boston_Crime_incident_reports.csv "<direct link above>"`.

**To use a newer extract** instead, download the CSV from Analyze Boston, save it as `Boston_Crime_incident_reports.csv` in the project folder, and update `START`/`END` near the top of `crime_regression.py`. The Analyze Boston dataset is updated continually, so a newer file will give somewhat different numbers.

### 3. Run everything (one command)
```powershell
python run_all.py
```
This runs the steps below in order and stops at the first failure.

### 4. Or run the steps individually
```powershell
python crime_regression.py --scope all --keep-gap
python crime_regression.py --scope crimes --keep-gap
python crime_regression.py --scope shootings --keep-gap
python crime_regression.py --scope all
python crime_regression.py --scope crimes
python crime_regression.py --scope shootings
python compare_scenarios.py
python build_webpage.py
```

| Option | Meaning |
|---|---|
| `--scope all` | every incident report |
| `--scope crimes` | crimes only (non-crime service calls removed; see `NON_CRIME` in `crime_regression.py`) |
| `--scope shootings` | reports with `SHOOTING = 1` (includes shots-fired and ballistics reports) |
| `--keep-gap` | keep every day, including the 8–13 March 2024 recording outage. Without it, those days are excluded, and March 2024 is dropped from the monthly model. |

The webpage uses the three `--keep-gap` runs. The other three runs feed the outage comparison in `figures/scenario_comparison.csv`.

### 5. Check your results
- `figures/scenario_comparison.csv` should match the table above. With the pinned versions and included data it matches exactly; the random split uses `random_state=42`.
- Open `docs/index.html` in a browser to view the webpage with your outputs.
- `python boston_crime_analysis.py` prints the cleaned dataset: `info()`, `head()`, the source of each ZIP code, and incidents per ZIP.

## Project structure

| File | What it does |
|---|---|
| `boston_crime_analysis.py` | Loads the data (the CSV if present, otherwise the zipped copy) and runs input checks. Drops the empty columns (`OFFENSE_CODE_GROUP`, `UCR_PART`) and `REPORTING_AREA`, and splits `OCCURRED_ON_DATE` into date and time. Adds `ZIPCODE`, `ZIP_SOURCE` and `ZIP_CONFIDENCE`: from Lat/Long by point-in-polygon, otherwise from the street name. Imported by the other scripts. |
| `crime_regression.py` | Builds daily and monthly counts for one scope. Fits the linear regressions (combined daily, monthly, day of week, and day of year for shootings) on a random 70/30 split, with 5-fold cross-validation. Scores the training-mean baseline and the non-AI lookup rule, then writes the charts and CSVs. |
| `compare_scenarios.py` | Combines all scenarios into `figures/scenario_comparison.csv` and `figures/fig9_scenario_comparison.png`. |
| `build_webpage.py` | Copies the charts into `docs/img/` and writes the latest metrics into `docs/index.html`. |
| `run_all.py` | Runs the whole pipeline. |
| `docs/index.html` | The project webpage: problem, why ML, data, model choice, evaluation, findings, non-AI comparison, error handling, limitations, conclusions. |

### Outputs (`figures/<scope>_<all_obs|gap_excluded>/`)
| File | Content |
|---|---|
| `model_metrics.csv` | For each model view: test R², MAE, RMSE, WAPE, training-mean baseline, lookup rule, cross-validated R² |
| `coefficients.csv` | Fitted coefficients (month, weekday, holiday, 1st-of-month, trend) |
| `fig1_daily_over_time.png` | Daily counts with a 30-day average |
| `fig2_monthly_train_test.png` | Monthly totals, coloured by train/test |
| `fig3_month_and_weekday_effects.png` | Month and weekday effects from the combined daily model |
| `fig4_actual_vs_predicted.png` | Actual vs. predicted on the test set |
| `fig5_residuals_over_time.png` | Test-set residuals over time |
| `fig6_model_vs_baseline.png` | Regression vs. training-mean error |
| `fig7_day_of_week.png` | Mean per weekday with 95% CI |
| `fig8_day_of_year.png` | Day-of-year seasonal curve (shootings only) |

## Method in brief
- **Target:** number of reports per day (1,430 days) or per month (47 months), from 1 Jan 2023 to 30 Nov 2026. December 2026 is a partial month and is excluded.
- **Features:** indicator columns for month and weekday (January and Monday are the reference categories), a federal-holiday flag, a 1st-of-month flag (undated reports cluster on the 1st), a linear trend in years, and for the day-of-year view, three sine/cosine harmonics of the day of year.
- **Model:** ordinary least squares (`sklearn.linear_model.LinearRegression`).
- **Evaluation:** random 70/30 train/test split (`random_state=42`); the monthly split is stratified by calendar month. Also 5-fold cross-validation with shuffling. Metrics are R², MAE, RMSE, and WAPE (total absolute error ÷ total actual), which is used instead of MAPE because some days have zero shootings.
- **Non-AI comparisons** on the same test rows:
  - the training mean;
  - a lookup rule that predicts the training average for the same calendar key: month × weekday for daily counts, month for monthly totals, weekday, or calendar date.

## Error and input handling
- **Missing data file or required columns:** the script exits with a message saying what to download or which columns are missing.
- **Unreadable dates:** coerced to missing, counted, reported and dropped.
- **`SHOOTING` values other than 0/1:** set to 0 and reported.
- **Bad coordinates:** non-numeric values, or points outside the Boston area (such as 0/0 placeholders), are blanked so they can't be given a wrong ZIP code.
- **Days with no reports:** filled with 0, not dropped.
- **A scope with no rows:** the run stops with a message.
- **Lookup rule:** a calendar key missing from training falls back to the training mean.
- **Missing model outputs:** `build_webpage.py` stops if the outputs it needs have not been generated.

## Limitations
- **The random split measures explanation, not forecasting.** Neighbouring days are similar, so daily scores are slightly optimistic. A chronological split would test forecasting.
- **Counts reflect reporting and recording practice**, such as the outage and the 1st-of-month spike, not just underlying crime.
- **The crime definition is a judgment call:** the `NON_CRIME` list decides which categories are excluded.
- **Shootings are rare counts:** Poisson regression would be a better fit. Linear regression was kept so all three scopes are comparable.
- **Monthly results are unstable:** they rest on 47 rows, as the cross-validation spread shows.
- **No weather, event or location features.**
- **Citywide calendar patterns only:** the results must not be used to target individuals or neighbourhoods.

## Data credits
City of Boston, Analyze Boston, *Crime Incident Reports* (Open Data Commons Public Domain Dedication and License). MassGIS (Bureau of Geographic Information), *ZIP Codes (5-Digit) from HERE (Navteq)*.
