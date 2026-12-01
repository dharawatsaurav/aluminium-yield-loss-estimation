# %% [markdown]
# # Aluminium Industries - Data Cleaning (raw production log -> clean dataset)
# Put `aluminium_raw_production_log.xlsx` in the same folder and run the cells from top to bottom.
# Output: `aluminium_clean_dataset.xlsx` (sheet Clean_Data = 3,920 coils with the 30 chosen variables and yield loss %, sheet Cleaning_Log = what was found and done).
# Needs: pandas, numpy, openpyxl.

# %% 0. Setup
import re, numpy as np, pandas as pd
RAW = "aluminium_raw_production_log.xlsx"
log = []                                    # (step, what was found / done, count)
def note(step, what, n): log.append((step, what, int(n))); print(f"{step:<28}{what:<70}{int(n):>6}")

# %% 1. Load exactly as typed
raw = pd.read_excel(RAW, sheet_name="Production_Log", dtype=object)
note("1 Load", "rows x columns in the raw sheet", len(raw)); print(raw.shape)
audit = pd.DataFrame({"blank_%": raw.isna().mean().mul(100).round(1)}).sort_values("blank_%", ascending=False)
print(audit.head(15))

# %% 2. Blank rows, repeated header rows, duplicates
d = raw.copy()
n = d.isna().all(axis=1).sum(); d = d.dropna(how="all"); note("2 Structure", "completely blank rows removed", n)
hdr = d["Coil No"].astype(str).str.strip().eq("Coil No"); note("2 Structure", "header row repeated inside the data, removed", hdr.sum()); d = d[~hdr]
n = d.duplicated().sum(); d = d.drop_duplicates(); note("2 Structure", "exact duplicate rows removed", n)
n = d["Coil No"].duplicated().sum(); note("2 Structure", "coil numbers still repeated after that (should be 0)", n)
d = d.reset_index(drop=True)

# %% 3. Helper functions
TOKENS = {"na", "n/a", "-", "nil", "?", "", "nan", "none"}
def to_num(x):
    """number typed by a person -> float. Handles units, % signs, thousands commas, decimal commas, junk tokens."""
    if x is None or (isinstance(x, float) and np.isnan(x)): return np.nan
    if isinstance(x, (int, float, np.integer, np.floating)): return float(x)
    s = str(x).strip().lower()
    if s in TOKENS: return np.nan
    if re.fullmatch(r"\d{1,3}(,\d{3})+(\.\d+)?", s): s = s.replace(",", "")        # 11,230
    elif re.fullmatch(r"\d+,\d+", s): s = s.replace(",", ".")                        # 4,05
    m = re.search(r"-?\d+\.?\d*", s)
    return float(m.group()) if m else np.nan
def clean_num(col): return col.map(to_num)
def in_range(v, lo, hi): return (v >= lo) & (v <= hi)
def fix_slip(s, lo, hi, name):
    """value outside the allowed range: try /10 and x10 (decimal slip). Otherwise treat as sensor/entry error -> blank."""
    s = s.copy(); bad = s.notna() & ~in_range(s, lo, hi)
    down = bad & in_range(s / 10, lo, hi); s[down] = s[down] / 10
    bad2 = s.notna() & ~in_range(s, lo, hi); up = bad2 & in_range(s * 10, lo, hi); s[up] = s[up] * 10
    bad3 = s.notna() & ~in_range(s, lo, hi); s[bad3] = np.nan
    note("5 Range check", f"{name}: decimal slip corrected / impossible value blanked", down.sum() + up.sum());
    if bad3.sum(): note("5 Range check", f"{name}: impossible value blanked", bad3.sum())
    return s
def fix_set(s, allowed, name):
    s = s.copy(); out = []
    for v in s:
        if pd.isna(v) or v in allowed: out.append(v); continue
        fixed = [a for a in allowed if np.isclose(v / 10, a) or np.isclose(v * 10, a)]
        out.append(fixed[0] if fixed else np.nan)
    r = pd.Series(out, index=s.index); note("5 Range check", f"{name}: value not allowed, corrected or blanked", (r.fillna(-1) != s.fillna(-1)).sum()); return r

# %% 4. Labels and categories
c = pd.DataFrame(index=d.index); c["coil_no"] = d["Coil No"].astype(str).str.strip()
def sup(x):
    if pd.isna(x): return np.nan
    x = str(x).strip().lower().replace(".", ""); return "Supplier A" if x.endswith("a") else "Supplier B" if x.endswith("b") else np.nan
c["supplier"] = d["Supplier"].map(sup); note("4 Labels", "supplier spellings standardised (Supplier A / Supplier B)", (d["Supplier"].astype(str).str.strip() != c["supplier"].astype(str)).sum())
def alloy(x):
    m = re.search(r"(8011|1235|8079)", str(x)); return m.group(1) if m else np.nan
c["alloy"] = d["Alloy/Temper"].map(alloy)
def oper(x):
    if pd.isna(x): return np.nan
    m = re.fullmatch(r"\s*(?:op(?:erator)?[\s-]*)?([abcd])\s*", str(x), flags=re.I); return m.group(1).upper() if m else np.nan
c["operator"] = d["Operator"].map(oper); note("4 Labels", "operator written in 6 styles, standardised to A/B/C/D", (d["Operator"].astype(str).str.strip() != c["operator"].astype(str)).sum())
note("4 Labels", "operator entry not valid (e.g. 'Op E', '?') set to blank", (d["Operator"].notna() & c["operator"].isna()).sum())
SC = {"nil": 0, "minor": 1, "moderate": 2, "major": 3, "perfect": 0, "good": 1, "fair": 2, "poor": 3}
def score(x):
    if pd.isna(x): return np.nan
    s = str(x).strip().lower()
    return SC[s] if s in SC else (float(s) if re.fullmatch(r"[0-3]", s) else np.nan)
c["edge_damage"] = d["Edge Damage"].map(score); note("4 Labels", "edge damage typed as words converted to 0-3", d["Edge Damage"].astype(str).str.strip().str.lower().isin(SC).sum())
c["surface_marks"] = d["Surface Marks"].map(score)
c["packing_cond"] = d["Packing Cond"].map(score); note("4 Labels", "packing condition typed as words converted to 0-3", d["Packing Cond"].astype(str).str.strip().str.lower().isin(SC).sum())
YES = {"y", "yes", "wet", "present"}; NO = {"n", "no", "dry", "clean", "nil"}
def moist(x):
    if pd.isna(x): return np.nan
    s = str(x).strip().lower(); return 1.0 if s in YES else 0.0 if s in NO else np.nan
c["moisture_present"] = d["Surface Clean/Moisture"].map(moist)
shift = d["Shift"]; c["_shift"] = shift.astype(str).str.lower().str.extract(r"([ab12])")[0].map({"a": "A", "1": "A", "b": "B", "2": "B"})
# operators A,D run shift A; B,C run shift B – used only to spot wrong entries, not as a variable
mis = c["_shift"].notna() & c["operator"].notna() & (c["_shift"] != c["operator"].map({"A": "A", "D": "A", "B": "B", "C": "B"}))
note("4 Labels", "shift does not match the operator's shift (shift is not used later)", mis.sum())

# %% 5. Numbers, units and range checks
num_cols = {"Coil Width (mm)": "width_mm", "Incoming Gauge Dev (%)": "gauge_dev_pct", "Storage Days": "storage_days", "Flatness at FIM Entry (I)": "flatness_i",
 "Rewinder Tension (kN)": "tension_kn", "FIM Speed (mpm)": "fim_speed_mpm", "FIM Roll Hrs": "fim_roll_hrs", "Rolling Oil Temp (C)": "oil_temp_c", "Oil Hrs Since Filter": "oil_hrs_since_filter",
 "Final Micron": "micron", "FFM Speed (mpm)": "ffm_speed_mpm", "FFM Roll Hrs": "ffm_roll_hrs", "Roll Ra (micron)": "roll_ra_micron", "Interleaf Oil Flow (lpm)": "interleaf_lpm",
 "Supply Voltage Dev (%)": "voltage_dev_pct", "Humidity (%)": "humidity_pct", "Days Since PM": "days_since_pm", "FFM Oil Gum Value": "gum_value"}
txt = sum(d[k].map(lambda x: isinstance(x, str) and x.strip().lower() not in TOKENS and not re.fullmatch(r"-?\d+\.?\d*", x.strip())).sum() for k in num_cols)
tok = sum(d[k].map(lambda x: isinstance(x, str) and x.strip().lower() in {"na", "n/a", "-", "?", "nil"}).sum() for k in num_cols)
note("5 Numbers", "cells holding text such as '7.5 %', '4,05', '1,450' converted to numbers", txt)
note("5 Numbers", "'NA', 'n/a', '-', '?' entries turned into proper blanks", tok)
for k, v in num_cols.items(): c[v] = clean_num(d[k])
lim = {"width_mm": None, "gauge_dev_pct": (0.1, 8), "storage_days": (0, 120), "flatness_i": (0.3, 50), "tension_kn": (2.5, 5.5), "fim_speed_mpm": (700, 1200), "fim_roll_hrs": (0, 150),
       "oil_temp_c": (30, 50), "oil_hrs_since_filter": (0, 500), "micron": None, "ffm_speed_mpm": (400, 750), "ffm_roll_hrs": (0, 200), "roll_ra_micron": (0.05, 0.6),
       "interleaf_lpm": (6, 18), "voltage_dev_pct": (0.1, 20), "humidity_pct": (20, 100), "days_since_pm": (0, 60), "gum_value": (0.3, 16)}
for k, v in lim.items():
    if v: c[k] = fix_slip(c[k], v[0], v[1], k)
c["width_mm"] = fix_set(c["width_mm"], [1230, 1300, 1450, 1600, 1750, 1950, 2100], "width_mm")
c["micron"] = fix_set(c["micron"], [6, 6.3, 7, 8, 9, 12, 20, 24], "micron")
# downtime: some typed in minutes
dt = d["Downtime (hrs)"].astype(str).str.lower(); mins = dt.str.contains("min")
c["downtime_hrs"] = clean_num(d["Downtime (hrs)"]); c.loc[mins, "downtime_hrs"] = c.loc[mins, "downtime_hrs"] / 60
note("5 Numbers", "downtime typed in minutes converted to hours", mins.sum())
# power trip in an earlier pass (Y/N), final-pass stoppage in minutes, and the restart action
c["trip_early"] = d["Power Trip in Earlier Pass"].map(lambda x: np.nan if pd.isna(x) else 1.0 if str(x).strip().lower() in YES else 0.0 if str(x).strip().lower() in NO else np.nan)
c["cast_break4"] = d["Pass 4 Break - Casting Defect"].map(lambda x: np.nan if pd.isna(x) else 1.0 if str(x).strip().lower() in YES else 0.0 if str(x).strip().lower() in NO else np.nan)
sm_ = d["Final Pass Stoppage (min)"].astype(str).str.lower(); hrs_ = sm_.str.contains("hrs"); c["stop_min"] = clean_num(d["Final Pass Stoppage (min)"]); c.loc[hrs_, "stop_min"] = c.loc[hrs_, "stop_min"] * 60
note("5 Numbers", "final-pass stoppage typed in hours converted to minutes", hrs_.sum())
n = ((c["stop_min"] < 0) | (c["stop_min"] > 600)).sum(); c.loc[(c["stop_min"] < 0) | (c["stop_min"] > 600), "stop_min"] = np.nan; note("5 Range check", "stoppage minutes outside 0-600 (typing error) set to blank", n)
def rst(x):
    if pd.isna(x): return np.nan
    s_ = str(x).strip().lower()
    if "warm" in s_: return "Warm-up"
    if "roll" in s_: return "New roll pair"
    if s_ in {"none", "no action", "nothing done"}: return "None"
    if s_ in {"not needed", "na", "-", "nil"}: return "Not needed"
    return np.nan
c["restart_action"] = d["Restart Action"].map(rst); note("4 Labels", "restart action written in many styles, standardised to 4 values", d["Restart Action"].notna().sum())
n = (c["restart_action"].isna() & (c["stop_min"] > 40)).sum(); c.loc[c["restart_action"].isna() & (c["stop_min"] > 40), "restart_action"] = "None"
note("5 Rules", "restart action blank after a stop of more than 40 minutes, taken as no action", n)
n = (c["restart_action"].isna() & (c["stop_min"] <= 40)).sum(); c.loc[c["restart_action"].isna() & (c["stop_min"] <= 40), "restart_action"] = "Not needed"
note("5 Rules", "restart action blank after a stop of 40 minutes or less, taken as not needed", n)
n = (c["downtime_hrs"] > 24).sum(); c.loc[c["downtime_hrs"] > 24, "downtime_hrs"] = 24; note("5 Range check", "downtime above 24 h per coil capped at 24 (a real long breakdown, kept)", n)

# %% 6. Dates
def pdate(x):
    if pd.isna(x): return pd.NaT
    if isinstance(x, (pd.Timestamp, __import__("datetime").datetime)): return pd.Timestamp(x)
    x = str(x).strip()
    for pat, f in [(r"^\d{2}-\d{2}-\d{4}$", "%d-%m-%Y"), (r"^\d{2}/\d{2}/\d{4}$", "%d/%m/%Y"), (r"^\d{4}-\d{2}-\d{2}$", "%Y-%m-%d"),
                   (r"^\d{2}-[A-Za-z]{3}-\d{2}$", "%d-%b-%y"), (r"^\d{2}\.\d{2}\.\d{2}$", "%d.%m.%y")]:
        if re.match(pat, x): return pd.to_datetime(x, format=f, errors="coerce")
    return pd.NaT
c["date"] = d["Date"].map(pdate).dt.normalize()
note("6 Dates", "dates typed in 5 different styles, all converted", d["Date"].notna().sum()); note("6 Dates", "dates missing or unreadable", c["date"].isna().sum())

# %% 7. Weights and the target (Yield loss %)
inv = clean_num(d["Invoice Wt (kg)"]); rin = clean_num(d["Rewinder Input Wt (kg)"]); out = clean_num(d["Finished Output (kg)"])
n = ((inv < 100) | (out < 100)).sum(); note("7 Weights", "weights typed in tonnes instead of kg, converted", n)
inv = inv.where(inv >= 100, inv * 1000); out = out.where(out >= 100, out * 1000)
inv = fix_slip(inv, 7000, 15000, "invoice_kg"); rin = fix_slip(rin, 7000, 15000, "rewinder_in_kg"); out = fix_slip(out, 5000, 14000, "finished_kg")
typ = (inv - rin).median(); note("7 Weights", "typical invoice-minus-input trim weight used to fill blank input weights (kg)", typ)
use_inv = rin.isna() & inv.notna(); rin = rin.fillna(inv - typ); note("7 Weights", "rewinder input weight blank, filled from invoice weight", use_inv.sum())
c["yield_loss_pct"] = (rin - out) / rin * 100
n = c["yield_loss_pct"].isna().sum(); note("7 Target", "rows with no usable weights, cannot compute yield loss, removed", n)
bad = c["yield_loss_pct"].isna() | (c["yield_loss_pct"] <= 0.5) | (c["yield_loss_pct"] > 25)
note("7 Target", "yield loss below 0.5% or above 25% (typing error in a weight), removed", (bad & c["yield_loss_pct"].notna()).sum())
c = c[~bad].reset_index(drop=True); d = d[~bad.values].reset_index(drop=True)

# %% 8. Keep the 30 chosen variables
note("8 Columns", "Remarks column: written after the event, not usable as a predictor (dropped)", d["Remarks"].notna().sum())
note("8 Columns", "other raw columns not kept (roll forces, camber, grit, furnace load and number, anneal temp and cycle, separator, slit, product, shift)", 12)
keep = ["supplier", "alloy", "width_mm", "gauge_dev_pct", "edge_damage", "surface_marks", "moisture_present", "packing_cond", "storage_days",
        "flatness_i", "tension_kn", "fim_speed_mpm", "fim_roll_hrs", "oil_temp_c", "oil_hrs_since_filter",
        "micron", "ffm_speed_mpm", "ffm_roll_hrs", "roll_ra_micron", "interleaf_lpm", "voltage_dev_pct", "humidity_pct",
        "operator", "downtime_hrs", "days_since_pm", "trip_early", "cast_break4", "gum_value", "stop_min", "restart_action"]
clean = c[["coil_no", "date"] + keep + ["yield_loss_pct"]].copy(); clean["yield_loss_pct"] = clean["yield_loss_pct"].round(3)
note("8 Result", "coils in the clean dataset", len(clean)); note("8 Result", "predictor variables kept", len(keep))
print(clean["yield_loss_pct"].describe().round(3)); print((clean.isna().mean() * 100).round(1).sort_values(ascending=False).head(12))

# %% 9. Save
clean.to_csv("aluminium_clean_dataset.csv", index=False)
with pd.ExcelWriter("aluminium_clean_dataset.xlsx") as xw:
    clean.to_excel(xw, sheet_name="Clean_Data", index=False); pd.DataFrame(log, columns=["Step", "What was found / done", "Count"]).to_excel(xw, sheet_name="Cleaning_Log", index=False)
print("saved")
