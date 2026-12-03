"""AI Data Analyst Dashboard - run with:  streamlit run app.py"""
import os
from pathlib import Path

import pandas as pd
import plotly.express as px
import streamlit as st

import analytics as an
from ai_assistant import AUTO_REPORT_PROMPT, DEFAULT_MODEL, ask_claude

DEFAULT_DATA = Path(__file__).parent / "data" / "superstore.csv"

st.set_page_config(page_title="AI Data Analyst", page_icon="📊", layout="wide")


@st.cache_data(show_spinner="Loading data...")
def cached_load(raw: bytes, filename: str):
    return an.load_data_with_report(raw, filename)  # (cleaned DataFrame, DataQualityReport)


# ---------------------------------------------------------------- sidebar: data
st.sidebar.title("📊 AI Data Analyst")
uploaded = st.sidebar.file_uploader("Upload your own CSV / Excel (optional)", type=["csv", "xlsx"])

try:
    if uploaded is not None:
        df_all, quality = cached_load(uploaded.getvalue(), uploaded.name)
        st.sidebar.success(f"Loaded {uploaded.name}")
    else:
        df_all, quality = cached_load(DEFAULT_DATA.read_bytes(), DEFAULT_DATA.name)
        st.sidebar.caption("Using the bundled Superstore sample dataset.")
    if quality.rows_removed:
        st.sidebar.warning(
            f"{quality.rows_removed:,} of {quality.rows_before:,} rows were removed during "
            "cleaning. See the Data quality tab."
        )
except Exception as e:
    st.error(f"Could not load the data: {e}")
    st.stop()

# ------------------------------------------------------------- sidebar: filters
st.sidebar.header("Filters")
dmin, dmax = df_all["Order Date"].min().date(), df_all["Order Date"].max().date()
date_range = st.sidebar.date_input("Order date", (dmin, dmax), min_value=dmin, max_value=dmax)


def multiselect(label: str, col: str):
    opts = sorted(df_all[col].dropna().unique())
    return st.sidebar.multiselect(label, opts, default=opts)


regions = multiselect("Region", "Region")
segments = multiselect("Segment", "Segment")
categories = multiselect("Category", "Category")

df = df_all[
    df_all["Region"].isin(regions)
    & df_all["Segment"].isin(segments)
    & df_all["Category"].isin(categories)
]
if isinstance(date_range, (tuple, list)) and len(date_range) == 2:
    df = an.filter_by_date(df, date_range[0], date_range[1])  # end date is inclusive

# ----------------------------------------------------------- sidebar: AI config
st.sidebar.header("AI settings")


def get_server_api_key() -> str:
    """Server-side key: environment variable first, then Streamlit secrets."""
    try:
        saved_api_key = st.secrets.get("ANTHROPIC_API_KEY", "")
    except Exception:  # no secrets.toml / not configured
        saved_api_key = ""
    return os.getenv("ANTHROPIC_API_KEY") or saved_api_key or ""


server_api_key = get_server_api_key()
if server_api_key:
    # The key stays on the server. It is deliberately NOT used as the widget's
    # default value, because that would send it to the browser.
    st.sidebar.success("API key loaded from server configuration.")
    api_key = server_api_key
else:
    api_key = st.sidebar.text_input(
        "Anthropic API key", type="password",
        help="Or set ANTHROPIC_API_KEY as an environment variable or in .streamlit/secrets.toml.",
    )
model = st.sidebar.text_input("Model", value=DEFAULT_MODEL)
st.sidebar.caption("The AI only sees an aggregated summary of the filtered data, never raw rows.")

# ------------------------------------------------------------------------ header
st.title("📊 AI Data Analyst Dashboard")
if df.empty:
    st.warning("No data matches the current filters.")
    st.stop()

k = an.compute_kpis(df)
c1, c2, c3, c4, c5, c6 = st.columns(6)
c1.metric("Sales", f"${k['sales']:,.0f}")
c2.metric("Profit", f"${k['profit']:,.0f}")
c3.metric("Profit margin", f"{k['margin']:.1f}%")
c4.metric("Orders", f"{k['orders']:,}")
c5.metric("Customers", f"{k['customers']:,}")
c6.metric("Avg discount", f"{k['avg_discount']:.1f}%")

tab_overview, tab_geo, tab_products, tab_discount, tab_data, tab_quality, tab_ai = st.tabs(
    ["Overview", "Geography", "Products", "Discounts", "Data explorer", "Data quality", "🤖 AI Analyst"]
)

# --------------------------------------------------------------------- overview
with tab_overview:
    trend = an.monthly_trend(df)
    fig = px.line(trend, x="Month", y=["Sales", "Profit"], title="Monthly sales and profit")
    fig.update_layout(legend_title_text="", yaxis_title="USD")
    st.plotly_chart(fig, use_container_width=True)

    left, right = st.columns(2)
    cat = an.group_summary(df, "Category")
    left.plotly_chart(
        px.bar(cat, x="Category", y=["Sales", "Profit"], barmode="group", title="Category performance"),
        use_container_width=True,
    )
    seg = an.group_summary(df, "Segment")
    right.plotly_chart(
        px.pie(seg, names="Segment", values="Sales", hole=0.45, title="Sales by segment"),
        use_container_width=True,
    )

    reg = an.group_summary(df, "Region")
    st.plotly_chart(
        px.bar(reg, x="Region", y="Margin %", color="Margin %", color_continuous_scale="RdYlGn",
               title="Profit margin by region"),
        use_container_width=True,
    )

# -------------------------------------------------------------------- geography
with tab_geo:
    state = an.group_summary(df, "State")
    us_abbr = {
        "Alabama": "AL", "Arizona": "AZ", "Arkansas": "AR", "California": "CA", "Colorado": "CO",
        "Connecticut": "CT", "Delaware": "DE", "District of Columbia": "DC", "Florida": "FL",
        "Georgia": "GA", "Idaho": "ID", "Illinois": "IL", "Indiana": "IN", "Iowa": "IA",
        "Kansas": "KS", "Kentucky": "KY", "Louisiana": "LA", "Maine": "ME", "Maryland": "MD",
        "Massachusetts": "MA", "Michigan": "MI", "Minnesota": "MN", "Mississippi": "MS",
        "Missouri": "MO", "Montana": "MT", "Nebraska": "NE", "Nevada": "NV",
        "New Hampshire": "NH", "New Jersey": "NJ", "New Mexico": "NM", "New York": "NY",
        "North Carolina": "NC", "North Dakota": "ND", "Ohio": "OH", "Oklahoma": "OK",
        "Oregon": "OR", "Pennsylvania": "PA", "Rhode Island": "RI", "South Carolina": "SC",
        "South Dakota": "SD", "Tennessee": "TN", "Texas": "TX", "Utah": "UT", "Vermont": "VT",
        "Virginia": "VA", "Washington": "WA", "West Virginia": "WV", "Wisconsin": "WI",
        "Wyoming": "WY",
    }
    state["Code"] = state["State"].map(us_abbr)
    metric = st.radio("Colour by", ["Sales", "Profit", "Margin %"], horizontal=True)
    mapped = state.dropna(subset=["Code"])
    fig = px.choropleth(
        mapped, locations="Code", locationmode="USA-states", color=metric, scope="usa",
        hover_name="State", hover_data=["Sales", "Profit", "Margin %"],
        color_continuous_scale="RdYlGn" if metric != "Sales" else "Blues",
        color_continuous_midpoint=0 if metric != "Sales" else None,
    )
    st.plotly_chart(fig, use_container_width=True)

    a, b = st.columns(2)
    a.subheader("Top 10 states by sales")
    a.dataframe(state.head(10)[["State", "Sales", "Profit", "Margin %"]], hide_index=True)
    b.subheader("10 least profitable states")
    b.dataframe(state.nsmallest(10, "Profit")[["State", "Sales", "Profit", "Margin %"]], hide_index=True)

# --------------------------------------------------------------------- products
with tab_products:
    sub = an.group_summary(df, "Sub-Category").sort_values("Profit")
    st.plotly_chart(
        px.bar(sub, x="Profit", y="Sub-Category", orientation="h", color="Profit",
               color_continuous_scale="RdYlGn", color_continuous_midpoint=0,
               title="Profit by sub-category"),
        use_container_width=True,
    )
    top_n = st.slider("Top N products", 5, 25, 10)
    prod = an.group_summary(df, "Product Name")
    p1, p2 = st.columns(2)
    p1.subheader("Best sellers (sales)")
    p1.dataframe(prod.head(top_n)[["Product Name", "Sales", "Profit", "Margin %"]], hide_index=True)
    p2.subheader("Biggest money losers")
    p2.dataframe(prod.nsmallest(top_n, "Profit")[["Product Name", "Sales", "Profit", "Margin %"]],
                 hide_index=True)

# -------------------------------------------------------------------- discounts
with tab_discount:
    buckets = an.discount_buckets(df)
    st.plotly_chart(
        px.bar(buckets, x="Bucket", y="Profit", color="Profit", color_continuous_scale="RdYlGn",
               color_continuous_midpoint=0, title="Total profit by discount level"),
        use_container_width=True,
    )
    sample = df.sample(min(len(df), 3000), random_state=1)
    st.plotly_chart(
        px.scatter(sample, x="Discount", y="Profit", color="Category", opacity=0.5,
                   title="Discount vs. profit (random sample of up to 3,000 order lines)"),
        use_container_width=True,
    )
    st.caption("Discounts above ~20-30% are where most losses appear.")

# ---------------------------------------------------------------- data explorer
with tab_data:
    st.write(f"{len(df):,} rows after filters")
    cols = st.multiselect("Columns", list(df.columns), default=list(df.columns[:12]))
    st.dataframe(df[cols] if cols else df, height=450)
    st.download_button("⬇️ Download filtered CSV", df.to_csv(index=False).encode("utf-8"),
                       file_name="filtered_data.csv", mime="text/csv")
    with st.expander("Column statistics"):
        st.dataframe(df.describe(include="all").T)

# ----------------------------------------------------------------- data quality
with tab_quality:
    st.caption("Checks run on the file as uploaded, before any sidebar filters are applied.")
    q1, q2, q3, q4 = st.columns(4)
    q1.metric("Rows before cleaning", f"{quality.rows_before:,}")
    q2.metric("Rows after cleaning", f"{quality.rows_after:,}")
    q3.metric("Rows removed", f"{quality.rows_removed:,}")
    q4.metric("Duplicate rows", f"{quality.duplicate_rows:,}")
    st.caption(
        "Rows are removed only if Order Date, Sales, Profit, Quantity or Discount is blank or "
        "invalid. Duplicate rows (ignoring Row ID) are reported but kept, because a repeated "
        "order line can be legitimate."
    )

    st.subheader("Invalid dates and numbers")
    st.dataframe(quality.invalid_table(), hide_index=True)

    st.subheader("Missing values by column")
    st.dataframe(quality.missing_by_column, hide_index=True)

# -------------------------------------------------------------------- AI analyst
with tab_ai:
    st.subheader("Instant insights (no API key needed)")
    for line in an.rule_based_insights(df):
        st.markdown(f"- {line}")

    st.divider()
    st.subheader("Ask the AI analyst")
    if not api_key:
        st.info("Add your Anthropic API key in the sidebar to chat with the analyst.")

    context = an.build_context(df)
    with st.expander("What the AI can see (data summary)"):
        st.code(context)

    if "chat" not in st.session_state:
        st.session_state.chat = []

    def run_ai(question: str) -> None:
        st.session_state.chat.append({"role": "user", "content": question})
        try:
            with st.spinner("Analyzing..."):
                answer = ask_claude(api_key, context, st.session_state.chat, model)
        except Exception as e:
            st.session_state.chat.pop()
            st.error(f"AI request failed: {e}")
            return
        st.session_state.chat.append({"role": "assistant", "content": answer})

    b1, b2, b3 = st.columns(3)
    if b1.button("📝 Executive briefing", disabled=not api_key):
        run_ai(AUTO_REPORT_PROMPT)
    if b2.button("💸 Where are we losing money?", disabled=not api_key):
        run_ai("Where are we losing money, and what would you change first?")
    if b3.button("🗑️ Clear chat"):
        st.session_state.chat = []

    for msg in st.session_state.chat:
        with st.chat_message(msg["role"]):
            st.markdown(msg["content"])

    if prompt := st.chat_input("e.g. Why is the Central region less profitable?", disabled=not api_key):
        run_ai(prompt)
        st.rerun()
