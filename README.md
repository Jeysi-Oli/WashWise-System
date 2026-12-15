# WashWise

> **An Integrated Web-Based Laundry Order Management and Sales Analytics System**

| Project Information | Details |
| :--- | :--- |
| **Client** | BM's Laundry Shop (Brgy. Banaybanay II, San Jose, Batangas) |
| **Program & Section** | Bachelor of Science in Information Technology - Business Analytics (`BSIT-BA-3101`) |
| **Institution** | Batangas State University - The National Engineering University (Lipa Campus) |
| **Project Team** | John Clarence M. Oli, Angle Mia L. Vargas, Ronalyn M. Silva |

## Quick Links

- **Live Web Application (Render):** [WashWise Live App](https://washwise-system.onrender.com/) *(Free-tier hosting may take 30-50 seconds to wake up on first load)*
- **AI Forecasting Docs (BAT 402):** [View ML Model & API Documentation](docs/README.md)
- **Google Colab Notebook (View Only):** [WashWise Sales Forecasting Notebook](https://colab.research.google.com/drive/1Pgu-Hv3-zrrgRmvcf6e6L6R72fRJXtYu?usp=sharing)

---

## Overview

**WashWise** replaces manual logbooks and spreadsheets at BM's Laundry Shop with a centralized web application for daily laundry operations, digital payments, automated SMS alerts, login-free order tracking, and business analytics. It also includes an integrated **Dual-Target Machine Learning Sales & Order Forecasting** module powered by live local weather data.

---

## Core Features

* **Order & Service Management:** Create, update, and track laundry orders with automated pricing (`Wash, Dry, & Fold` per kg or per piece, including the PHP 180 minimum charge rule) and configurable service catalogs.
* **Payments & Verified QR E-Receipts:** Supports Cash, Manual GCash (with Shop QR), and online GCash payments via **Xendit**, plus printable and scannable online QR code e-receipts (`QRious`).
* **Login-Free Order Tracking & Automated SMS Alerts:** Public, privacy-masked order progress tracking (`/track`) alongside automated Ready-for-Pickup SMS e-receipt notifications powered by **TextBee API**.
* **Authentication & Security:** Granular Role-Based Access Control (`Owner` and `Staff`), Owner account approval, email password reset (`Flask-Mail`), Google OAuth 2.0 (`Authlib`), Security Audit Trail, and 3-step facial recognition with valid ID verification (**OpenCV YuNet + SFace** and **MediaPipe Face Mesh**).
* **Business Intelligence & Reports:** Interactive sales trends, service and payment breakdowns, top customers (`Chart.js`), and filterable reports with CSV export.
* **AI Sales & Demand Forecasting:** Embedded **Tuned Random Forest** model (`v2.0.0`) predicting 7-day to 14-day daily revenue (`R² = 0.8854`, `± PHP 506.48` MAE) and order volume (`R² = 0.9328`, `± 1.20` orders MAE) using live **Open-Meteo** rain forecasts and actionable `HIGH` / `NORMAL` / `LOW` advisories. *(Full model details and REST API contract are documented in [`docs/README.md`](docs/README.md).)*

---

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| **Backend** | Python 3, Flask 3.1, Gunicorn, Pydantic v2, Flask-Mail, Authlib |
| **Database** | MySQL / TiDB Cloud (`mysql-connector-python`) |
| **Frontend** | HTML5, CSS3, Vanilla JavaScript, Chart.js, QRious |
| **Machine Learning** | scikit-learn 1.9.1, NumPy 2.5.4, Joblib 1.6.0 (pure-NumPy inference, no `pandas` on Render) |
| **Biometrics** | OpenCV (`YuNet` + `SFace` ONNX models), MediaPipe Face Mesh |
| **External APIs & Hosting** | Xendit API (GCash), TextBee API (SMS), Open-Meteo Forecast API, Render |

---

## Project Structure

```text
WashWise-System/
├── app/
│   ├── models/                 # Trained ML bundle (.pkl) and ONNX face models
│   ├── routes/                 # Modular Flask blueprints (orders, payments, analytics, auth, etc.)
│   ├── services/               # ML forecasting engine (ml_forecast.py) & Xendit integration
│   ├── static/                 # CSS, images, Chart.js/QRious vendors, and modular JS files
│   ├── templates/              # Jinja2 templates (auth, dashboard, public, errors)
│   ├── biometric_utils.py      # Face detection & recognition helpers
│   ├── db.py                   # MySQL / TiDB Cloud connection layer
│   ├── pricing.py              # Laundry pricing & minimum-charge logic
│   └── utils.py                # Auth decorators & shared utilities
├── database/
│   ├── schema.sql              # Database schema
│   └── seed.sql                # Initial seed data
├── docs/
│   └── README.md               # BAT 402 AI Sales Forecasting model & API documentation
├── config.py                   # App configuration loader
├── create_user.py              # Helper script to create initial accounts
├── Procfile                    # Render / Gunicorn start command
├── requirements.txt            # Pinned production dependencies (UTF-8)
└── run.py                      # Local Flask entry point
```

---

## Local Setup (Windows 11 PowerShell)

1. **Clone the repository:**
   ```powershell
   git clone https://github.com/Jeysi-Oli/WashWise-System.git
   cd WashWise-System
   ```

2. **Create and activate a virtual environment:**
   ```powershell
   python -m venv venv
   .\venv\Scripts\Activate.ps1
   ```

3. **Install dependencies:**
   ```powershell
   pip install -r requirements.txt
   ```

4. **Configure environment variables:**
   ```powershell
   copy .env.example .env
   ```
   Update `.env` with your MySQL/TiDB Cloud, Flask secret key, Mail, Google OAuth, Xendit, and TextBee credentials.

5. **Initialize the database and run the app:**
   * Import `database/schema.sql` (and optionally `database/seed.sql`) into your MySQL/TiDB database.
   * Create an initial account if needed (`python create_user.py`), then start the server:
   ```powershell
   python run.py
   ```

---

## System & Analytics Documentation

* **AI Sales Forecasting & API Docs (BAT 402):** [`docs/README.md`](docs/README.md) - Full ML pipeline, dataset cleaning steps, model benchmarking (`Seasonal Naive` vs. `Multiple Linear Regression` vs. `Tuned Random Forest`), Colab reproducibility guide, and `/api/analytics/forecast` Pydantic REST API contract.
* **System Documentation (IT 313):** [Google Drive Folder](https://drive.google.com/drive/folders/1gDEDRvNX-up0U68vHqrZBXChEPXidrza?usp=sharing) - Complete project proposal, methodology, system screenshots, and functional testing results.