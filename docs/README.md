# WashWise - Daily Sales and Order Volume Forecasting Model

> **Dual-Target Machine Learning Forecasting Pipeline & Flask REST API Integration**

| Project Information | Details |
| :--- | :--- |
| **Client** | BM's Laundry Shop (Brgy. Banaybanay II, San Jose, Batangas) |
| **Course** | BAT 402 - Fundamentals of Analytics Modeling |
| **Instructor** | Prof. Dioneces Alimoren |
| **Program & Section** | Bachelor of Science in Information Technology - Business Analytics (`BSIT-BA-3101`) |
| **Institution** | Batangas State University - The National Engineering University (Lipa Campus) |
| **Group Members** | John Clarence M. Oli, Angle Mia L. Vargas, Ronalyn M. Silva |

## Quick Links

- **Live Web Application (Render):** [WashWise Live App](https://washwise-system.onrender.com/) *(Free-tier hosting may take 30-50 seconds to wake up on first visit)*
- **Source Code Repository:** [WashWise GitHub Repository](https://github.com/Jeysi-Oli/WashWise-System)
- **Google Colab Notebook (View Only):** [WashWise Sales Forecasting Notebook](https://colab.research.google.com/drive/1Pgu-Hv3-zrrgRmvcf6e6L6R72fRJXtYu?usp=sharing)
- **Live Weather Data Source:** [Open-Meteo Weather Forecast API Docs](https://open-meteo.com/en/docs)

---

## 1. Project Overview

Daily laundry demand at BM's Laundry Shop fluctuates depending on weekends, Philippine payday dates (15th and 30th), and rainy weather (since customers have a harder time air-drying clothes at home). Without a way to estimate upcoming demand, the shop can run low on detergent and fabric conditioner on busy days or schedule more staff than needed on slow weekdays.

To solve this, we built a **Dual-Target Machine Learning Forecasting Model** and integrated it into our **WashWise** web application (Python Flask + MySQL/TiDB Cloud, hosted on Render). The system generates 7-day (up to 14-day) daily forecasts for:

1. **Daily Revenue (PHP)** with `± PHP 506.48` MAE range
2. **Daily Order Volume** with `± 1.20` orders MAE range

Each predicted day combines live rain probability from Open-Meteo with recent shop history and outputs a **`HIGH`**, **`NORMAL`**, or **`LOW`** demand advisory for staffing and inventory planning.

---

## 2. Project Structure & System Integration Flow

### End-to-End Integration Architecture
```text
[Browser: analytics.html + Chart.js (analytics.js)]
        |
        |  GET /api/analytics/forecast?days=7   (or POST JSON)
        v
[Flask Route: app/routes/analytics.py]
   - @login_required & @role_required("Owner")
   - Validates input via ForecastRequestSchema (Pydantic v2)
        |
        v
[ML Service: app/services/ml_forecast.py]
   - Loads app/models/washwise_sales_model.pkl (cached in RAM, ~48.1 ms once)
   - Fetches 14-day rain forecast via Open-Meteo (15-min cache + DB fallback)
   - Reads trailing 7-day sales/orders from MySQL/TiDB (baseline fallback if < 3 days)
   - Runs recursive 7-day pure-NumPy inference (~129.6 ms warm, no pandas)
        |
        v
[JSON Response -> Chart.js Forecast Bands (+-MAE) & Demand Advisories]
```

### Analytics Modeling Submission Files
```text
WashWise_Analytics_Modeling_Submission/
├── WashWise_Sales_Forecasting_Notebook.ipynb   # Google Colab notebook (Steps 1 to 10)
├── bm_laundry_orders_raw.csv                   # Raw 2-year order transactions (12,176 rows x 20 cols)
├── bm_laundry_daily_clean.csv                  # Cleaned daily PHT dataset (730 days)
├── washwise_sales_model.pkl                    # Exported v2.0.0 Random Forest bundle (328.7 KB)
└── README.md                                   # Model summary, setup guide, and API contract
```

### Integrated Files Inside the WashWise Web App
```text
WashWise-System/
├── app/
│   ├── models/
│   │   └── washwise_sales_model.pkl            # Trained dual-target model loaded by Flask
│   ├── services/
│   │   └── ml_forecast.py                      # NumPy inference, Pydantic schema, weather & DB fallbacks
│   ├── routes/
│   │   └── analytics.py                        # Owner-only API route (/api/analytics/forecast)
│   ├── static/js/
│   │   └── analytics.js                        # Chart.js forecast dashboard (Revenue/Orders toggle)
│   └── templates/dashboard/
│       └── analytics.html                      # Analytics & AI Forecast dashboard page
├── docs/
│   └── README.md                               # Project documentation
├── .env.example                                # Sample environment variables template
├── requirements.txt                            # Pinned library versions (UTF-8, no pandas on Render)
└── run.py                                      # Flask entry point
```

---

## 3. Dataset & Data Cleaning Steps

* **Dataset Source & Scope (`bm_laundry_orders_raw.csv`):** A 2-year domain-calibrated transaction dataset (`12,176` rows x `20` columns, `2024-11-30 23:04:43` to `2026-11-30 10:32:57` UTC) modeled on BM's Laundry Shop's actual pricing (`Wash, Dry, & Fold (kg)` and `(piece)` at PHP 30 per unit, PHP 180 minimum charge per item) and the WashWise MySQL order schema, with 0 missing values and 0 duplicate rows or order IDs. Because it matches the live schema, the same pipeline can be retrained directly as live TiDB Cloud transaction history grows.
* **Cleaning Pipeline (`bm_laundry_daily_clean.csv`):**
  1. **Timezone Conversion:** Converted `created_at_utc` to Philippine Time (`Asia/Manila`, UTC+8) so early-morning orders fall on the correct shop day.
  2. **Status Filtering:** Removed 575 `cancelled` (452) and `voided` (123) orders totaling PHP 219,732.00, keeping 11,601 valid orders (PHP 3,216,318.00 net revenue).
  3. **Complete Daily Calendar:** Reindexed across all 730 calendar days (`2024-12-01` to `2026-11-30`). Filled 11 closed holiday dates with `0` revenue/orders and linearly interpolated closed-day weather so `lag_1` and `lag_7` stay chronologically aligned.
* **Main EDA Findings (719 Open Days):**
  * **Weekends:** Saturday (PHP 6,503.62 / 22.12 orders) and Sunday (PHP 6,650.22 / 22.85 orders) average more than double Wednesday (PHP 3,090.30 / 11.54 orders).
  * **Paydays (15th/30th window):** PHP 5,590.52 vs. PHP 4,235.94 on regular days (**+32.0%**).
  * **Rainy Days (`rain_prob >= 55%`):** PHP 5,537.73 vs. PHP 3,757.94 on drier days (**+47.4%**, correlation `r = 0.4413`).

### Features Used (10 Leak-Free Predictors per Target)

| # | Feature | Type | Description | Notes / VIF |
| :-: | :--- | :--- | :--- | :--- |
| 1 | `day_of_week` | Calendar | `0` (Mon) to `6` (Sun) | Known ahead (`VIF = 3.45` Rev / `3.67` Ord) |
| 2 | `month` | Calendar | Month (`1` to `12`) | Known ahead (`VIF = 1.52`) |
| 3 | `is_weekend` | Binary | `1` if Saturday/Sunday, else `0` | Known ahead (`VIF = 5.01` Rev / `5.12` Ord) |
| 4 | `is_payday` | Binary | `1` if date is in `[1, 15, 16, 29, 30, 31]` | Known ahead (`VIF = 1.08`) |
| 5 | `rain_prob` | Weather | Daily rain probability (`0` to `100%`) | From Open-Meteo (`VIF = 5.26` Rev / `5.23` Ord) |
| 6 | `is_rainy_day` | Binary | `1` if `rain_prob >= 55.0`, else `0` | Rain flag (`VIF = 3.85` Rev / `3.83` Ord) |
| 7 | `day_index` | Trend | Days elapsed since `2024-12-01` | Tracks shop growth (`VIF = 1.16` to `1.17`) |
| 8 | `lag_1_*` | Lag | Yesterday's revenue / orders | Uses `shift(1)` on full calendar |
| 9 | `lag_7_*` | Lag | Same weekday last week | Uses `shift(7)` on full calendar |
| 10 | `rolling_7d_*` | Rolling | Past 7-day moving average | Uses `shift(1).rolling(7).mean()` (no leakage) |

All 10 features passed the multicollinearity check (`max VIF = 5.26`, below the threshold of 10). After dropping the first 7 warm-up rows and 11 closed holidays, 712 open days (`2024-12-08` to `2026-11-30`) were used for training and testing.

---

## 4. Validation Setup & Model Results

* **Chronological 80/20 Split (No Random Shuffling):**
  * **Training Set (80%):** 569 open days (`2024-12-08` to `2026-07-08`)
  * **Test Set (20%):** 143 open days (`2026-07-09` to `2026-11-30`)
* **Cross-Validation & Tuning:** Used 5-fold `TimeSeriesSplit` with `GridSearchCV` (`RANDOM_STATE = 42`), keeping `max_depth <= 8` and `min_samples_leaf >= 3` to prevent overfitting.

### Hold-Out Test Set Comparison (143 Open Days)

| Target | Model | MAE | RMSE | MAPE (%) | R² | 5-Fold CV MAE |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **Daily Revenue (PHP)** | Seasonal Naive (`lag_7`) | 1,173.63 | 1,602.57 | 22.87% | 0.4147 | - |
| **Daily Revenue (PHP)** | Multiple Linear Regression | 625.79 | 821.19 | 12.43% | 0.8463 | 583.97 |
| **Daily Revenue (PHP)** | **Tuned Random Forest (Selected)** | **506.48** | **709.16** | **9.39%** | **0.8854** | **537.14** |
| **Daily Order Volume** | Seasonal Naive (`lag_7`) | 3.41 | 4.65 | 18.54% | 0.3561 | - |
| **Daily Order Volume** | Multiple Linear Regression | 1.64 | 2.08 | 9.33% | 0.8711 | 1.58 |
| **Daily Order Volume** | **Tuned Random Forest (Selected)** | **1.20** | **1.50** | **6.76%** | **0.9328** | **1.43** |

* **Selected Settings:**
  * Revenue: `RandomForestRegressor(n_estimators=100, max_depth=6, min_samples_leaf=5, max_features=1.0, random_state=42, n_jobs=1)`
  * Orders: `RandomForestRegressor(n_estimators=100, max_depth=6, min_samples_leaf=3, max_features=1.0, random_state=42, n_jobs=1)`
* **Why Random Forest Won:** Compared to Seasonal Naive, it lowered Revenue MAE by **56.8%** and Orders MAE by **64.8%**. Compared to Multiple Linear Regression, it lowered Revenue MAE by **19.1%** and Orders MAE by **26.8%**, while keeping the Train-Test `R²` gap small (`0.0534` for Revenue, `0.0268` for Orders).
* **Known Limitation:** Residual checks showed that the model slightly under-predicts rare PHP 10,000+ peak days (when Weekend, Payday, and heavy rain overlap) because Random Forests average leaf values. In WashWise, we address this by displaying **`± MAE` ranges** and flagging **`HIGH`** demand days once predicted orders reach `19.0` or higher.

---

## 5. How to Reproduce the Model & Run Locally

### A. Reproducing Training in Google Colab
1. Open `WashWise_Sales_Forecasting_Notebook.ipynb` in Google Colab (or use the Colab Quick Link above).
2. Upload `bm_laundry_orders_raw.csv` to the Colab Files panel (`/content/`).
3. Run **Cell 1** to install the exact library versions pinned in Render:
   ```python
   %pip install -q --upgrade scikit-learn==1.9.1 joblib==1.6.0 numpy==2.5.4 scipy==1.18.1
   ```
4. If Cell 1 upgrades `numpy` on a fresh runtime, click **Runtime -> Restart session** once so Colab loads `numpy 2.5.4`.
5. Run **Cells 2 to 13** in order. With `RANDOM_STATE = 42`, this reproduces the same metrics, charts, `bm_laundry_daily_clean.csv`, and `washwise_sales_model.pkl`.

### B. Matched Production Library Versions (`requirements.txt`)
| Package | Version | Purpose |
| :--- | :---: | :--- |
| `scikit-learn` | `1.9.1` | Random Forest inference |
| `joblib` | `1.6.0` | Loading the compressed `.pkl` bundle |
| `numpy` | `2.5.4` | Fast inference arrays without installing `pandas` on Render |
| `scipy` | `1.18.1` | Required dependency for `scikit-learn` |
| `pydantic` | `2.14.3` | Request validation for the Flask API |

### C. Running the Integrated Flask App Locally (Windows 11 PowerShell)
```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
copy .env.example .env
pip install -r requirements.txt
python run.py
```
Fill in your local MySQL/TiDB credentials inside `.env` (using `.env.example` as reference), start the server, sign in with an **Owner** account, and open `/analytics` to view the live forecast chart and advisories.

---

## 6. Flask API Contract (`/api/analytics/forecast`)

* **URL:** `GET` or `POST /api/analytics/forecast`
* **Access Control:** Authenticated Owner session (`@login_required`, `@role_required("Owner")`). Unauthenticated or non-Owner requests are blocked/redirected before reaching the ML service.
* **Backend Service:** `app/services/ml_forecast.py`
  * Loads `washwise_sales_model.pkl` once into RAM (~48.1 ms) and runs 7-day pure-NumPy inference (~129.6 ms warm).
  * `weather_source` values: `"open-meteo-live"` (default live API, cached for 15 minutes per shop location), `"db-cache-fallback"` (if Open-Meteo is offline), or `"custom-request-payload"` (when `rain_probs` is sent via `POST`).
  * `history_source` values: `"live_db_history"` (trailing 7-day SQL history) or `"calibrated_baseline_fallback"` (cold-start guardrail when fewer than 3 active order days exist in the database).

### Input Parameters (`ForecastRequestSchema` via Pydantic v2)

| Field | Type | Default | Rules |
| :--- | :--- | :---: | :--- |
| `horizon_days` (or GET `?days=`) | `int` | `7` | Must be between `1` and `14` |
| `rain_probs` (POST optional) | `List[float]` | `null` | Each value must be between `0.0` and `100.0` (overrides Open-Meteo) |

**1. Standard Live Dashboard Request (`GET`):**
```http
GET /api/analytics/forecast?days=7
```

**2. Optional Custom Weather Simulation (`POST`):**
```json
{
  "horizon_days": 7,
  "rain_probs": [35.0, 28.0, 62.0, 40.0, 58.0, 72.0, 45.0]
}
```
*Note: Sending `rain_probs` in a `POST` body skips Open-Meteo and returns `"weather_source": "custom-request-payload"` in `model_info`.*

### Sample `200 OK` Response (`GET /api/analytics/forecast?days=7`, shortened)
```json
{
  "has_data": true,
  "location": "San Jose, Batangas",
  "horizon_days": 7,
  "revenue_mae": 506.48,
  "orders_mae": 1.2,
  "forecasts": [
    {
      "date": "2026-12-05",
      "day_name": "Sat",
      "rain_prob": 58.0,
      "weather_code": 1,
      "is_weekend": true,
      "is_payday": false,
      "drivers": ["Weekend", "Rainy Weather"],
      "predicted_revenue": 7801.22,
      "revenue_lower": 7294.74,
      "revenue_upper": 8307.7,
      "predicted_orders": 24.6,
      "orders_lower": 23,
      "orders_upper": 26,
      "demand_level": "HIGH",
      "advisory": "High demand expected (Weekend + Rainy Weather) - pre-stock detergent/fabcon and assign full staff."
    }
  ],
  "summary": {
    "total_projected_revenue": 34316.91,
    "total_projected_orders": 116,
    "peak_day": "2026-12-06",
    "peak_day_name": "Sun",
    "peak_revenue": 8555.75,
    "peak_orders": 27.2,
    "high_demand_days": 2,
    "advisory_tone": "high",
    "primary_advisory": "Peak demand alert on Sat (12-05), Sun (12-06) - pre-stock detergent/fabcon and schedule full staff for heavier drop-off volume."
  },
  "model_info": {
    "algorithm": "Tuned Random Forest (Dual-Target)",
    "bundle_version": "2.0.0",
    "weather_source": "open-meteo-live",
    "history_source": "live_db_history",
    "inference_ms": 129.6
  }
}
```

### Error Responses

**`400 Bad Request` (Pydantic Validation Error, e.g., `horizon_days: 99` or `rain_probs: [150]`):**
```json
{
  "has_data": false,
  "error": "Invalid forecast parameters.",
  "details": [
    {
      "loc": ["horizon_days"],
      "msg": "Input should be less than or equal to 14",
      "type": "less_than_equal"
    }
  ]
}
```

**`400 Bad Request` (Non-object JSON payload):**
```json
{
  "has_data": false,
  "error": "Request body must be a valid JSON object."
}
```

**`500 Internal Server Error` (Runtime error without exposing stack traces):**
```json
{
  "has_data": false,
  "error": "Unable to generate sales forecast."
}
```