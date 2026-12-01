# %% [markdown]
# # Aluminium Industries - Yield Loss % Estimation (split, four models, feature engineering, importance)
# Follows the college notebooks (Linear_Regression, Regression_Tree, Random_Forest_Estimation, Gradient_Boost_Estimation) on ONE split.
# Put `aluminium_clean_dataset.xlsx` (made by 1_Data_Cleaning.py) in the same folder and run the cells from top to bottom.
# Needs: pandas, numpy, scikit-learn, statsmodels, openpyxl.
# The settings of the four models were chosen on the TRAINING coils only (cross-validation / out-of-bag error) and are written in directly here.

# %% 0. Packages
import warnings; warnings.filterwarnings("ignore")
import numpy as np, pandas as pd
import sklearn.metrics as metrics
import statsmodels.api as sm
from statsmodels.stats.outliers_influence import variance_inflation_factor as vif
from sklearn.model_selection import train_test_split
from sklearn.linear_model import LinearRegression
from sklearn.tree import DecisionTreeRegressor
from sklearn.ensemble import RandomForestRegressor, GradientBoostingRegressor

# %% 1. Data and the 80:20 train / test split (done BEFORE anything that learns from the data)
# keep_default_na=False so that the restart action "None" is not read as a blank
clean = pd.read_excel("aluminium_clean_dataset.xlsx", sheet_name="Clean_Data", keep_default_na=False, na_values=[""])
keep = ['alloy', 'cast_break4', 'days_since_pm', 'downtime_hrs', 'edge_damage', 'ffm_roll_hrs', 'ffm_speed_mpm', 'fim_roll_hrs', 'fim_speed_mpm', 'flatness_i', 'gauge_dev_pct', 'gum_value',
        'humidity_pct', 'interleaf_lpm', 'micron', 'moisture_present', 'oil_hrs_since_filter', 'oil_temp_c', 'operator', 'packing_cond', 'restart_action', 'roll_ra_micron', 'stop_min',
        'storage_days', 'supplier', 'surface_marks', 'tension_kn', 'trip_early', 'voltage_dev_pct', 'width_mm']          # the 30 variables
train, test = train_test_split(clean, test_size=0.2, random_state=42)
print("coils:", len(clean), "| training:", len(train), "| test:", len(test))

# %% 2. Fill the remaining blanks with values worked out from the TRAINING coils only
cat_cols = ["supplier", "alloy", "operator", "moisture_present", "trip_early", "cast_break4", "restart_action"]      # most common value
fill = {k: train[k].median() for k in keep if k not in cat_cols}; fill.update({k: train[k].mode()[0] for k in cat_cols})
print("blanks filled: training", int(train[keep].isna().sum().sum()), "| test", int(test[keep].isna().sum().sum()))
train_f, test_f = train.copy(), test.copy()
for k in keep: train_f[k] = train_f[k].fillna(fill[k]); test_f[k] = test_f[k].fillna(fill[k])

# %% 3. Text columns into 0/1 columns, then x (variables) and y (yield loss %) - the same 80:20 split again, as in the class notebook
dm_full = pd.concat([train_f, test_f]).sort_index()[keep + ["yield_loss_pct"]].copy()
dm_full["alloy"] = dm_full["alloy"].astype(int).astype(str)          # alloy is a label (8011, 1235, 8079), not a quantity
dm = dm_full
dm_cat = dm.select_dtypes(object); dm_num = dm.select_dtypes(exclude=object)
dm1 = pd.concat([pd.get_dummies(dm_cat), dm_num], axis=1)
x = dm1.iloc[:, :-1]; y = dm1.iloc[:, -1:]
xtrain, xtest, ytrain, ytest = train_test_split(x, y, test_size=0.2, random_state=42)
print("variables:", dm.shape[1] - 1, "-> columns:", x.shape[1], "| same coils as step 1:", bool(xtrain.index.equals(train_f.index)))

# %% 4. MAE base and MSE base (the error if we just guess the average)
m = np.mean(ytest); d = ytest - m
mae_base = float(np.mean(abs(d))); mse_base = float(np.mean(d ** 2))
print(f"MAE base {mae_base:.4f} | MSE base {mse_base:.4f}")

def score(name, pred):
    return {"Model": name, "MAE": metrics.mean_absolute_error(ytest, pred), "MSE": metrics.mean_squared_error(ytest, pred), "R2": metrics.r2_score(ytest, pred)}
yt = ytrain.values.ravel()

# %% 5. Model 1 - Multiple Linear Regression
reg = LinearRegression().fit(xtrain, ytrain)
res = [score("Linear regression", reg.predict(xtest))]
print(pd.DataFrame({"coefficient": reg.coef_[0]}, index=x.columns).round(4).to_string())

# %% 5b. Do any variables overlap too much? (VIF: above 10 is a problem)
base_levels = ["alloy_1235", "supplier_Supplier A", "operator_A", "restart_action_New roll pair"]          # left out, as in the equation
Xv = xtrain.drop(columns=[c for c in base_levels if c in xtrain.columns]).astype(float); Xc = sm.add_constant(Xv)
vif_tab = pd.Series([vif(Xc.values, i) for i in range(1, Xc.shape[1])], index=Xv.columns).sort_values(ascending=False)
print("highest VIF:", vif_tab.index[0], round(vif_tab.iloc[0], 2), "| any above 10:", bool((vif_tab > 10).any()))

# %% 6. Model 2 - Regression Tree (depth 6, at least 20 coils in a box)
dt_params = dict(max_depth=6, min_samples_leaf=20, random_state=42)
dt = DecisionTreeRegressor(**dt_params).fit(xtrain, ytrain)
res.append(score("Regression tree", dt.predict(xtest)))

# %% 7. Model 3 - Random Forest (300 trees, 29 variables tried at each question, at least 3 coils in a box)
rf_params = dict(n_estimators=300, max_features=29, min_samples_leaf=3, random_state=42, n_jobs=-1)
rf = RandomForestRegressor(**rf_params).fit(xtrain, yt)
res.append(score("Random forest", rf.predict(xtest)))

# %% 8. Model 4 - Gradient Boosting (400 trees, learning rate 0.1, depth 2, at least 10 coils in a box)
gb_params = dict(n_estimators=400, learning_rate=0.1, max_depth=2, min_samples_leaf=10, random_state=42)
gb = GradientBoostingRegressor(**gb_params).fit(xtrain, yt)
res.append(score("Gradient boosting", gb.predict(xtest)))

before = pd.DataFrame([{"Model": "MAE base (average guess)", "MAE": mae_base, "MSE": mse_base, "R2": np.nan}] + res).set_index("Model")
print("\nModels before feature engineering, on the test coils:\n", before.round(4).to_string())

# %% 9. Feature engineering - 13 new columns made from the existing ones (typical values learned from the TRAINING coils only)
# thin_foil 1 if the foil is 8 micron or thinner | thin_x_ffm_speed, thin_x_ffm_roll_hrs | inv_micron 1/thickness
# tension_off, oil_temp_off  distance from the normal value | interleaf_low  how far the oil flow is below its usual range
# storage_x_packing | speed_above_normal  FFM speed minus the usual speed for that thickness | roughness_drift  roughness minus the roughness expected for those roll hours
# gum_over_9 | long_stop  stoppage over 40 minutes | cold_no_action  long stop and nothing done at restart
raw_tr = dm_full.loc[xtrain.index]; raw_te = dm_full.loc[xtest.index]
L = dict(tens=raw_tr.tension_kn.median(), oil=raw_tr.oil_temp_c.median(), inter=raw_tr.interleaf_lpm.quantile(.25),
         sp=LinearRegression().fit(raw_tr[["micron"]], raw_tr.ffm_speed_mpm), ra=LinearRegression().fit(raw_tr[["ffm_roll_hrs", "fim_roll_hrs"]], raw_tr.roll_ra_micron))
def make_cols(d):
    o = pd.DataFrame(index=d.index)
    o["thin_foil"] = (d.micron <= 8).astype(float); o["thin_x_ffm_speed"] = o.thin_foil * d.ffm_speed_mpm
    o["thin_x_ffm_roll_hrs"] = o.thin_foil * d.ffm_roll_hrs; o["inv_micron"] = 1 / d.micron
    o["tension_off"] = (d.tension_kn - L["tens"]).abs(); o["oil_temp_off"] = (d.oil_temp_c - L["oil"]).abs()
    o["interleaf_low"] = np.maximum(0, L["inter"] - d.interleaf_lpm); o["storage_x_packing"] = d.storage_days * d.packing_cond
    o["speed_above_normal"] = d.ffm_speed_mpm - L["sp"].predict(d[["micron"]]); o["roughness_drift"] = d.roll_ra_micron - L["ra"].predict(d[["ffm_roll_hrs", "fim_roll_hrs"]])
    o["gum_over_9"] = (d.gum_value > 9).astype(float); o["long_stop"] = (d.stop_min > 40).astype(float)
    o["cold_no_action"] = ((d.stop_min > 40) & (d.restart_action == "None")).astype(float)
    return o
Ftr, Fte = make_cols(raw_tr), make_cols(raw_te)
all13 = list(Ftr.columns); other3 = ["storage_x_packing", "speed_above_normal", "roughness_drift"]
# the columns each model uses = the set with the lowest 5-fold cross-validated MAE on the training coils (all 13 for linear regression and the forest, the "other three" for the tree and boosting)
models = {"Linear regression": (LinearRegression, {}, all13), "Regression tree": (DecisionTreeRegressor, dt_params, other3),
          "Random forest": (RandomForestRegressor, rf_params, all13), "Gradient boosting": (GradientBoostingRegressor, gb_params, other3)}

# %% 10. The four models again with the new columns - the test coils are opened once
fit = {}; after = []
for name, (cls, params, cols) in models.items():
    Xa, Xb = pd.concat([xtrain, Ftr[cols]], axis=1), pd.concat([xtest, Fte[cols]], axis=1)
    mod = cls(**params).fit(Xa, yt); fit[name] = (mod, Xa, cols); after.append(score(name, mod.predict(Xb)))
fe = pd.DataFrame(after).set_index("Model"); fe["MAE before"] = before.loc[fe.index, "MAE"]; fe["columns used"] = ["all 13", "other three", "all 13", "other three"]

# %% 11. Choosing the best model - all four on the same test coils
final = pd.concat([before.loc[["MAE base (average guess)"]], fe[["MAE", "MSE", "R2"]]])
print("\nModels after feature engineering, on the test coils:\n", final.round(4).to_string())
print("\nMAE before -> after, and the columns used:\n", fe[["MAE before", "MAE", "columns used"]].round(4).to_string())
best = fe["MAE"].idxmin()
print(f"\nBest model: {best} | MAE {fe.loc[best, 'MAE']:.3f} | error cut against MAE base: {(1 - fe.loc[best, 'MAE'] / mae_base) * 100:.0f}% | R2 {fe.loc[best, 'R2']:.3f}")

# %% 12. Predictor importance of the best model - standardised beta coefficient of each variable
# beta = standard deviation of the variable's total push on the estimate / standard deviation of yield loss (columns of one variable are combined)
bm, Xtr_b, cols_b = fit[best]; cf = pd.Series(bm.coef_.ravel(), index=Xtr_b.columns); cn = list(Xtr_b.columns)
grp = {"Casting-defect break in pass 4": ["cast_break4"], "Power trip in an earlier pass": ["trip_early"],
       "Final foil thickness": ["micron", "inv_micron", "thin_foil", "thin_x_ffm_speed", "thin_x_ffm_roll_hrs"], "Operator": [c for c in cn if c.startswith("operator_")],
       "FFM roll hours": ["ffm_roll_hrs"], "Gauge deviation": ["gauge_dev_pct"], "Roll roughness": ["roll_ra_micron", "roughness_drift"],
       "Packing and storage": ["packing_cond", "storage_days", "storage_x_packing"], "FIM roll hours": ["fim_roll_hrs"], "Surface marks": ["surface_marks"], "FIM speed": ["fim_speed_mpm"],
       "Edge damage": ["edge_damage"], "Final-pass stoppage and restart": ["stop_min", "long_stop", "cold_no_action"] + [c for c in cn if c.startswith("restart_action_")],
       "Moisture on coil": ["moisture_present"], "Coil width": ["width_mm"], "Hours since oil filter": ["oil_hrs_since_filter"], "Alloy": [c for c in cn if c.startswith("alloy_")],
       "Days since maintenance": ["days_since_pm"], "Humidity": ["humidity_pct"], "Flatness": ["flatness_i"], "FFM speed": ["ffm_speed_mpm", "speed_above_normal"],
       "Voltage deviation": ["voltage_dev_pct"], "Rewinder tension": ["tension_kn", "tension_off"], "Rolling oil temperature": ["oil_temp_c", "oil_temp_off"],
       "Interleaf oil flow": ["interleaf_lpm", "interleaf_low"], "Downtime": ["downtime_hrs"], "Oil gum value": ["gum_value", "gum_over_9"], "Supplier": [c for c in cn if c.startswith("supplier_")]}
grp = {k: [c for c in v if c in cn] for k, v in grp.items()}
print("columns not in any group:", [c for c in cn if c not in sum(grp.values(), [])])
sd_y = float(np.std(yt))
beta = pd.Series({k: np.std((Xtr_b[v] * cf[v]).sum(axis=1)) / sd_y for k, v in grp.items() if v}).sort_values(ascending=False)
print("\nPredictor importance (beta coefficient, best model):\n", beta.round(2).to_string())
