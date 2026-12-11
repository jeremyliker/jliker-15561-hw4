"""
Linear regression of Boston incident levels - several "views" of the calendar.

- Data: cleaned DataFrame from boston_crime_analysis.py (CSV is not modified)
- Scopes (--scope):
    all       : every incident report
    crimes    : crimes only (non-crime service calls removed - see NON_CRIME)
    shootings : incidents flagged SHOOTING = 1 (includes shots-fired / ballistics reports)
- Period: 2023-01-01 to 2026-11-30 (Dec 2026 is a partial month and is dropped)
- Split: random 70/30 train/test (random_state=42), separately for each model view:
    * Combined daily : daily counts ~ month + day-of-week + 1st-of-month + holiday + trend
    * Monthly        : monthly totals ~ month dummies + trend
                       (split stratified by calendar month so every month is trained on)
    * Day of week    : daily counts ~ day-of-week dummies only
    * Day of year    : daily counts ~ smooth seasonal curve over the year
                       (sin/cos of day-of-year, 3 harmonics)   [shootings scope]
- Data gap: 2024-03-08..2024-03-13 has almost no records (recording outage).
  Default excludes those days (and March 2024 from the monthly model);
  --keep-gap keeps every observation.
- Evaluation: test R^2 / MAE / RMSE / WAPE vs. a baseline that predicts the training
  mean, plus 5-fold cross-validated R^2.  WAPE = sum|error| / sum(actual), used
  instead of MAPE because shootings have many zero days.

Examples:
  python crime_regression.py --scope all --keep-gap
  python crime_regression.py --scope shootings --keep-gap
Figures/metrics go to ./figures/<scope>_<all_obs|gap_excluded>/
"""
import argparse
import os
import warnings

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
import numpy as np
import pandas as pd
from pandas.tseries.holiday import USFederalHolidayCalendar
from sklearn.linear_model import LinearRegression
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import KFold, cross_val_score, train_test_split

warnings.filterwarnings("ignore")
from boston_crime_analysis import df  # noqa: E402  (cleaned data, ZIPs etc.)

ap = argparse.ArgumentParser()
ap.add_argument("--scope", choices=["crimes", "all", "shootings"], default="crimes")
ap.add_argument("--keep-gap", action="store_true",
                help="keep the 8-13 Mar 2024 recording outage (all observations)")
ARGS = ap.parse_args()

SEED = 42
START, END = "2023-01-01", "2026-11-30"
GAP_START, GAP_END = "2024-03-08", "2024-03-13"   # recording outage
SCENARIO = f"{ARGS.scope}_{'all_obs' if ARGS.keep_gap else 'gap_excluded'}"
OUT = os.path.join("figures", SCENARIO)
os.makedirs(OUT, exist_ok=True)
NOUN, WHAT = {
    "crimes": ("crimes", "crime incidents"),
    "all": ("incidents", "incident reports (all types)"),
    "shootings": ("shootings", "shooting incidents"),
}[ARGS.scope]
NOUN_CAP = NOUN.capitalize()
print(f"Scenario: {SCENARIO}")

# ---------------------------------------------------------------------------
# 1. Select rows for the scope
# ---------------------------------------------------------------------------
NON_CRIME = (
    r"^(INVESTIGATE (PERSON|PROPERTY)|SICK|M/V ACCIDENT|TOWED MOTOR VEHICLE|"
    r"PROPERTY - (LOST|FOUND|ACCIDENTAL|STOLEN THEN RECOVERED)|MISSING PERSON|"
    r"SUDDEN DEATH|DEATH INVESTIGATION|SERVICE TO OTHER AGENCY|FIRE REPORT|"
    r"LANDLORD - TENANT|ANIMAL INCIDENTS|RECOVERED - MV|BALLISTICS EVIDENCE|"
    r"FIREARM/WEAPON - (FOUND|LOST|ACCIDENTAL)|M/V PLATES - LOST|SEARCH WARRANT|"
    r"WARRANT ARREST|FUGITIVE FROM JUSTICE|VERBAL DISPUTE|HARBOR INCIDENT|"
    r"SUICIDE|PRISONER - SUICIDE|DANGEROUS OR HAZARDOUS|INJURY BICYCLE|"
    r"AIRCRAFT INCIDENTS|CHILD REQUIRING ASSISTANCE|PROTECTIVE CUSTODY|"
    r"EXPLOSIVES - TURNED IN|TRUANCY|NOISY PARTY|JUSTIFIABLE HOMICIDE)"
)
in_period = df["OCCURRED_DATE"].between(START, END)
if ARGS.scope == "crimes":
    keep = ~df["OFFENSE_DESCRIPTION"].str.upper().str.contains(NON_CRIME, regex=True)
elif ARGS.scope == "shootings":
    keep = df["SHOOTING"].eq(1)
else:
    keep = pd.Series(True, index=df.index)
rows = df[in_period & keep]
if rows.empty:                                        # guard: nothing to model
    raise SystemExit(f"No rows for scope '{ARGS.scope}' between {START} and {END}.")
print(f"All incidents in period: {in_period.sum():,}  |  rows modelled: {len(rows):,} "
      f"({len(rows) / in_period.sum():.1%})")

# ---------------------------------------------------------------------------
# 2. Aggregate to daily and monthly counts
# ---------------------------------------------------------------------------
all_days = pd.date_range(START, END, freq="D")
daily = (rows.groupby("OCCURRED_DATE").size()
         .reindex(all_days, fill_value=0).rename("count").to_frame())
daily["month"] = daily.index.month
daily["dow"] = daily.index.dayofweek                             # 0 = Monday
daily["doy"] = daily.index.dayofyear
daily["trend"] = (daily.index - daily.index[0]).days / 365.25     # years since start
daily["first_of_month"] = (daily.index.day == 1).astype(float)   # undated reports -> 1st
holidays = USFederalHolidayCalendar().holidays(START, END)
daily["holiday"] = daily.index.isin(holidays).astype(float)

monthly = daily["count"].resample("MS").sum().to_frame()
if not ARGS.keep_gap:
    monthly = monthly.drop(pd.Timestamp(GAP_START).to_period("M").start_time)  # incomplete
    daily = daily.drop(pd.date_range(GAP_START, GAP_END))
monthly["month"] = monthly.index.month
monthly["trend"] = ((monthly.index.year - 2023) * 12 + monthly.index.month - 1) / 12.0

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun",
          "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
DOWS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
HARMONICS = 3


# ---------------------------------------------------------------------------
# 3. Feature builders (January / Monday = reference category)
# ---------------------------------------------------------------------------
def month_dummies(frame):
    X = pd.get_dummies(pd.Categorical(frame["month"], categories=range(1, 13)),
                       prefix="m", drop_first=True, dtype=float)
    X.columns = [MONTHS[int(c.split("_")[1]) - 1] for c in X.columns]
    return X


def dow_dummies(frame):
    X = pd.get_dummies(pd.Categorical(frame["dow"], categories=range(7)),
                       prefix="d", drop_first=True, dtype=float)
    X.columns = [DOWS[int(c.split("_")[1])] for c in X.columns]
    return X


def doy_harmonics(frame):
    angle = 2 * np.pi * frame["doy"].to_numpy() / 365.25
    return pd.DataFrame({f"{f}{k}": fn(k * angle) for k in range(1, HARMONICS + 1)
                         for f, fn in (("sin", np.sin), ("cos", np.cos))})


def x_combined(frame):
    X = pd.concat([month_dummies(frame), dow_dummies(frame)], axis=1)
    X["first_of_month"] = frame["first_of_month"].to_numpy()
    X["holiday"] = frame["holiday"].to_numpy()
    X["trend_per_year"] = frame["trend"].to_numpy()
    return X


def x_monthly(frame):
    X = month_dummies(frame)
    X["trend_per_year"] = frame["trend"].to_numpy()
    return X


# name, frame, feature builder, stratify split by calendar month?, unit,
# non-AI lookup keys (historical-average table a planner could build by hand)
VIEWS = [
    ("Combined daily", daily, x_combined, False, "per day", ["month", "dow"]),
    ("Monthly", monthly, x_monthly, True, "per month", ["month"]),
    ("Day of week", daily, dow_dummies, False, "per day", ["dow"]),
]
if ARGS.scope == "shootings":
    VIEWS.insert(2, ("Day of year", daily, doy_harmonics, False, "per day", ["doy"]))


# ---------------------------------------------------------------------------
# 4. Fit + evaluate each view
# ---------------------------------------------------------------------------
def lookup_predict(frame, train_idx, test_idx, keys):
    """Non-AI rule: average of the training rows with the same key(s), e.g. the same
    calendar month and weekday. Unseen keys fall back to the overall training mean."""
    train = frame.loc[train_idx]
    table = train.groupby(keys)["count"].mean()
    test_keys = pd.MultiIndex.from_frame(frame.loc[test_idx, keys]) if len(keys) > 1 \
        else pd.Index(frame.loc[test_idx, keys[0]])
    pred = table.reindex(test_keys).to_numpy()
    return np.where(np.isnan(pred), train["count"].mean(), pred)


def run(name, frame, builder, stratify, unit, lookup_keys):
    X = builder(frame)
    X.index = frame.index
    y = frame["count"].astype(float)
    X_tr, X_te, y_tr, y_te = train_test_split(
        X, y, test_size=0.30, random_state=SEED,
        stratify=frame["month"] if stratify else None)
    model = LinearRegression().fit(X_tr, y_tr)
    pred_tr, pred_te = model.predict(X_tr), model.predict(X_te)
    base_te = np.full(len(y_te), y_tr.mean())           # baseline: training mean
    look_te = lookup_predict(frame, y_tr.index, y_te.index, lookup_keys)
    cv = cross_val_score(LinearRegression(), X, y, scoring="r2",
                         cv=KFold(5, shuffle=True, random_state=SEED))
    m = {
        "model": name, "rows": len(y), "train_rows": len(y_tr), "test_rows": len(y_te),
        "features": X.shape[1],
        "train_R2": r2_score(y_tr, pred_tr), "test_R2": r2_score(y_te, pred_te),
        "test_MAE": mean_absolute_error(y_te, pred_te),
        "test_RMSE": mean_squared_error(y_te, pred_te) ** 0.5,
        "test_WAPE_%": np.abs(y_te - pred_te).sum() / y_te.sum() * 100,
        "baseline_MAE": mean_absolute_error(y_te, base_te),
        "baseline_R2": r2_score(y_te, base_te),
        "lookup_rule": " x ".join(lookup_keys),
        "lookup_MAE": mean_absolute_error(y_te, look_te),
        "lookup_R2": r2_score(y_te, look_te),
        "cv5_R2_mean": cv.mean(), "cv5_R2_std": cv.std(),
    }
    return dict(name=name, unit=unit, metrics=m, model=model, X=X, frame=frame,
                coefs=pd.Series(model.coef_, index=X.columns), intercept=model.intercept_,
                y_tr=y_tr, y_te=y_te, pred_tr=pred_tr, pred_te=pred_te)


RES = {v[0]: run(*v) for v in VIEWS}
res_d, res_m = RES["Combined daily"], RES["Monthly"]

metrics = pd.DataFrame([r["metrics"] for r in RES.values()]).set_index("model")
metrics.assign(scenario=SCENARIO).round(3).to_csv(f"{OUT}/model_metrics.csv")
coef_rows = []
for r in RES.values():
    for feat, val in r["coefs"].items():
        coef_rows.append({"model": r["name"], "feature": feat, "coef": val})
    coef_rows.append({"model": r["name"], "feature": "intercept", "coef": r["intercept"]})
    coef_rows.append({"model": r["name"], "feature": "mean_count",
                      "coef": r["frame"]["count"].mean()})
pd.DataFrame(coef_rows).round(4).to_csv(f"{OUT}/coefficients.csv", index=False)

pd.set_option("display.width", 220)
print("\n=== Model performance (test = random 30%) ===")
print(metrics.round(3).T)
for r in RES.values():
    if r["name"] == "Day of year":
        continue
    print(f"\n{r['name']} coefficients ({NOUN} {r['unit']}), intercept = {r['intercept']:.2f}")
    print(r["coefs"].round(3).to_string())

# ---------------------------------------------------------------------------
# 5. Figures  (palette: dataviz reference slots 1-2; text/grid neutrals)
# ---------------------------------------------------------------------------
BLUE, ORANGE = "#257de0", "#f47230"
BLUE_LIGHT = "#b6d5f8"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
    "axes.labelcolor": INK2, "axes.edgecolor": GRID, "axes.titlesize": 12,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "axes.titlecolor": INK,
    "xtick.color": INK2, "ytick.color": INK2, "axes.grid": True, "grid.color": GRID,
    "grid.linewidth": 0.8, "axes.axisbelow": True, "axes.spines.top": False,
    "axes.spines.right": False, "legend.frameon": False, "figure.dpi": 150,
})
DEC = 2 if ARGS.scope == "shootings" else 1      # decimals for small counts
GAP_NOTE = (f"Dip = 8-13 Mar 2024 recording outage "
            f"({'kept in model' if ARGS.keep_gap else 'excluded'})")


def subtitle(ax, text):
    ax.text(0, 1.02, text, transform=ax.transAxes, color=INK2, fontsize=9, va="bottom")


def save(fig, fname):
    fig.tight_layout()
    fig.savefig(f"{OUT}/{fname}", bbox_inches="tight", facecolor="white")
    plt.close(fig)


def effect_bars(ax, eff, fmt):
    bars = ax.bar(eff.index, eff.values, color=[BLUE if v >= 0 else ORANGE for v in eff.values],
                  width=0.7, edgecolor="white", lw=2)
    ax.axhline(0, color=INK2, lw=0.8)
    for b, v in zip(bars, eff.values):
        if v != 0:
            ax.annotate(fmt.format(v), (b.get_x() + b.get_width() / 2, v),
                        xytext=(0, 3 if v > 0 else -11), textcoords="offset points",
                        ha="center", fontsize=8, color=INK2)


# Fig 1 - daily counts over time
fig, ax = plt.subplots(figsize=(11, 4))
plot_d = daily["count"].reindex(all_days)
ax.plot(plot_d.index, plot_d, color=BLUE_LIGHT, lw=0.8, label="Daily count")
ax.plot(plot_d.index, plot_d.rolling(30, center=True, min_periods=20).mean(),
        color=BLUE, lw=2, label="30-day average")
ax.set_title(f"Daily {WHAT}, Boston (Jan 2023 - Nov 2026)", pad=22)
subtitle(ax, "Seasonal summer peaks and winter dips repeat every year. " + GAP_NOTE)
ax.set_ylabel(f"{NOUN_CAP} per day")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
ax.legend(loc="upper left", ncol=2)
save(fig, "fig1_daily_over_time.png")

# Fig 2 - monthly totals over time, coloured by train/test membership
fig, ax = plt.subplots(figsize=(11, 4))
tr_idx, te_idx = res_m["y_tr"].index, res_m["y_te"].index
ax.plot(monthly.index, monthly["count"], color=GRID, lw=2, zorder=1)
ax.scatter(tr_idx, monthly.loc[tr_idx, "count"], s=48, color=BLUE,
           edgecolor="white", lw=1.5, zorder=2, label=f"Train ({len(tr_idx)} months)")
ax.scatter(te_idx, monthly.loc[te_idx, "count"], s=48, color=ORANGE,
           edgecolor="white", lw=1.5, zorder=3, label=f"Test ({len(te_idx)} months)")
ax.set_title(f"Monthly {WHAT} totals and the random 70/30 split", pad=22)
subtitle(ax, "Test months are scattered across the whole period (random split, stratified by month)")
ax.set_ylabel(f"{NOUN_CAP} per month")
ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
ax.legend(loc="lower right", ncol=2)
save(fig, "fig2_monthly_train_test.png")

# Fig 3 - month + weekday effects from the combined daily model
fig, axes = plt.subplots(1, 2, figsize=(12, 4.2), gridspec_kw={"width_ratios": [12, 7]})
fmt = "{:+.2f}" if DEC == 2 else "{:+.0f}"
effect_bars(axes[0], pd.concat([pd.Series({"Jan": 0.0}), res_d["coefs"][MONTHS[1:]]]), fmt)
axes[0].set_title(f"Month effect on daily {NOUN} (vs. January)", pad=22)
subtitle(axes[0], "Combined daily model, holding weekday, holidays, 1st-of-month and trend constant")
axes[0].set_ylabel(f"Extra {NOUN} per day vs. January")
effect_bars(axes[1], pd.concat([pd.Series({"Mon": 0.0}), res_d["coefs"][DOWS[1:]]]), fmt)
axes[1].set_title("Day-of-week effect (vs. Monday)", pad=22)
subtitle(axes[1], "Same combined daily model")
axes[1].set_ylabel(f"Extra {NOUN} per day vs. Monday")
save(fig, "fig3_month_and_weekday_effects.png")

# Fig 4 - actual vs predicted on the test set, one panel per view
n = len(RES)
fig, axes = plt.subplots(1, n, figsize=(5.6 * n, 5))
for ax, r in zip(axes, RES.values()):
    yt, pt = r["y_te"].to_numpy(), r["pred_te"]
    lo, hi = min(yt.min(), pt.min()), max(yt.max(), pt.max())
    pad = (hi - lo) * 0.05
    ax.plot([lo - pad, hi + pad], [lo - pad, hi + pad], color=INK2, lw=1, ls="--",
            label="Perfect prediction")
    many = len(yt) > 60
    jitter = (np.random.default_rng(0).uniform(-0.25, 0.25, len(yt))
              if ARGS.scope == "shootings" and many else 0)
    ax.scatter(yt + jitter, pt, s=14 if many else 56, color=BLUE, alpha=0.5 if many else 1,
               edgecolor="white", lw=0.5 if many else 1.5, label="Test observation")
    m = r["metrics"]
    ax.set_title(f"{r['name']}: actual vs. predicted", pad=22)
    subtitle(ax, f"Test R² = {m['test_R2']:.2f}   MAE = {m['test_MAE']:.{DEC}f}   n = {m['test_rows']}")
    ax.set_xlabel(f"Actual {NOUN} {r['unit']}" + (" (jittered)" if not isinstance(jitter, int) else ""))
    ax.set_ylabel(f"Predicted {NOUN} {r['unit']}")
    ax.legend(loc="upper left")
save(fig, "fig4_actual_vs_predicted.png")

# Fig 5 - residuals over time (test set), one row per view
fig, axes = plt.subplots(n, 1, figsize=(11, 3.2 * n), sharex=True)
for ax, r in zip(axes, RES.values()):
    resid = (r["y_te"] - r["pred_te"]).sort_index()
    ax.axhline(0, color=INK2, lw=0.8)
    if r["unit"] == "per day":
        ax.scatter(resid.index, resid.values, s=8, color=BLUE, alpha=0.6)
    else:
        ax.vlines(resid.index, 0, resid.values, color=BLUE, lw=2)
        ax.scatter(resid.index, resid.values, s=40, color=BLUE, edgecolor="white", lw=1.5,
                   zorder=3)
    ax.set_title(f"{r['name']} residuals (actual - predicted), test set", pad=22)
    subtitle(ax, f"Points above 0 = more {NOUN} than the model expected")
    ax.set_ylabel(f"{NOUN_CAP} {r['unit']}")
axes[-1].xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
save(fig, "fig5_residuals_over_time.png")

# Fig 6 - model vs baseline error, one panel per view
fig, axes = plt.subplots(1, n, figsize=(4.4 * n, 4))
for ax, r in zip(axes, RES.values()):
    m = r["metrics"]
    vals = [m["baseline_MAE"], m["test_MAE"]]
    bars = ax.bar(["Baseline\n(training mean)", "Linear\nregression"], vals,
                  color=[GRID, BLUE], width=0.55, edgecolor="white", lw=2)
    for b, v in zip(bars, vals):
        ax.annotate(f"{v:,.{DEC}f}", (b.get_x() + b.get_width() / 2, v), xytext=(0, 3),
                    textcoords="offset points", ha="center", color=INK)
    cut = 1 - m["test_MAE"] / m["baseline_MAE"]
    ax.set_title(f"{r['name']}: test MAE", pad=22)
    subtitle(ax, f"Regression cuts average error by {cut:.0%}")
    ax.set_ylabel(f"Mean absolute error ({NOUN} {r['unit']})")
save(fig, "fig6_model_vs_baseline.png")

# Fig 7 - day-of-week view: average per weekday (all days) + model fit
r = RES["Day of week"]
g = daily.groupby("dow")["count"]
avg, ci = g.mean(), 1.96 * g.std() / np.sqrt(g.size())
fig, ax = plt.subplots(figsize=(8, 4.2))
bars = ax.bar(DOWS, avg.values, yerr=ci.values, color=BLUE, width=0.65, edgecolor="white",
              lw=2, error_kw=dict(ecolor=INK2, lw=1, capsize=4))
ax.axhline(daily["count"].mean(), color=INK2, lw=1, ls="--", label="Overall daily average")
for b, v in zip(bars, avg.values):          # value inside the bar, clear of the CI whisker
    ax.annotate(f"{v:.{DEC}f}", (b.get_x() + b.get_width() / 2, v), xytext=(0, -14),
                textcoords="offset points", ha="center", fontsize=8, color="white",
                fontweight="bold")
m = r["metrics"]
lo = max(0, (avg - ci).min() * (0.85 if ARGS.scope != "shootings" else 0))
ax.set_ylim(lo, (avg + ci).max() * 1.08)
ax.set_title(f"Day-of-week model: average {NOUN} per day", pad=22)
subtitle(ax, f"Bars = mean per weekday with 95% CI.  Day of week alone: test R² = "
             f"{m['test_R2']:.2f}, MAE = {m['test_MAE']:.{DEC}f}")
ax.set_ylabel(f"{NOUN_CAP} per day")
ax.legend(loc="upper left")
save(fig, "fig7_day_of_week.png")

# Fig 8 - day-of-year view (shootings scope)
if "Day of year" in RES:
    r = RES["Day of year"]
    by_doy = daily.groupby("doy")["count"].mean()
    grid = pd.DataFrame({"doy": np.arange(1, 367)})
    curve = r["model"].predict(doy_harmonics(grid))
    smooth = pd.concat([by_doy.iloc[-15:], by_doy, by_doy.iloc[:15]]).rolling(
        31, center=True).mean().iloc[15:-15]
    fig, ax = plt.subplots(figsize=(11, 4.4))
    ax.scatter(by_doy.index, by_doy.values, s=10, color=BLUE_LIGHT,
               label="Average for that calendar day (2023-2026)")
    ax.plot(smooth.index, smooth.values, color=BLUE, lw=2, label="31-day moving average")
    ax.plot(grid["doy"], curve, color=ORANGE, lw=2, label="Day-of-year model fit")
    for d in by_doy.nlargest(3).index:
        date = pd.Timestamp("2023-01-01") + pd.Timedelta(days=int(d) - 1)
        ax.annotate(date.strftime("%b %d"), (d, by_doy[d]), xytext=(4, 0),
                    textcoords="offset points", fontsize=8, color=INK2, va="center")
    month_starts = pd.date_range("2023-01-01", periods=12, freq="MS").dayofyear
    ax.set_xticks(month_starts, MONTHS)
    m = r["metrics"]
    ax.set_title(f"Day-of-year model: {NOUN} across the calendar year", pad=22)
    subtitle(ax, f"Smooth seasonal curve ({HARMONICS} sine/cosine harmonics).  Test R² = "
                 f"{m['test_R2']:.2f}, MAE = {m['test_MAE']:.2f}")
    ax.set_ylabel(f"{NOUN_CAP} per day")
    ax.set_ylim(top=by_doy.max() * 1.3)        # head-room so the legend clears the points
    ax.legend(loc="upper left", ncol=3)
    save(fig, "fig8_day_of_year.png")

print(f"\nFigures saved to ./{OUT}/")
