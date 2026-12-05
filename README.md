# 🚀 SAAR AI v1.1.0
### Discover the Essence of Your Data

SAAR AI is an AI-powered data analyst that automatically validates, cleans, analyzes, and explains datasets in a single workflow.

Upload a CSV or Excel file, and SAAR generates a complete executive analytics dashboard with intelligent insights, machine learning recommendations, and downloadable reports.

---

## ✨ Features

### 📂 Dataset Upload
- CSV & Excel support
- Automatic dataset registration
- Real-time processing pipeline

### ✅ Intelligent Validation
Detects:
- Missing values
- Duplicate rows
- Duplicate column names
- Empty datasets
- Invalid encoding
- Schema issues
- Data quality problems

Every validation error includes a human-readable explanation and recovery guidance.

---

### 🧹 Automated Data Cleaning

SAAR automatically performs cleaning where appropriate.

Examples:
- Missing value handling
- Duplicate removal
- Type normalization
- Dataset preparation for analysis

The cleaned dataset can be exported after processing.

---

### 📊 Data Quality Assessment

Every uploaded dataset receives a quality score.

Example:

Initial Score:
86/100

↓

After automated cleaning:

96/100

The dashboard also shows improvements applied during cleaning.

---

### 📈 Automated EDA

Generates:

- Executive Summary
- Dataset Statistics
- Correlation Analysis
- Feature Overview
- Distribution Analysis
- Missing Value Analysis
- Outlier Detection

---

### 🤖 Machine Learning Recommendations

Suggests candidate targets using column names and structure; it does not train models:

- Suggested ML task (classification / regression / clustering)
- Suggested candidate algorithms
- Ranked target column candidates with human-readable reasons (excluding IDs)
- Modeling readiness & reliability caveats

---

### 🧠 AI Explanation Layer

SAAR converts statistical outputs into business-friendly explanations.

Three explanation levels:

- Beginner
- Intermediate
- Expert

---

### 📑 Executive Reports

Generate reports in multiple formats.

- HTML
- PDF
- Markdown
- JSON

---

### ⚡ Real-Time Processing

Live processing timeline:

✔ Validation

✔ Schema Detection

✔ EDA & Statistics

✔ Data Cleaning

✔ ML Recommendation

✔ AI Insight Generation

✔ Report Generation

---

## 🛠 Tech Stack

### Frontend
- Next.js
- React
- TypeScript
- Tailwind CSS

### Backend
- FastAPI
- Python
- Pandas
- NumPy
- Scikit-Learn
- OpenPyXL

### AI
- Google Gemini
- Rule Engine
- Structured Prompting

### Infrastructure
- Redis
- WebSockets
- Vercel
- Render

---

## 📁 Project Structure

```
frontend/
backend/
storage/
docs/

```

---

## 🚀 Local Setup

### Backend

```bash
cd backend

python -m venv venv

source venv/bin/activate

pip install -r requirements.txt

uvicorn main:app --reload
```

---

### Frontend

```bash
cd frontend

npm install

npm run dev
```

---

## 🌐 Deployment

Frontend:
- Vercel

Backend:
- Render

---

## 🎯 Why SAAR?

Traditional BI dashboards only visualize data.

SAAR goes beyond visualization by:

- Validating datasets
- Automatically cleaning data
- Measuring data quality
- Detecting schema issues
- Performing EDA
- Recommending ML approaches
- Generating AI-powered executive summaries
- Producing downloadable reports

The goal is to automate the repetitive work of a data analyst while keeping results transparent and explainable.

---

## 📌 Current Version

**SAAR AI v1.0**

### Stable Features

- Dataset Validation
- Automatic Cleaning
- Quality Scoring
- Executive Dashboard
- AI Insights
- ML Recommendations
- Report Generation
- Real-time Processing Timeline
- Clean Dataset Export

---

## 🔮 Future Roadmap

### v2

- SQL Database Connector
- Multiple Dataset Analysis
- Natural Language Queries
- Interactive AI Chat
- Custom Dashboard Builder

### v3

- Predictive Analytics
- Time Series Forecasting
- AutoML
- Enterprise Integrations

---

## 📐 How the Quality Score Works

Every dataset starts at **100** and receives deterministic deductions based on EDA findings:
- **Missing values:** up to `-25` (`min(25, missing_pct * 0.5)`)
- **Duplicate rows:** up to `-15` (`min(15, 3 + dup_pct * 0.5)`)
- **Empty columns:** up to `-20` (`min(20, len(empty_cols) * 8)`)
- **Constant columns:** up to `-15` (`min(15, len(constant_cols) * 4)`)
- **Numerical outliers:** up to `-10` (`min(10, outlier_pct * 0.2)`)
- **Multicollinearity:** deductions for highly correlated feature pairs

---

## 🔒 Limitations & Privacy

- **Retention:** Uploaded datasets and analysis results are isolated to your session (`X-Session-Token`) and automatically purged after **24 hours** (`RETENTION_HOURS`), or immediately via **Delete my data**.
- **File Limits:** `.csv` and `.xlsx` files up to `25 MB` (`MAX_UPLOAD_MB`), `500,000` rows, and `500` columns.
- **Third-Party AI:** When AI narration is enabled (`use_ai=true`), only aggregate schema and statistical summaries are sent to Google Gemini or OpenAI (sample/top values are omitted by default unless `SEND_SAMPLE_VALUES=true`). Uncheck **Use AI narration** on upload to run purely on the local Python rule engine.
- **ML Scope:** SAAR suggests candidate tasks and target columns heuristically; it does not train or evaluate models.
- **Leading Zeros in Cleaned Exports:** Because the working copy is re-serialized by pandas during cleaning, identifier-like columns with leading zeros (e.g. ZIP codes) can lose leading zeros in cleaned exports; download `?version=original` to retrieve the exact uploaded bytes.

---

## 👨‍💻 Author

**Rajat Singh**

Computer Science Student • AI Engineer

Building practical AI products focused on intelligent automation and explainable analytics.

---

⭐ If you found this project interesting, consider giving it a star.