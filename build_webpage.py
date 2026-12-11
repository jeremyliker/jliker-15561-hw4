"""Refresh docs/ (the project webpage) from the latest model outputs.

- copies figures/<scope>_all_obs/*.png and figures/fig9_scenario_comparison.png into docs/img/
- writes the metrics from figures/*_all_obs/model_metrics.csv into docs/index.html
Run after crime_regression.py (all three scopes with --keep-gap) and compare_scenarios.py.
"""
import glob
import json
import os
import re
import shutil
import sys

import pandas as pd

SCOPES = ["all_all_obs", "crimes_all_obs", "shootings_all_obs"]
PAGE = os.path.join("docs", "index.html")

missing = [s for s in SCOPES if not os.path.exists(os.path.join("figures", s, "model_metrics.csv"))]
if missing:
    sys.exit(f"Run crime_regression.py --keep-gap for these scopes first: {missing}")

for s in SCOPES:
    os.makedirs(os.path.join("docs", "img", s), exist_ok=True)
    for png in glob.glob(os.path.join("figures", s, "*.png")):
        shutil.copy(png, os.path.join("docs", "img", s))
shutil.copy(os.path.join("figures", "fig9_scenario_comparison.png"), os.path.join("docs", "img"))

m = pd.concat([pd.read_csv(os.path.join("figures", s, "model_metrics.csv")) for s in SCOPES])
cols = ["scenario", "model", "rows", "test_rows", "test_R2", "test_MAE", "test_RMSE",
        "test_WAPE_%", "baseline_MAE", "lookup_rule", "lookup_MAE", "lookup_R2",
        "cv5_R2_mean", "cv5_R2_std"]
data = json.dumps(m[cols].round(4).to_dict(orient="records"))

html = open(PAGE, encoding="utf-8").read()
html, n = re.subn(r"/\*METRICS\*/.*?/\*END\*/", lambda _: f"/*METRICS*/{data}/*END*/", html,
                  flags=re.S)
if n != 1:
    sys.exit("Could not find the /*METRICS*/ block in docs/index.html")
open(PAGE, "w", encoding="utf-8").write(html)
print(f"Updated {PAGE} with {len(m)} model rows and copied charts to docs/img/")
