"""Compare crime_regression.py scenarios (run that script for each scenario first).

Writes figures/scenario_comparison.csv and figures/fig9_scenario_comparison.png
(the chart uses the all-observations runs of each scope).
"""
import glob
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

SCOPES = [("all_all_obs", "All incident reports"),
          ("crimes_all_obs", "Crimes only"),
          ("shootings_all_obs", "Shootings")]
VIEWS = ["Combined daily", "Day of week", "Day of year", "Monthly"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DOWS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

m = pd.concat([pd.read_csv(f) for f in glob.glob("figures/*/model_metrics.csv")])
m = m.set_index(["scenario", "model"]).sort_index()
cols = ["rows", "features", "test_R2", "cv5_R2_mean", "cv5_R2_std", "test_MAE",
        "baseline_MAE", "test_WAPE_%"]
m[cols].round(3).to_csv("figures/scenario_comparison.csv")
pd.set_option("display.width", 220)
print(m[cols].round(3))


def effects(scenario, model, levels, ref):
    """Coefficients as % of the series' average daily count (reference level = 0)."""
    c = pd.read_csv(os.path.join("figures", scenario, "coefficients.csv"))
    c = c[c["model"] == model].set_index("feature")["coef"]
    mean = c["mean_count"]
    out = pd.Series(0.0, index=levels)
    out.update(c.reindex([l for l in levels if l != ref]))
    return out / mean * 100


# ---------------------------------------------------------------- figure
COLORS = ["#257de0", "#f47230", "#00b894"]     # dataviz categorical slots 1-3
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.labelcolor": INK2, "axes.edgecolor": GRID, "axes.titlesize": 12,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlecolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID,
    "axes.axisbelow": True, "axes.spines.top": False, "axes.spines.right": False,
    "legend.frameon": False, "figure.dpi": 150,
})
fig, axes = plt.subplots(3, 1, figsize=(12, 13))
w = 0.26


def sub(ax, t):
    ax.text(0, 1.02, t, transform=ax.transAxes, color=INK2, fontsize=9)


# Panel 1 - test R^2 by model view and scope
ax = axes[0]
x = np.arange(len(VIEWS))
for i, ((sc, lab), col) in enumerate(zip(SCOPES, COLORS)):
    vals = [m.loc[(sc, v), "test_R2"] if (sc, v) in m.index else np.nan for v in VIEWS]
    bars = ax.bar(x + (i - 1) * w, vals, w, color=col, edgecolor="white", lw=2, label=lab)
    for b, v in zip(bars, vals):
        if not np.isnan(v):
            ax.annotate(f"{v:.2f}", (b.get_x() + b.get_width() / 2, max(v, 0)), xytext=(0, 3),
                        textcoords="offset points", ha="center", fontsize=8, color=INK2)
ax.set_xticks(x, VIEWS)
ax.set_ylim(0, 1)
ax.set_ylabel("Test R² (random 30% hold-out)")
ax.set_title("How much each calendar view explains (all observations kept)", pad=22)
sub(ax, "Day-of-year model was fitted for shootings only")
ax.legend(loc="upper left", ncol=3)

# Panel 2 - month effects (% of avg day), combined daily model
ax = axes[1]
xm = np.arange(12)
for i, ((sc, lab), col) in enumerate(zip(SCOPES, COLORS)):
    e = effects(sc, "Combined daily", MONTHS, "Jan")
    ax.bar(xm + (i - 1) * w, e.values, w, color=col, edgecolor="white", lw=1.5, label=lab)
ax.axhline(0, color=INK2, lw=0.8)
ax.set_xticks(xm, MONTHS)
ax.set_ylabel("Effect vs. January, % of an average day")
ax.set_title("Seasonality: month effect by scope (combined daily model)", pad=22)
sub(ax, "Coefficients scaled by each series' own daily average so the shapes are comparable")
ax.legend(loc="upper left", ncol=3)

# Panel 3 - day-of-week effects (% of avg day), day-of-week model
ax = axes[2]
xd = np.arange(7)
for i, ((sc, lab), col) in enumerate(zip(SCOPES, COLORS)):
    e = effects(sc, "Day of week", DOWS, "Mon")
    ax.bar(xd + (i - 1) * w, e.values, w, color=col, edgecolor="white", lw=1.5, label=lab)
ax.axhline(0, color=INK2, lw=0.8)
ax.set_xticks(xd, DOWS)
ax.set_ylabel("Effect vs. Monday, % of an average day")
ax.set_title("Day of week: shootings peak on weekends, other reports drop", pad=22)
sub(ax, "Day-of-week model coefficients, scaled by each series' daily average")
ax.legend(loc="lower left", ncol=3)

fig.tight_layout()
fig.savefig("figures/fig9_scenario_comparison.png", bbox_inches="tight", facecolor="white")
print("\nSaved figures/fig9_scenario_comparison.png and figures/scenario_comparison.csv")
