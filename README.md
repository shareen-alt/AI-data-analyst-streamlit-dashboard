# 📊 AI Data Analyst Dashboard

An interactive Streamlit dashboard for the Superstore sales dataset, with an AI analyst powered by Claude.

## Features
- **KPIs**: sales, profit, margin, orders, customers, average discount
- **Filters**: date range, region, segment, category
- **Charts**: monthly trend, category/segment/region performance, US state map, sub-category profit, discount vs. profit
- **Instant insights**: rule-based findings, no API key needed
- **AI analyst**: executive briefing, one-click "where are we losing money?", free-form chat
- **Data explorer**: pick columns, download the filtered CSV
- **Data quality report**: rows before/after cleaning, missing values, duplicates, invalid dates and numbers
- **Bring your own data**: upload a CSV/Excel file that follows the Superstore column structure (see below)

## Setup
```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt
export ANTHROPIC_API_KEY=sk-ant-...   # optional; can also be pasted in the sidebar
streamlit run app.py
```

## Data requirements
This dashboard is built for **Superstore-style sales data**. It does **not** accept arbitrary CSV/Excel files.
An uploaded file must contain these columns (names must match exactly, case-sensitive):

| Used for | Columns |
|---|---|
| Orders and dates | `Order ID`, `Order Date` |
| Filters and breakdowns | `Region`, `Segment`, `Category`, `Sub-Category` |
| Geography tab | `State` |
| Products tab | `Product Name` |
| Measures (must be numeric) | `Sales`, `Quantity`, `Discount`, `Profit` |

Optional: `Customer ID` (customer count), `Ship Date` (ship days), `Ship Mode` (ship-mode breakdown).
`Discount` is expected as a fraction (0.2 = 20%). A file with missing required columns is rejected with a message naming them.

### Cleaning rules
- Numbers stored as text (e.g. `1,234.50`, `$99`) are converted. Values that cannot be converted are reported.
- A row is **removed** only if `Order Date`, `Sales`, `Profit`, `Quantity` or `Discount` is blank or invalid.
  The removed count is shown in the sidebar and on the **Data quality** tab.
- Duplicate rows (ignoring `Row ID`) are **reported but kept**, since a repeated order line can be legitimate.
- The date filter's end date is inclusive, even if `Order Date` contains times.

## Project structure
```
app.py                  Streamlit UI
analytics.py            Loading/cleaning, data quality report, KPIs, aggregations, insights, AI context builder
ai_assistant.py         Claude API wrapper
data/superstore.csv
tests/test_analytics.py Automated tests
```

## Tests
```bash
pip install -r requirements-dev.txt
pytest
```
(`python -m unittest discover -s tests -t .` also works without installing anything extra.)
The tests cover loading (CSV, Excel, encodings), required-column validation, numeric/date cleaning, the data quality
report, KPI calculations, empty datasets, invalid files, the inclusive date filter, and the AI privacy guarantee.

## How the AI works
The model never receives raw rows. `analytics.build_context()` turns the *currently filtered* data into a compact
summary (by region, segment, category, year, sub-category, state, discount level, ship mode), and that summary is
sent as context with your question. This is cheaper, faster, and avoids exposing customer-level records:
customer names and IDs are never included, only the overall customer count. The "What the AI can see" expander in the
AI Analyst tab shows exactly what is sent.
Change the model with the `CLAUDE_MODEL` environment variable or the sidebar field.

## Notes
- The bundled CSV is Latin-1 encoded; the loader handles that automatically.
- Uploaded files must contain the required columns listed under **Data requirements**.
