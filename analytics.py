"""Data loading, KPI calculations and insight generation (no Streamlit/AI code here)."""
from __future__ import annotations

import io
from dataclasses import dataclass

import numpy as np
import pandas as pd

# Every column below is used by the dashboard. State feeds the Geography tab and the
# AI context; Product Name feeds the Products tab. Rejecting files that lack them up
# front is better than letting a tab crash later.
REQUIRED_COLUMNS = {
    "Order ID", "Order Date", "Region", "Segment", "Category",
    "Sub-Category", "State", "Product Name",
    "Sales", "Quantity", "Discount", "Profit",
}
NUMERIC_COLUMNS = ("Sales", "Profit", "Quantity", "Discount")
DATE_COLUMNS = ("Order Date", "Ship Date")  # Ship Date is optional


_ENCODINGS = ("utf-8-sig", "cp1252", "cp932", "gb18030", "euc-kr", "latin-1")


def _looks_like_excel(raw: bytes) -> str | None:
    """Detect Excel files by their magic bytes, regardless of the file extension."""
    if raw[:4] == b"PK\x03\x04":
        return "openpyxl"  # .xlsx / .xlsm
    if raw[:8] == b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1":
        return "xlrd"  # legacy .xls
    return None


def _decode(raw: bytes) -> str:
    """Decode bytes of unknown encoding into text, trying the most likely encodings."""
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):  # UTF-16 BOM
        return raw.decode("utf-16")
    if raw[:3] == b"\xef\xbb\xbf":
        return raw.decode("utf-8-sig")
    try:  # optional: use charset-normalizer if it happens to be installed
        from charset_normalizer import from_bytes
        best = from_bytes(raw).best()
        if best is not None:
            return str(best)
    except Exception:
        pass
    for enc in _ENCODINGS:
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _read_csv_bytes(raw: bytes) -> pd.DataFrame:
    """Read a CSV of unknown encoding/delimiter (UTF-8, Latin-1/cp1252, UTF-16, ...)."""
    text = _decode(raw)
    df = pd.read_csv(io.StringIO(text))
    if df.shape[1] == 1:  # probably ';' or tab separated
        df = pd.read_csv(io.StringIO(text), sep=None, engine="python")
    return df


def _read_any(raw: bytes, name: str) -> pd.DataFrame:
    engine = _looks_like_excel(raw)
    if engine:
        try:
            return pd.read_excel(io.BytesIO(raw), engine=engine)
        except ImportError as e:
            raise ValueError(f"Reading this Excel file needs an extra package: {e}") from e
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        raise ValueError("This file has an Excel extension but is not a valid Excel workbook.")
    return _read_csv_bytes(raw)


@dataclass
class DataQualityReport:
    """What was found in the uploaded file, and what cleaning did to it."""

    rows_before: int
    rows_after: int
    duplicate_rows: int  # reported only, never removed
    missing_by_column: pd.DataFrame  # Column | Missing | Missing %
    invalid_dates: dict  # column -> count of non-blank values that are not dates
    invalid_numeric: dict  # column -> count of non-blank values that are not numbers
    invalid_examples: dict  # column -> up to 5 offending raw values

    @property
    def rows_removed(self) -> int:
        return self.rows_before - self.rows_after

    def invalid_table(self) -> pd.DataFrame:
        rows = []
        for check, counts in (("Date", self.invalid_dates), ("Number", self.invalid_numeric)):
            for col, n in counts.items():
                rows.append({
                    "Column": col, "Expected": check, "Invalid values": n,
                    "Examples": ", ".join(self.invalid_examples.get(col, [])),
                })
        return pd.DataFrame(rows, columns=["Column", "Expected", "Invalid values", "Examples"])


def _blank_mask(series: pd.Series) -> pd.Series:
    """True for NaN and for empty / whitespace-only strings."""
    blank = series.isna()
    if not pd.api.types.is_numeric_dtype(series):
        blank = blank | series.astype(str).str.strip().eq("")
    return blank


def _coerce_numeric(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    """Return (numbers, invalid_mask). Text such as '1,234.50' or '$99' is accepted;
    anything else that is not blank is flagged invalid and becomes NaN."""
    blank = _blank_mask(series)
    if pd.api.types.is_numeric_dtype(series) and not pd.api.types.is_bool_dtype(series):
        num = series.astype("float64")
    else:
        text = series.astype(str).str.strip().str.replace(r"[$,\s]", "", regex=True)
        num = pd.to_numeric(text.mask(blank), errors="coerce").astype("float64")
    num = num.where(np.isfinite(num))  # inf is not a usable value either
    return num, ~blank & num.isna()


def _coerce_dates(series: pd.Series) -> tuple[pd.Series, pd.Series]:
    blank = _blank_mask(series)
    parsed = pd.to_datetime(series.mask(blank), errors="coerce")
    return parsed, ~blank & parsed.isna()


def _examples(raw: pd.Series, invalid: pd.Series, n: int = 5) -> list[str]:
    return [str(v) for v in raw[invalid].drop_duplicates().head(n)]


def _read_raw(source, filename: str) -> pd.DataFrame:
    name = filename.lower()
    if isinstance(source, bytes):
        raw = source
    elif isinstance(source, str):
        with open(source, "rb") as f:
            raw = f.read()
    else:  # file-like object, e.g. Streamlit UploadedFile
        raw = source.read()
    if not raw.strip():
        raise ValueError("The file is empty.")
    try:
        return _read_any(raw, name)
    except ValueError:
        raise
    except Exception as e:  # corrupt workbook, ragged CSV, ...
        raise ValueError(f"Could not read this file as CSV or Excel: {e}") from e


def load_data_with_report(source, filename: str = "data.csv") -> tuple[pd.DataFrame, DataQualityReport]:
    """Load a CSV/Excel file (path, bytes or file-like), validate and clean it.

    Rows are removed only when Order Date or one of Sales/Profit/Quantity/Discount
    is blank or unparseable (they cannot be analysed). Every such value is counted
    in the returned DataQualityReport. Raises ValueError for unusable files.
    """
    raw_df = _read_raw(source, filename)
    raw_df.columns = [str(c).strip() for c in raw_df.columns]

    missing = REQUIRED_COLUMNS - set(raw_df.columns)
    if missing:
        raise ValueError(
            "This dashboard expects Superstore-style data. "
            f"Missing columns: {', '.join(sorted(missing))}"
        )

    rows_before = len(raw_df)
    if rows_before == 0:
        raise ValueError("The file has the right columns but contains no data rows.")

    # --- quality checks on the data exactly as uploaded
    blanks = raw_df.apply(_blank_mask)
    missing_by_column = (
        pd.DataFrame({
            "Column": raw_df.columns,
            "Missing": blanks.sum().to_numpy(),
            "Missing %": (blanks.mean() * 100).round(2).to_numpy(),
        })
        .sort_values("Missing", ascending=False, kind="stable")
        .reset_index(drop=True)
    )
    duplicate_rows = int(raw_df.drop(columns=["Row ID"], errors="ignore").duplicated().sum())

    # --- coerce types; remember which rows are usable
    df = raw_df.copy()
    keep = pd.Series(True, index=df.index)
    invalid_dates: dict = {}
    invalid_numeric: dict = {}
    invalid_examples: dict = {}

    for col in DATE_COLUMNS:
        if col not in df.columns:
            continue
        parsed, bad = _coerce_dates(raw_df[col])
        df[col] = parsed
        invalid_dates[col] = int(bad.sum())
        invalid_examples[col] = _examples(raw_df[col], bad)
    keep &= df["Order Date"].notna()

    for col in NUMERIC_COLUMNS:
        num, bad = _coerce_numeric(raw_df[col])
        df[col] = num
        invalid_numeric[col] = int(bad.sum())
        invalid_examples[col] = _examples(raw_df[col], bad)
        keep &= num.notna()

    df = df[keep].copy()
    if len(df) and (df["Quantity"] % 1 == 0).all():
        df["Quantity"] = df["Quantity"].astype("int64")
    report = DataQualityReport(
        rows_before=rows_before, rows_after=len(df), duplicate_rows=duplicate_rows,
        missing_by_column=missing_by_column, invalid_dates=invalid_dates,
        invalid_numeric=invalid_numeric, invalid_examples=invalid_examples,
    )
    if df.empty:
        raise ValueError(
            f"None of the {rows_before:,} rows have a valid Order Date and numeric "
            "Sales, Profit, Quantity and Discount values."
        )

    # --- derived columns
    if "Ship Date" in df.columns:
        df["Ship Days"] = (df["Ship Date"] - df["Order Date"]).dt.days
    df["Year"] = df["Order Date"].dt.year
    df["Month"] = df["Order Date"].dt.to_period("M").dt.to_timestamp()
    df["Profit Margin %"] = (df["Profit"] / df["Sales"].where(df["Sales"] != 0) * 100).round(2)
    return df, report


def load_data(source, filename: str = "data.csv") -> pd.DataFrame:
    """Like load_data_with_report, but returns only the cleaned DataFrame."""
    return load_data_with_report(source, filename)[0]


def filter_by_date(df: pd.DataFrame, start, end) -> pd.DataFrame:
    """Keep orders from the start of `start` through the END of `end` (inclusive),
    so timestamps later on the end date are not dropped."""
    first = pd.Timestamp(start).normalize()
    day_after_last = pd.Timestamp(end).normalize() + pd.Timedelta(days=1)
    return df[(df["Order Date"] >= first) & (df["Order Date"] < day_after_last)]


def compute_kpis(df: pd.DataFrame) -> dict:
    sales = df["Sales"].sum()
    profit = df["Profit"].sum()
    return {
        "sales": sales,
        "profit": profit,
        "margin": (profit / sales * 100) if sales else 0.0,
        "orders": df["Order ID"].nunique(),
        "customers": df["Customer ID"].nunique() if "Customer ID" in df else 0,
        "avg_discount": df["Discount"].mean() * 100 if len(df) else 0.0,
    }


def group_summary(df: pd.DataFrame, by: str) -> pd.DataFrame:
    out = (
        df.groupby(by, observed=True)
        .agg(Sales=("Sales", "sum"), Profit=("Profit", "sum"),
             Orders=("Order ID", "nunique"), Quantity=("Quantity", "sum"),
             AvgDiscount=("Discount", "mean"))
        .reset_index()
    )
    out["Margin %"] = (out["Profit"] / out["Sales"] * 100).round(2)
    return out.sort_values("Sales", ascending=False)


def monthly_trend(df: pd.DataFrame) -> pd.DataFrame:
    return df.groupby("Month").agg(Sales=("Sales", "sum"), Profit=("Profit", "sum")).reset_index()


def discount_buckets(df: pd.DataFrame) -> pd.DataFrame:
    bins = [-0.001, 0, 0.1, 0.2, 0.3, 0.5, 1.0]
    labels = ["0%", "1-10%", "11-20%", "21-30%", "31-50%", "51%+"]
    tmp = df.assign(Bucket=pd.cut(df["Discount"], bins=bins, labels=labels))
    out = tmp.groupby("Bucket", observed=True).agg(
        Sales=("Sales", "sum"), Profit=("Profit", "sum"), Lines=("Sales", "size")
    ).reset_index()
    out["Margin %"] = (out["Profit"] / out["Sales"] * 100).round(2)
    return out


def _money(x: float) -> str:
    return f"${x:,.0f}"


def build_context(df: pd.DataFrame, top_n: int = 8) -> str:
    """Compact text summary of the (filtered) data. This is what the AI sees,
    instead of the raw rows: cheaper, faster and avoids sending customer records.
    Only aggregates by region, segment, category, state etc. are included. Customer
    names/IDs never are (only the overall customer count)."""
    if df.empty:
        return "The current filter selection contains no data."

    k = compute_kpis(df)
    lines = [
        f"Date range: {df['Order Date'].min():%Y-%m-%d} to {df['Order Date'].max():%Y-%m-%d}",
        f"Order lines: {len(df):,} | Orders: {k['orders']:,} | Customers: {k['customers']:,}",
        f"Total sales: {_money(k['sales'])} | Total profit: {_money(k['profit'])} "
        f"| Profit margin: {k['margin']:.1f}% | Avg discount: {k['avg_discount']:.1f}%",
    ]

    def block(title: str, frame: pd.DataFrame, cols: list[str]) -> None:
        lines.append(f"\n{title}:")
        lines.append(frame[cols].to_string(index=False, float_format=lambda v: f"{v:,.1f}"))

    for dim in ("Region", "Segment", "Category", "Year"):
        block(f"By {dim}", group_summary(df, dim).sort_values(dim),
              [dim, "Sales", "Profit", "Margin %", "Orders"])

    sub = group_summary(df, "Sub-Category")
    block("Sub-categories by profit (best)", sub.nlargest(top_n, "Profit"),
          ["Sub-Category", "Sales", "Profit", "Margin %"])
    block("Sub-categories by profit (worst)", sub.nsmallest(top_n, "Profit"),
          ["Sub-Category", "Sales", "Profit", "Margin %", "AvgDiscount"])

    state = group_summary(df, "State")
    block("Top states by sales", state.head(top_n), ["State", "Sales", "Profit", "Margin %"])
    block("Least profitable states", state.nsmallest(top_n, "Profit"),
          ["State", "Sales", "Profit", "Margin %"])

    block("Profitability by discount level", discount_buckets(df),
          ["Bucket", "Sales", "Profit", "Margin %", "Lines"])

    if "Ship Mode" in df:
        block("By ship mode", group_summary(df, "Ship Mode"),
              ["Ship Mode", "Sales", "Profit", "Margin %"])

    return "\n".join(lines)


def rule_based_insights(df: pd.DataFrame) -> list[str]:
    """Instant insights that need no API key (also shown alongside the AI analysis)."""
    if df.empty:
        return ["No data for the current filters."]

    out: list[str] = []
    k = compute_kpis(df)
    out.append(f"Overall margin is **{k['margin']:.1f}%** on **{_money(k['sales'])}** of sales.")

    for dim, label in (("Region", "region"), ("Category", "category"), ("Segment", "segment")):
        g = group_summary(df, dim)
        if len(g) > 1:
            best, worst = g.loc[g["Margin %"].idxmax()], g.loc[g["Margin %"].idxmin()]
            out.append(
                f"Best {label} by margin: **{best[dim]}** ({best['Margin %']:.1f}%). "
                f"Weakest: **{worst[dim]}** ({worst['Margin %']:.1f}%)."
            )

    sub = group_summary(df, "Sub-Category")
    losers = sub[sub["Profit"] < 0]
    if len(losers):
        names = ", ".join(losers.nsmallest(3, "Profit")["Sub-Category"])
        out.append(f"**{len(losers)} sub-categories lose money**, worst: {names} "
                   f"(combined loss {_money(-losers['Profit'].sum())}).")

    d = discount_buckets(df)
    heavy = d[d["Bucket"].isin(["31-50%", "51%+"])]
    if len(heavy) and heavy["Profit"].sum() < 0:
        out.append(f"Lines discounted **over 30%** lost {_money(-heavy['Profit'].sum())} in total. "
                   "Discount discipline is the fastest profit lever.")

    m = monthly_trend(df)
    if len(m) >= 2:
        peak = m.loc[m["Sales"].idxmax()]
        out.append(f"Peak sales month: **{peak['Month']:%b %Y}** ({_money(peak['Sales'])}).")

    state = group_summary(df, "State")
    neg = state[state["Profit"] < 0]
    if len(neg):
        out.append(f"**{len(neg)} states are unprofitable**; the largest loss is "
                   f"{neg.nsmallest(1, 'Profit').iloc[0]['State']}.")
    return out
