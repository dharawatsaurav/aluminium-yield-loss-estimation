# Estimating Yield Loss % in Aluminium Foil Production

A regression project that estimates how much metal a coil of aluminium foil will lose as scrap, and shows which factors push the loss up the most.

> **Note on the data:** the data is **simulated** from domain knowledge for this project. It is not real company data. Supplier names are labels only (Supplier A and Supplier B), and no real company is described. The results show how the method works and are not real plant figures.

## Business problem
A foil plant rolls about 1,050 tonnes of aluminium coil a month and accepts around 5% scrap as the cost of rolling. Some coils lose far more through web breaks, pinholes and coil shifting, and the plant cannot tell in advance which ones. The goal is to **estimate the Yield Loss % of each coil** (a continuous number) and to find the factors behind high loss, so that roll selection, speed limits, maintenance and operating practice can be targeted.

`Yield Loss % = (Rewinder input weight - Finished output weight) / Rewinder input weight x 100`

## What I did
1. **Knowledge mining:** went through the plant stage by stage and listed 45 possible causes of scrap, then kept **30 variables** (incoming coil, mills, final pass, power and operations, plus events added in a second round of knowledge mining).
2. **Data cleaning:** raw log of 4,091 rows and 48 columns with blank rows, repeated headers, duplicates, mixed spellings and mistyped weights, cleaned to **3,920 coils**.
3. **Train/test split:** 80:20 with random state 42, done before filling blanks. Fill values were learned from the training coils only.
4. **Four models on the same split:** Multiple Linear Regression, Regression Tree, Random Forest and Gradient Boosting. Settings were chosen with cross-validation on the training data only.
5. **Feature engineering:** 13 new columns from plant logic (for example thin foil, tension off normal, long stop with no restart action), kept only where they lowered cross-validated error.
6. **Predictor importance:** standardised beta coefficients of the best model, turned into business strategies.

## Results (784 test coils)
| Model | MAE before | MAE after feature engineering |
|---|---|---|
| Guess the average (MAE base) | 1.644 | 1.644 |
| Linear Regression | 0.878 | **0.834** |
| Regression Tree | 1.286 | 1.295 |
| Random Forest | 1.040 | 1.027 |
| Gradient Boosting | 0.892 | 0.880 |

**Linear Regression with the 13 new columns is the best:** its average error is 0.83 percentage points, **49% lower than guessing the average** (R-squared 0.59). It also won in cross-validation on the training data. A straight line suits this data because each factor changes the loss in steady steps.

Why R-squared is not higher: about 1 coil in 15 has a sudden event (power trip, foil break, handling damage) that the plant does not record, so no variable can predict it.

## Main findings
Most important factors (standardised beta, bigger is stronger):

| Factor | Importance |
|---|---|
| Casting-defect break in pass 4 | 0.42 |
| Power trip in an earlier pass | 0.32 |
| Final foil thickness | 0.27 |
| Operator | 0.20 |
| FFM roll hours | 0.16 |
| Gauge deviation | 0.15 |

## Business strategies
- Teach the best operator's start-up routine to everyone.
- Run thin foil with fresh rolls and moderate speed.
- Report casting defects to the supplier with the coil number (in this data, coils from Supplier A have more of them).
- Take extra care after a pass-4 break or a power trip.
- Set a roll-hours limit and warm up the rolls after a long stop.
- Keep coils dry and ask for low gauge deviation.

## Repository structure
```
report/            Project report, step-by-step walkthrough, foil process overview (Word)
code_and_data/     Raw and cleaned Excel, master notebook, two short Python scripts
```

## How to run
1. Install: `pip install pandas numpy scikit-learn statsmodels openpyxl`
2. Open the `code_and_data` folder.
3. Run `1_Data_Cleaning.py` (raw Excel to cleaned data), then `2_Models.py` (split, four models, feature engineering, importance). Or open `Aluminium_Project_Notebook.ipynb` for the full version with extra checks.

## Tools
Python, pandas, NumPy, scikit-learn, statsmodels

## Limitations
- Simulated data; eight of the 30 variables are not recorded by a real plant today and their values are assumed.
- Sudden events that nothing records stay unexplained.
- Importance shows what goes with higher loss in this data and does not prove cause, so test any strategy on a few coils first.

## Author
Saurav Dharawat, Analytics (PGPM 2026-2027)
