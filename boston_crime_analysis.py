import os
import sys

import pandas as pd

pd.set_option("display.width", 250)
pd.set_option("display.max_columns", None)

CSV_FILE = "Boston_Crime_incident_reports.csv"
ZIP_DATA = "Boston_Crime_incident_reports.zip"   # same CSV, zipped (13.7 MB) for GitHub

# Columns to leave out while reading (the CSV file itself is not modified)
DROP_COLS = ["OFFENSE_CODE_GROUP", "UCR_PART", "REPORTING_AREA"]

REQUIRED = ["INCIDENT_NUMBER", "OFFENSE_DESCRIPTION", "DISTRICT", "SHOOTING",
            "OCCURRED_ON_DATE", "STREET", "Lat", "Long"]

# --- Input checks: fail with a clear message instead of a stack trace ---------
# Use the CSV if present, otherwise the zipped copy (pandas reads the .zip directly)
DATA_FILE = CSV_FILE if os.path.exists(CSV_FILE) else ZIP_DATA
if not os.path.exists(DATA_FILE):
    sys.exit(f"Data file not found: {CSV_FILE} or {ZIP_DATA}. Download it from Analyze Boston "
             "(Crime Incident Reports) into this folder:\n"
             "  direct CSV: https://data.boston.gov/dataset/6220d948-eae2-4e4b-8723-2dc8e67722a3/"
             "resource/b973d8cb-eeb2-4e7e-99da-c92938efc9c0/download/tmpu8d7xj3l.csv\n"
             "  page:       https://data.boston.gov/dataset/crime-incident-reports-august-2015-"
             "to-date-source-new-system/resource/b973d8cb-eeb2-4e7e-99da-c92938efc9c0")
df = pd.read_csv(
    DATA_FILE,
    usecols=lambda col: col not in DROP_COLS,
    low_memory=False,
)
missing = [c for c in REQUIRED if c not in df.columns]
if missing:
    sys.exit(f"{DATA_FILE} is missing required columns: {missing}")

# Unparseable dates -> NaT and dropped (reported), instead of crashing the run
occurred = pd.to_datetime(df["OCCURRED_ON_DATE"], format="ISO8601", errors="coerce")
bad_dates = occurred.isna()
if bad_dates.any():
    print(f"[check] dropping {bad_dates.sum():,} rows with unreadable OCCURRED_ON_DATE")
    df, occurred = df[~bad_dates].reset_index(drop=True), occurred[~bad_dates].reset_index(drop=True)

# SHOOTING must be 0/1; anything else (blank, 'Y', text) is treated as 0 and reported
shoot = pd.to_numeric(df["SHOOTING"], errors="coerce")
if (~shoot.isin([0, 1])).any():
    print(f"[check] {(~shoot.isin([0, 1])).sum():,} SHOOTING values not 0/1 -> set to 0")
df["SHOOTING"] = shoot.where(shoot.isin([0, 1]), 0).astype(int)

# Coordinates: non-numeric or outside the Boston area (e.g. 0/0 or -1 placeholders)
# are blanked so they cannot be matched to a wrong ZIP code
for c in ("Lat", "Long"):
    df[c] = pd.to_numeric(df[c], errors="coerce")
bad_xy = df["Lat"].notna() & ~(df["Lat"].between(41.9, 42.6) & df["Long"].between(-71.4, -70.6))
if bad_xy.any():
    print(f"[check] blanking {bad_xy.sum():,} coordinates outside the Boston area")
    df.loc[bad_xy, ["Lat", "Long"]] = float("nan")

# Split OCCURRED_ON_DATE into separate date and time columns
pos = df.columns.get_loc("OCCURRED_ON_DATE")
df.insert(pos, "OCCURRED_DATE", pd.to_datetime(occurred.dt.date))  # datetime64, e.g. 2023-01-27
df.insert(pos + 1, "OCCURRED_TIME", occurred.dt.time)               # e.g. 22:44:00
df = df.drop(columns="OCCURRED_ON_DATE")

# ---------------------------------------------------------------------------
# Add ZIPCODE from Lat/Long using MassGIS 5-digit ZIP code boundary polygons
# (zip_boundaries/zipcodes_nt.zip; Boston boundaries revised by MassGIS
# against USPS address lookups, March 2024).
# ---------------------------------------------------------------------------
import geopandas as gpd

ZIP_FILE = "zip_boundaries/zipcodes_nt.zip"
NEAREST_MAX_M = 250  # points just outside every polygon (e.g. on a pier/shoreline)

zips = gpd.read_file(ZIP_FILE)[["POSTCODE", "geometry"]]  # CRS: EPSG:26986 (meters)

has_coords = df["Lat"].notna() & df["Long"].notna()
pts = gpd.GeoDataFrame(
    index=df.index[has_coords],
    geometry=gpd.points_from_xy(df.loc[has_coords, "Long"], df.loc[has_coords, "Lat"]),
    crs="EPSG:4326",
).to_crs(zips.crs)

# 1) Point-in-polygon match
inside = gpd.sjoin(pts, zips, how="left", predicate="within")
inside = inside[~inside.index.duplicated(keep="first")]  # points on a shared border
zip_series = inside["POSTCODE"]

# 2) Points that fell in no polygon: take the nearest ZIP within NEAREST_MAX_M meters
unmatched = zip_series[zip_series.isna()].index
if len(unmatched):
    near = gpd.sjoin_nearest(pts.loc[unmatched], zips, how="left", max_distance=NEAREST_MAX_M)
    near = near[~near.index.duplicated(keep="first")]
    zip_series.loc[unmatched] = near["POSTCODE"]

df["ZIPCODE"] = zip_series.reindex(df.index).astype("string")  # keeps leading 0, e.g. "02119"
df["ZIP_SOURCE"] = pd.Series(pd.NA, index=df.index, dtype="string")
df.loc[df["ZIPCODE"].notna(), "ZIP_SOURCE"] = "latlong"
df["ZIP_CONFIDENCE"] = df["ZIPCODE"].notna().astype(float).where(df["ZIPCODE"].notna())

# ---------------------------------------------------------------------------
# Fill remaining ZIPs from the STREET text (STREET column itself is unchanged).
#   0) street_text     : a ZIP written inside STREET, e.g. "... BOSTON MA 02114"
#   1) street_district : most common ZIP for that street within the same DISTRICT
#   2) street          : most common ZIP for that street anywhere (fallback)
# STREET has no house numbers, so 1) and 2) are best guesses learned from rows
# that already have a Lat/Long ZIP (~92% / ~81% correct when tested on them).
# Intersections ("A ST & B ST") are split so each street is learned/looked up.
# ZIP_SOURCE records which method produced each ZIP. ZIP_CONFIDENCE is 1.0 for
# latlong/street_text; for street guesses it is the share of known incidents on
# that street that had the guessed ZIP (e.g. 0.41 = weak guess, check it).
# ---------------------------------------------------------------------------
SUFFIXES = {
    "STREET": "ST", "AVENUE": "AVE", "AV": "AVE", "ROAD": "RD", "PLACE": "PL",
    "BOULEVARD": "BLVD", "SQUARE": "SQ", "TERRACE": "TER", "PARKWAY": "PKWY",
    "HIGHWAY": "HWY", "DRIVE": "DR", "COURT": "CT", "LANE": "LN", "CIRCLE": "CIR",
    "PLAZA": "PLZ", "WHARF": "WHF", "EXTENSION": "EXT",
}
SUFFIX_RE = r"\b(" + "|".join(SUFFIXES) + r")\b"


def normalize_street(s: pd.Series) -> pd.Series:
    """Uppercase, drop punctuation and trailing 'BOSTON MA 02xxx UNITED STATES'
    text, collapse spaces, and abbreviate street suffixes."""
    s = (s.astype("string").str.upper()
          .str.replace(r"[.,]", " ", regex=True)
          .str.replace(r"\s+", " ", regex=True)
          .str.replace(r"\s+BOSTON\s+(MA|MASSACH|UNITED)\b.*$", "", regex=True)
          .str.replace(r"\s+(MA|MASSACH\w*)(\s+\d{5})?(\s+UNITED.*)?$", "", regex=True)
          .str.strip())
    return s.str.replace(SUFFIX_RE, lambda m: SUFFIXES[m.group(1)], regex=True)


def street_parts(key: pd.Series) -> pd.DataFrame:
    """Long table: one row per (incident, street). Order 0 = full string,
    1.. = each street of an intersection."""
    parts = key.str.split(r"\s*&\s*", regex=True)
    long = parts.explode().rename("street").to_frame()
    long["order"] = long.groupby(level=0).cumcount() + 1
    full = key.rename("street").to_frame().assign(order=0)
    out = pd.concat([full, long]).dropna(subset=["street"])
    out = out[out["street"].str.len() > 0]
    # a plain (non-intersection) street keeps only its order-0 row
    out = out.reset_index(names="row").drop_duplicates(["row", "street"])
    return out.set_index("row").rename_axis(None)


# 0) ZIP written in the STREET text
todo = df["ZIPCODE"].isna()
text_zip = df.loc[todo, "STREET"].str.extract(r"\bMA\s*(0\d{4})\b", expand=False).dropna()
df.loc[text_zip.index, "ZIPCODE"] = text_zip.astype("string")
df.loc[text_zip.index, "ZIP_SOURCE"] = "street_text"
df.loc[text_zip.index, "ZIP_CONFIDENCE"] = 1.0

street_key = normalize_street(df["STREET"])
parts = street_parts(street_key)
parts["district"] = df["DISTRICT"].reindex(parts.index).to_numpy()

# Learn most common ZIP per street (and per street+district) from Lat/Long rows
learn = parts[df["ZIP_SOURCE"].reindex(parts.index).eq("latlong").fillna(False).to_numpy()].copy()
learn["zip"] = df["ZIPCODE"].reindex(learn.index).to_numpy()

for source, keys in [("street_district", ["street", "district"]), ("street", ["street"])]:
    table = (learn.groupby(keys)["zip"]
             .agg(zip_guess=lambda z: z.value_counts().index[0],
                  share=lambda z: z.value_counts(normalize=True).iloc[0])
             .reset_index())
    todo_idx = df.index[df["ZIPCODE"].isna()]
    cand = parts.loc[parts.index.isin(todo_idx)].reset_index(names="row")
    cand = cand.merge(table, on=keys, how="inner").sort_values(["row", "order"])
    best = cand.drop_duplicates("row").set_index("row")  # full street name first
    df.loc[best.index, "ZIP_CONFIDENCE"] = best["share"].round(2)
    best = best["zip_guess"]
    df.loc[best.index, "ZIPCODE"] = best.astype("string")
    df.loc[best.index, "ZIP_SOURCE"] = source

if __name__ == "__main__":
    print(df.shape)
    df.info()
    print(df.head())
    print("\nWhere each ZIP came from:")
    print(df["ZIP_SOURCE"].value_counts(dropna=False))
    print("\nStreet guesses with confidence < 0.5:")
    weak = df[df["ZIP_CONFIDENCE"] < 0.5]
    print(len(weak), "rows; top streets:")
    print(weak["STREET"].value_counts().head(5))
    print("\nIncidents per ZIP code:")
    print(df["ZIPCODE"].value_counts(dropna=False))
