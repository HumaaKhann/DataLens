# Phase 6, Batch 2 — Predictive Modeling, Evaluation, Uncertainty & Explanations (Tasks 6.4–6.7)

**Status:** Verified Complete (`backend/pipeline/modeling.py`, `tests/test_phase6_modeling_batch2.py`)
**Scope Covered:** Original Master Roadmap Tasks **6.4**, **6.5**, **6.6**, and **6.7**
**Upstream Foundation:** Strict read-only consumption of Phase 6 Batch 1 (`37` PIT features across chronological snapshots `T1..T4`, `target_inactive_90d`, last complete date `2011-12-08`)
**Application Isolation:** Model artifacts remain standalone under `data/processed/phase6/` (no React or FastAPI integration in this batch)

---

## 1. Executive Summary & Candid Deployment Assessment

Phase 6, Batch 2 trains, compares, evaluates, calibrates, and explains predictive baselines and machine-learning models for 90-day purchase inactivity (`target_inactive_90d`) strictly under chronological out-of-time validation (`T1 + T2` training -> `T3` selection/thresholding -> untouched `T4` final holdout):

- **Selected Champion Model:** Regularized L2 Logistic Regression (`logreg_l2`, `C = 0.01`, signed `log1p` + median imputation + explicit missingness indicators, threshold `0.70`), chosen over `HistGradientBoostingClassifier` (`hist_gbdt`) because `hist_gbdt` delivered `-0.0005` lower PR-AUC on `T3` validation (`0.8941` vs. `0.8945`) and showed no statistically significant gain on `T4` holdout (`ΔPR-AUC = +0.0077`, `95% CI [-0.0007, +0.0166]`; `ΔBrier = +0.0005`, `[-0.0014, +0.0024]`), whereas `logreg_l2` guarantees exact additive per-customer log-odds explanations.
- **Value Added vs. Baselines (`T4` Holdout):**
  - Over **Training Prevalence** (`0.6705`, `PR-AUC = 0.5649`, `Brier = 0.2569`), `logreg_l2` lifts `PR-AUC` to **`0.8103`** (`95% CI [0.7932, 0.8252]`), `ROC-AUC` from `0.5000` to **`0.7969`** (`[0.7851, 0.8087]`), and cuts `Brier` to **`0.1994`** (`[0.1928, 0.2068]`).
  - Over **Recency Baseline** (`cutoff >= 64.32` days from training `T1+T2`), `logreg_l2` delivers modest but statistically positive paired improvements on `T4` (`ΔPR-AUC = +0.0119` `[+0.0005, +0.0229]`, `ΔROC-AUC = +0.0346` `[+0.0252, +0.0434]`, `ΔBrier = -0.0346` `[-0.0388, -0.0306]`).
- **Honest Value Assessment (Conditional Utility, Not Ready for Autonomous Decisions):**
  1. **Among Repeat Customers (`>= 2` orders, `n = 3,681` in `T4`), the model adds clear multi-feature signal** over recency alone (`ROC-AUC 0.7724 vs. 0.7290`, `Brier 0.2150 vs. 0.2707`, `Lift@10% = 1.772x` = `82.66%` precision), making it suitable for **ranked CRM prioritization (top 10%–30% dormancy triage)**.
  2. **Among One-Prior-Order Customers (`= 1` order, `n = 1,575` in `T4`), multi-feature ML barely exceeds simple recency** (`PR-AUC 0.8878 vs. 0.8849`) and flags `99.49%` of one-time buyers at `threshold = 0.70` (`1.24%` specificity) because thin 1-order history gives limited behavioral differentiation beyond high structural non-repeat risk (`79.49%–88.17%`).
  3. **Severe Q4 Seasonal Calibration Drift:** Because Q4 (`T4` holdout) has an observed inactivity rate of **`56.49%`** vs. **`67.05%–67.97%`** in `T1–T3`, raw probabilities over-predict `T4` inactivity by **`+13.0` pp** (`mean_p = 0.6952`, `ECE = 0.1303` vs. `0.0229` on `T3`). Therefore, **probabilities should NOT trigger automated costly interventions or be interpreted as calibrated churn probabilities** without seasonal base-rate adjustment or rank-based (`top-K%`) targeting.

---

## 2. Task 6.4 — Baselines (Training-Only Estimation)

Two interpretable baselines were constructed strictly from training snapshots **`T1_2010-12-10` + `T2_2011-03-11`** (`8,868` rows, training prevalence **`0.670501`**), with zero access to validation (`T3`) or holdout (`T4`):

1. **`baseline_prevalence` (Constant Training Prevalence):**
   - **Rule:** Assigns every customer the constant probability $\hat{p} = 0.670501$; at standard threshold `0.50`, predicts class `1` (`inactive`) for all customers (`100%` recall, `0%` specificity, `Balanced Accuracy = 0.5000`).
   - **Behavior & Limitation:** Has zero discrimination (`ROC-AUC = 0.5000`, `PR-AUC = outcome prevalence`, `Lift@TopK ~ 1.0x`) and suffers substantial probability error (`Brier = 0.2569`, `ECE = 0.1056`) when tested during Q4 restocking (`T4` prevalence `56.49%`).
2. **`baseline_recency` (Training-Only Univariate `log1p(recency_days)` Logistic Risk):**
   - **Direction & Cutoff (Fit on `T1 + T2` Only):** Fitted univariate `LogisticRegression` yields coefficient **`+0.550008`** (`intercept = -1.498494`), empirically confirming monotonic positive risk (`higher recency_days => higher 90-day inactivity probability`). Maximizing Youden's J strictly on **`train` (`T1+T2`)** yields probability threshold **`0.69`** (`Youden J = 0.310805`), corresponding analytically to **`recency_days >= 64.32 days`** (`~65` days since last qualifying purchase).
   - **Behavior:** Just recency alone captures most of the gross dormancy ranking (`T3 PR-AUC = 0.8721`, `T4 PR-AUC = 0.7984`, `T4 Lift@20% = 1.530x`), proving why multi-feature ML must be benchmarked strictly against recency rather than dummy prevalence alone. Neither baseline distinguishes temporary `>90`-day restocking gaps from permanent churn.

---

## 3. Task 6.5 — Model Candidates, Missing Values & Temporal Anti-Leakage

### 3.1 Temporal Split & Two-Stage Leakage Controls

- **Splits (`max_adjacent_outcome_overlap_days = 0`, `cross_split_leakage_free = True`):**
  - `train`: `T1_2010-12-10` + `T2_2011-03-11` (`8,868` rows; outcomes through `2011-06-09`).
  - `validation`: `T3_2011-06-10` (`4,951` rows; outcome `2011-06-11`..`2011-09-08`) — used exclusively for hyperparameter tuning, calibration audit, model selection, and operating-threshold locking.
  - `holdout_test`: `T4_2011-09-09` (`5,256` rows; outcome `2011-09-10`..`2011-12-08`) — strictly isolated until final post-selection evaluation.
- **Two-Stage Execution Order (`run_phase6_batch2_modeling`):**
  1. **Stage 1 (Training & Validation Lock):** Fit baselines strictly on `train`, tune and evaluate all candidates strictly on `validation`, lock the champion model (`selected_name`), operating threshold (`0.70`), calibration decision (`calibration_reason` tailored to the selected model), and validation-fitted diagnostic Platt calibrator before `holdout_test` is sliced or scored.
  2. **Stage 2 (Post-Lock Holdout Evaluation):** Score `holdout_test` using the already-frozen estimators, compute holdout candidate comparisons, subgroup metrics, paired clustered bootstrap differences, and holdout calibration diagnostics strictly for reporting with zero backward influence on selection, hyperparameters, thresholds, or calibration.
- **Anti-Leakage Safeguards (`validate_temporal_panel`):** Fails closed if outcome windows overlap, if snapshot `as_of_date` ordering breaks, or if any identifier/label column (`customer_id`, `as_of_date`, `snapshot_id`, `split_role`, `target_inactive_90d`, `future_90d_qualifying_orders`, `outcome_*`) enters features. Only the `37` Batch 1 `as-of` features (`calendar_date <= as_of_date`) are exposed.

### 3.2 Explicit Missing-Value & Preprocessing Strategy

| Component | Strategy (`logreg_l2`) | Strategy (`hist_gbdt`) | Rationale |
| :--- | :--- | :--- | :--- |
| **32 Numeric + 4 Boolean Features** | Training-only `SimpleImputer(strategy="median", add_indicator=True)` -> `signed_log1p` -> `StandardScaler` | Native `passthrough` (`NaN` handled natively in splits) | Structural `None`s (`spend_trend_90d_ratio` `56.36%`, `gap_std_days` `49.18%`, `gap_*` `31.71%`) reflect low/absent prior orders; missingness indicators preserve that boundary without erasing signal or risking `NaN` failures. |
| **`prior_primary_country`** | `OneHotEncoder(handle_unknown="infrequent_if_exist", min_frequency=50)` | Same (fitted strictly on `T1 + T2`) | Prevents unseen-country errors in validation/holdout while bounding sparse international tail categories. |

### 3.3 Model Candidates & Parsimonious Selection

| Candidate | Hyperparameters Selected Strictly on `T3` | `T3` Val PR-AUC | `T3` Val ROC-AUC | `T3` Val Brier | `T3` Val ECE | Decision Rationale |
| :--- | :--- | ---: | ---: | ---: | ---: | :--- |
| `baseline_prevalence` | `train_prevalence = 0.670501` | `0.6797` | `0.5000` | `0.2178` | `0.0092` | Baseline benchmark (constant score) |
| `baseline_recency` | `log1p(recency)` (`>= 64.32d`, `p >= 0.69` on train) | `0.8721` | `0.7758` | `0.1817` | `0.0799` | Strong univariate benchmark |
| **`logreg_l2` (Selected)** | `C = 0.01`, `penalty = l2`, `thresh = 0.70` | **`0.8945`** | `0.8208` | `0.1524` | **`0.0229`** | **Highest `T3` PR-AUC + exact additive interpretability** |
| `hist_gbdt` | `leaves = 15, min_leaf = 40, l2 = 1.0, thresh = 0.74` | `0.8941` | **`0.8232`** | **`0.1503`** | `0.0207` | PR-AUC `-0.0005` (`< +0.0050` threshold); extra complexity unjustified |

---

## 4. Task 6.6 — Validation, Holdout, Subgroups, Calibration & Uncertainty

### 4.1 Why PR-AUC, Lift, Calibration & Brier Score Matter Here

With `target_inactive_90d = 1` representing **`67.97%`** (`T3`) and **`56.49%`** (`T4`) of eligible customers:
- **PR-AUC & Top-K Lift/Precision** directly measure ranking concentration above the changing seasonal baseline precision (how reliably top `10%–30%` risk queues identify genuinely dormant accounts rather than wasting outreach budget).
- **ROC-AUC** serves as a secondary threshold-free ordering measure across both dormant and active classes.
- **Brier Score, 10-Bin ECE, and Calibration Slope/Intercept** expose whether predicted probabilities match empirical frequencies — especially critical across a `~11.5 pp` seasonal base-rate regime shift between summer (`T3`) and Q4 holiday demand (`T4`).

### 4.2 Overall Validation (`T3`) and Holdout (`T4`) Metrics (`95%` Clustered Bootstrap CIs)

*(Uncertainties computed via customer-level clustered bootstrap, `B = 1,000`, `seed = 20261129`, resampling unique `customer_id` clusters with replacement and taking empirical `[2.5%, 97.5%]` percentiles.)*

| Split | Model (Threshold) | PR-AUC `[95% CI]` | ROC-AUC `[95% CI]` | Brier `[95% CI]` | LogLoss | 10-Bin ECE | Lift@10% / @20% / @30% (`Prec@20%`) | Confusion (`TP / FP / TN / FN`) | Prec / Rec / Spec / F1 / BalAcc |
| :--- | :--- | :--- | :--- | :--- | ---: | ---: | :--- | :--- | :--- |
| **`T3` Val** (`n=4,951`, `67.97%`) | `baseline_prevalence` (`0.50`) | `0.6797` `[0.6667, 0.6922]` | `0.5000` | `0.2178` `[0.2135, 0.2222]` | `0.6273` | `0.0092` | `0.979x` / `0.990x` / `0.986x` (`67.31%`) | `3,365 / 1,586 / 0 / 0` | `0.680 / 1.000 / 0.000 / 0.809 / 0.500` |
| **`T3` Val** | `baseline_recency` (`0.69`) | `0.8721` `[0.8603, 0.8833]` | `0.7758` `[0.7623, 0.7891]` | `0.1817` `[0.1763, 0.1876]` | `0.5407` | `0.0799` | `1.409x` / `1.345x` / `1.332x` (`91.42%`) | `2,690 / 614 / 972 / 675` | `0.814 / 0.799 / 0.613 / 0.807 / 0.706` |
| **`T3` Val** | **`logreg_l2` (`0.70`)** | **`0.8945`** `[0.8837, 0.9052]` | `0.8208` `[0.8079, 0.8329]` | `0.1524` `[0.1468, 0.1583]` | `0.4687` | `0.0229` | `1.400x` / `1.385x` / `1.358x` (`94.15%`) | `2,601 / 465 / 1,121 / 764` | `0.848 / 0.773 / 0.707 / 0.809 / 0.740` |
| **`T3` Val** | `hist_gbdt` (`0.74`) | `0.8941` `[0.8826, 0.9034]` | `0.8232` `[0.8100, 0.8353]` | `0.1503` `[0.1444, 0.1568]` | `0.4632` | `0.0207` | `1.400x` / `1.390x` / `1.360x` (`94.45%`) | `2,503 / 407 / 1,179 / 862` | `0.860 / 0.744 / 0.743 / 0.798 / 0.744` |
| **`T4` Hold** (`n=5,256`, `56.49%`) | `baseline_prevalence` (`0.50`) | `0.5649` `[0.5512, 0.5774]` | `0.5000` | `0.2569` `[0.2527, 0.2616]` | `0.7089` | `0.1056` | `0.949x` / `0.986x` / `0.998x` (`55.70%`) | `2,969 / 2,287 / 0 / 0` | `0.565 / 1.000 / 0.000 / 0.722 / 0.500` |
| **`T4` Hold** | `baseline_recency` (`0.69`) | `0.7984` `[0.7830, 0.8129]` | `0.7623` `[0.7493, 0.7748]` | `0.2340` `[0.2277, 0.2410]` | `0.6624` | `0.1632` | `1.602x` / `1.530x` / `1.459x` (`86.41%`) | `2,532 / 1,159 / 1,128 / 437` | `0.686 / 0.853 / 0.493 / 0.760 / 0.673` |
| **`T4` Hold** | **`logreg_l2` (`0.70`)** | `0.8103` `[0.7932, 0.8252]` | `0.7969` `[0.7851, 0.8087]` | **`0.1994`** `[0.1928, 0.2068]` | **`0.5876`** | **`0.1303`** | `1.592x` / **`1.558x`** / `1.494x` (`88.02%`) | `2,411 / 868 / 1,419 / 558` | `0.735 / 0.812 / 0.620 / 0.772 / 0.716` |
| **`T4` Hold** | `hist_gbdt` (`0.74`) | `0.8180` `[0.8013, 0.8336]` | `0.7998` `[0.7877, 0.8114]` | `0.1999` `[0.1929, 0.2075]` | `0.5886` | `0.1348` | **`1.632x`** / `1.553x` / `1.495x` (`87.74%`) | `2,332 / 782 / 1,505 / 637` | `0.749 / 0.785 / 0.658 / 0.767 / 0.722` |

**Paired Holdout Comparisons (`B = 1,000` customer-clustered differences):**
- `logreg_l2` vs. `baseline_recency`: `ΔPR-AUC = +0.0119` (`95% CI [+0.0005, +0.0229]`), `ΔROC-AUC = +0.0346` (`[+0.0252, +0.0434]`), `ΔBrier = -0.0346` (`[-0.0388, -0.0306]`).
- `hist_gbdt` vs. `logreg_l2`: `ΔPR-AUC = +0.0077` (`95% CI [-0.0007, +0.0166]`), `ΔROC-AUC = +0.0029` (`[-0.0019, +0.0081]`), `ΔBrier = +0.0005` (`[-0.0014, +0.0024]`). Every paired `95%` interval crosses zero, confirming no statistically significant advantage for `hist_gbdt`.

### 4.3 Subgroup Breakdown: One-Prior-Order vs. Repeat Customers (`T4` Holdout)

| `T4` Subgroup | Model (`thresh`) | PR-AUC `[95% CI]` | ROC-AUC `[95% CI]` | Brier `[95% CI]` | Lift@10% / @20% (`Prec@20%`) | Confusion (`TP / FP / TN / FN`) | BalAcc (`Spec`) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`=1` prior order** (`n=1,575`, `79.49%` prev) | `baseline_recency` (`0.69`) | `0.8849` `[0.8633, 0.9058]` | `0.6939` `[0.6615, 0.7265]` | `0.1483` `[0.1363, 0.1604]` | `1.178x` / `1.162x` (`92.38%`) | `1,174 / 230 / 93 / 78` | `0.6128` (`28.79%`) |
| **`=1` prior order** | **`logreg_l2` (`0.70`)** | `0.8878` `[0.8645, 0.9098]` | `0.7138` `[0.6821, 0.7448]` | `0.1628` `[0.1479, 0.1786]` | `1.154x` / `1.162x` (`92.38%`) | `1,248 / 319 / 4 / 4` | `0.5046` (`1.24%`) |
| **`>=2` prior orders** (`n=3,681`, `46.64%` prev) | `baseline_recency` (`0.69`) | `0.7012` `[0.6781, 0.7259]` | `0.7290` `[0.7116, 0.7458]` | `0.2707` `[0.2631, 0.2781]` | `1.801x` / `1.617x` (`75.44%`) | `1,358 / 929 / 1,035 / 359` | `0.6590` (`52.70%`) |
| **`>=2` prior orders** | **`logreg_l2` (`0.70`)** | **`0.7144`** `[0.6918, 0.7380]` | **`0.7724`** `[0.7566, 0.7862]` | **`0.2150`** `[0.2077, 0.2225]` | `1.772x` / **`1.649x`** (`76.93%`) | `1,163 / 549 / 1,415 / 554` | **`0.6989` (`72.05%`)** |

*Key Subgroup Finding:* For `=1`-prior-order customers, a fixed global `0.70` threshold predicts positive (`inactive`) for `99.49%` of buyers (`TN=4, FP=319`), yielding lower balanced accuracy (`0.5046`) and worse Brier (`0.1628 vs 0.1483`) than `baseline_recency`, whereas among repeat (`>=2`-order) customers `logreg_l2` strongly improves calibration (`Brier 0.2150 vs 0.2707`), specificity (`72.05% vs 52.70%`), and ranking (`ROC-AUC 0.7724 vs 0.7290`).

### 4.4 Calibration & Clustered Uncertainty Limitations

- **Calibration Decision (`identity_raw_probabilities`):** On `T3` validation, raw `logreg_l2` achieves **`ECE = 0.0229`**, `Brier = 0.1524`, `calibration_slope = 1.1197`, and `calibration_intercept = -0.1937` (mean predicted `0.6952` vs. observed `0.6797`). Fitting temporal `T1 -> T2` out-of-fold Platt scaling degraded `T3` calibration (`ECE` worsened to `0.0823`), while fitting Platt scaling on `T3` left `T4` Brier almost unchanged (`0.1950` vs. `0.1994`) because neither `T1–T2` nor `T3` can foresee Q4 peak buying (`56.49%` base rate -> `T4 calibration_intercept = -0.8028`, `slope = 1.0266`). Keeping identity raw probabilities preserves exact additive log-odds feature contributions for `logreg_l2` (while recording model-appropriate reasoning if `hist_gbdt` is ever selected) and transparently surfaces Q4 calibration drift. The Platt calibrator is fitted strictly on `T3` validation for diagnostic comparison without consulting `T4`.
- **Clustered Uncertainty Scope:** While `build_cluster_resamples()` groups strictly by `customer_id` (preserving correlated multi-snapshot records together when evaluating pooled panels), each individual evaluation snapshot (`T3`, `T4`) already has `1` row per customer (`n_clusters == n_rows`); bootstrap CIs capture finite-sample customer variability within a seasonal regime, **not** cross-season variance across non-Q4 vs. Q4 demand regimes.

---

## 5. Task 6.7 — Artifacts, Customer Predictions & Non-Causal Explanations

Running `.\.venv\Scripts\python.exe -m backend.pipeline.modeling --write-outputs` writes reproducible artifacts under gitignored `data/processed/phase6/`:

1. **`data/processed/phase6/model_metadata.json`:** Complete JSON registry storing `model_id` (`datalens_inactive90d_logreg_l2_phase6_batch2_v1`), `pipeline_version`, `created_at_utc`, `random_seed` (`20261129`), `target_definition`, exact ordered `37` `feature_names`, `training_snapshots`, `validation_snapshots`, `holdout_snapshots`, `missing_value_strategy`, `model_params`, `calibration_info`, `operating_threshold` (`0.70`), `library_versions` (`python 3.14.7`, `duckdb 2.0.1`, `numpy 2.5.5`, `pandas 3.1.1`, `scikit-learn 1.9.1`), all candidate validation/holdout metrics + clustered CIs + paired diffs, global standardized feature effects, and limitations.
2. **`data/processed/phase6/customer_predictions.csv` (`10,207` scored observations across `T3` `4,951` + `T4` `5,256`):** Includes `customer_id`, `as_of_date`, `snapshot_id`, `split_role`, `prior_qualifying_orders`, `is_repeat_customer_as_of`, `predicted_inactivity_prob`, `raw_inactivity_prob`, `predicted_inactive_class`, `operating_threshold`, `model_id`, `target_inactive_90d`, `top_risk_contributors`, `top_protective_contributors`, `explanation_summary`, `explanation_method` (`exact_additive_log_odds`), and `causal_disclaimer`.
3. **Top Global Model Associations (`mean_abs_log_odds_contrib` across `T3+T4` scored rows, strictly non-causal):**
   - Because `C = 0.01` applies strong L2 shrinkage across collinear velocity/order counts, mass spreads naturally across related features: `orders_last_365d` (`0.1847`, coef `-0.2034`), `prior_qualifying_orders` (`0.1801`, coef `-0.2096`), `gap_count` (`0.1793`, coef `-0.2027`), `orders_last_90d` (`0.1574`, coef `-0.1888`), `prior_qualifying_spend` (`0.1132`, coef `-0.1367`), `prior_merch_cancel_invoices` (`0.1074`, coef `-0.1226`), `spend_prev_90d` (`0.1008`, coef `-0.1027`), `active_span_days` (`0.0972`, coef `-0.0981`), `prior_order_frequency_per_30d` (`0.0958`, coef `-0.1395`), `recency_to_median_gap_ratio` (`0.0912`, coef `+0.1659`), and `gap_max_days` (`0.0904`, coef `+0.1312`).
   - **Non-Causal & Collinearity Caveat:** These log-odds contributions decompose the regularized linear predictor (`logit(p) = intercept + sum(contributions)`) for **model auditability only**. Collinear groups (`prior_qualifying_orders` vs. `gap_count`; `is_uk_primary_as_of` vs. `prior_primary_country`) share weights under L2 regularization, and none of these contributions indicate that mutating a historical count or cancellation invoice causes future inactivity.

---

## 6. Verification & Reproducibility

- **Targeted Phase 6 Batch 2 Tests (`tests/test_phase6_modeling_batch2.py`):** Verifies training-only baseline estimation & strict holdout isolation, chronological & leakage guards (`TemporalSplitLeakageError`), missing-value/unseen-country handling, parsimonious linear vs. tree selection and exact explanation paths, customer-cluster bootstrap integrity, identical repeatability, subgroup completeness, degenerate-input fail-closed behavior (`EmptySplitError`), and read-only DuckDB preservation (`BIT_XOR(HASH)`).
- **Reproducibility Command:** `.\.venv\Scripts\python.exe -m backend.pipeline.modeling --write-outputs` (or `--json`).
