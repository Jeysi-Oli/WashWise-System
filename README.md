# WashWise

> **An Integrated Web-Based Laundry Order Management and Sales Analytics System**

| Project Information   | Details                                                                             |
| :-------------------- | :---------------------------------------------------------------------------------- |
| **Client**            | BM's Laundry Shop (Brgy. Banaybanay II, San Jose, Batangas)                         |
| **Program & Section** | Bachelor of Science in Information Technology - Business Analytics (`BSIT-BA-3101`) |
| **Institution**       | Batangas State University - The National Engineering University (Lipa Campus)       |
| **Project Team**      | John Clarence M. Oli, Angle Mia L. Vargas, Ronalyn M. Silva                         |

## Quick Links

- **Live Web Application (Render):** [WashWise Live App](https://washwise-system.onrender.com/) _(Free-tier hosting may take 30-50 seconds to wake up on first load)_
- **AI Forecasting & API Docs (BAT 402):** [View ML Model & API Documentation](docs/README.md)
- **Google Colab Notebook (View Only):** [WashWise Sales Forecasting Notebook](https://colab.research.google.com/drive/1QLPVNE8XflOZzDppBWpR9U7WAEJWI5a1?usp=sharing)

---

## Overview

**WashWise** replaces manual logbooks and spreadsheets at BM's Laundry Shop with one web application for daily laundry operations, digital payments, SMS pickup alerts, login-free order tracking, and sales analytics. It also includes a **Dual-Target Machine Learning Sales & Order Forecasting** module connected to live local weather data.

---

## Core Features

- **Order & Service Management:** Create, update, and track laundry orders (`Wash, Dry, & Fold` per kg or per piece) with automatic pricing (PHP 30 per unit and PHP 180 minimum charge per item), direct Owner order cancellation, and inline Owner password override for Staff cancellations.
- **Payments & QR E-Receipts:** Supports Cash, Manual GCash (Shop QR), and online GCash payments via **Xendit**, along with printable and scannable online QR code e-receipts (`QRious`).
- **Public Tracking & SMS Alerts:** Login-free, privacy-masked order progress tracking (`/track`) and Ready-for-Pickup SMS e-receipt notifications through **TextBee API**.
- **Accounts & Security:** `Owner` and `Staff` role separation, Owner sign-up approval, tabbed Settings, email password reset (`Flask-Mail`), Google OAuth 2.0 (`Authlib`), Security Audit Trail, and 3-step face verification with valid ID checks (**OpenCV YuNet + SFace** and **MediaPipe Face Mesh**).
- **Dashboard, Analytics & Reports:** Live counter KPIs with **San Jose, Batangas** shop weather (with location switcher) and Priority Queue; `/analytics` with date filtering, Sales Revenue Trend, Service Breakdown, Peak Day of the Week, Busiest Drop-Off Hours, Payment Method Distribution, New vs. Repeat Customers, and Top 5 Customers (`Chart.js`); `/reports` with **Print / PDF**, **Excel (`.xlsx`)**, and **CSV** exports, plus role-scoped Staff shift remittance (`My Sales Report`).
- **AI Sales & Demand Forecasting:** Embedded **Tuned Random Forest** model (`v2.0.0`) predicting 7-day to 14-day daily revenue (`R² = 0.8854`, `± PHP 506.48` MAE) and order volume (`R² = 0.9328`, `± 1.20` orders MAE) using live **Open-Meteo** rain forecasts and `HIGH` / `NORMAL` / `LOW` demand advisories. _(Full pipeline details and REST API contract are documented in [`docs/README.md`](docs/README.md).)_

---

## Tech Stack

| Layer                       | Technologies                                                                                |
| :-------------------------- | :------------------------------------------------------------------------------------------ |
| **Backend**                 | Python 3, Flask 3.1, Gunicorn, Pydantic v2, Flask-Mail, Authlib                             |
| **Database**                | MySQL / TiDB Cloud (`mysql-connector-python`)                                               |
| **Frontend**                | HTML5, CSS3, Vanilla JavaScript, Chart.js, QRious                                           |
| **Machine Learning**        | scikit-learn 1.9.1, NumPy 2.5.4, Joblib 1.6.0 (pure-NumPy inference, no `pandas` on Render) |
| **Biometrics**              | OpenCV (`YuNet` + `SFace` ONNX models), MediaPipe Face Mesh                                 |
| **External APIs & Hosting** | Xendit API (GCash), TextBee API (SMS), Open-Meteo Forecast API, Render                      |

---

## Project Structure

```text
WashWise-System/
├── app/
│   ├── models/                 # Trained ML bundle (.pkl) and ONNX face models
│   ├── routes/                 # Flask blueprints (orders, payments, analytics, auth, etc.)
│   ├── services/               # ML forecasting engine (ml_forecast.py) & Xendit helper
│   ├── static/                 # CSS, images, Chart.js/QRious vendors, and JS files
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
    - Import `database/schema.sql` (and optionally `database/seed.sql`) into your MySQL/TiDB database.
    - Create an initial account if needed (`python create_user.py`), then start the server:
    ```powershell
    python run.py
    ```

---

## System & Analytics Documentation

- **AI Sales Forecasting & API Docs (BAT 402):** [`docs/README.md`](docs/README.md) - Full ML pipeline, dataset cleaning steps, model comparison (`Seasonal Naive` vs. `Multiple Linear Regression` vs. `Tuned Random Forest`), Colab setup guide, and `/api/analytics/forecast` REST API contract.
- **System Documentation (IT 313):** [Google Drive Folder](https://drive.google.com/drive/folders/1gDEDRvNX-up0U68vHqrZBXChEPXidrza?usp=sharing) - Project proposal, methodology, system screenshots, and functional testing results.
