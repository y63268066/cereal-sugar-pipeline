"""
Streamlit app: how much sugar is in US breakfast cereal?

Reads the dbt marts in CEREAL_DB.MARTS (plus stg_cereals for the product
table) from Snowflake. Run from the repo root:

    streamlit run streamlit_app/app.py
"""

import sys
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from snowflake_conn import get_connection  # noqa: E402

DB = "CEREAL_DB"
GRADE_COLORS = ["#038141", "#85BB2F", "#FECB02", "#EE8100", "#E63E11"]  # official Nutri-Score colors

st.set_page_config(page_title="Cereal Sugar Check", layout="wide")


@st.cache_resource
def connection():
    return get_connection()


@st.cache_data(ttl=600, show_spinner=False)
def run_query(sql: str) -> pd.DataFrame:
    cur = connection().cursor()
    try:
        cur.execute(sql)
        df = cur.fetch_pandas_all()
    finally:
        cur.close()
    df.columns = [c.lower() for c in df.columns]
    return df


def load_data():
    brands = run_query(f"select * from {DB}.marts.fct_brand_sugar")
    grades = run_query(f"select * from {DB}.marts.fct_sugar_by_grade order by nutriscore_grade")
    products = run_query(
        f"""
        select product_name, brand, nutriscore_grade, nova_group, sugar_100g, fiber_100g
        from {DB}.staging.stg_cereals
        """
    )
    last_load = run_query(
        f"select max(loaded_at) as loaded_at, max_by(rows_loaded, loaded_at) as rows_loaded from {DB}.raw.load_log"
    )
    return brands, grades, products, last_load


try:
    brands, grades, products, last_load = load_data()
except Exception as err:  # show a readable message instead of a stack trace in the demo
    st.error(f"Could not read from Snowflake: {err}")
    st.stop()

for df in (brands, grades, products):
    for col in df.columns:
        if col not in ("brand", "product_name", "nutriscore_grade", "most_common_grade"):
            df[col] = pd.to_numeric(df[col], errors="coerce")

# ---------------------------------------------------------------- header
st.title("How much sugar is in US breakfast cereal?")
st.caption(
    "Data: Open Food Facts API (breakfast cereals sold in the US) → Snowflake → dbt → Streamlit. "
    "Sugar is grams per 100 g, so products with different serving sizes compare fairly."
)

# ---------------------------------------------------------------- sidebar filters
st.sidebar.header("Filters")
max_count = int(brands["product_count"].max()) if not brands.empty else 3
min_products = st.sidebar.slider(
    "Minimum products per brand",
    min_value=3,
    max_value=max(3, min(20, max_count)),
    value=3,
    help="Brands with only a few products can swing to extremes. Raise this to compare bigger brands only.",
)
top_n = st.sidebar.slider("Brands to show at each end", 3, 15, 10)

in_view = brands[(brands["product_count"] >= min_products) & brands["avg_sugar_100g"].notna()]

# ---------------------------------------------------------------- KPI row
graded_total = int(grades["product_count"].sum())
nova_known = in_view["products_with_nova"].sum()
upf_share = in_view["ultra_processed_count"].sum() / nova_known if nova_known else float("nan")
weighted_sugar = (
    (in_view["avg_sugar_100g"] * in_view["products_with_sugar"]).sum() / in_view["products_with_sugar"].sum()
    if not in_view.empty
    else float("nan")
)

k1, k2, k3, k4 = st.columns(4)
k1.metric("Products analyzed", f"{len(products):,}")
k2.metric("Brands in view", f"{len(in_view)}")
k3.metric("Avg sugar (brands in view)", f"{weighted_sugar:.1f} g / 100 g")
k4.metric(
    "Ultra-processed (NOVA 4)",
    f"{upf_share:.0%}",
    help="Share of products with a known NOVA group that are group 4. Updates with the brand filter.",
)

# ---------------------------------------------------------------- 1. brand ranking
st.subheader("1. Which brands have the most and least sugar?")

view = st.radio("Show", ["Most sugar", "Least sugar", "Both ends"], horizontal=True, index=2)
ranked = in_view.sort_values("avg_sugar_100g", ascending=False)
if view == "Most sugar":
    chart_df = ranked.head(top_n)
elif view == "Least sugar":
    chart_df = ranked.tail(top_n)
else:
    chart_df = pd.concat([ranked.head(top_n), ranked.tail(top_n)]).drop_duplicates("brand")

overall_avg = products["sugar_100g"].mean()
bars = (
    alt.Chart(chart_df)
    .mark_bar()
    .encode(
        x=alt.X("avg_sugar_100g:Q", title="Average sugar (g per 100 g)"),
        y=alt.Y("brand:N", sort="-x", title=None),
        color=alt.condition(
            alt.datum.avg_sugar_100g > overall_avg, alt.value("#d1495b"), alt.value("#00798c")
        ),
        tooltip=[
            alt.Tooltip("brand:N", title="Brand"),
            alt.Tooltip("avg_sugar_100g:Q", title="Avg sugar (g)", format=".1f"),
            alt.Tooltip("median_sugar_100g:Q", title="Median sugar (g)", format=".1f"),
            alt.Tooltip("product_count:Q", title="Products"),
            alt.Tooltip("pct_ultra_processed:Q", title="Ultra-processed", format=".0%"),
        ],
    )
)
avg_rule = alt.Chart(pd.DataFrame({"x": [overall_avg]})).mark_rule(strokeDash=[4, 4]).encode(x="x:Q")
st.altair_chart((bars + avg_rule).properties(height=max(250, 24 * len(chart_df))), width="stretch")
st.caption(
    f"Dashed line = average across all products ({overall_avg:.1f} g). "
    "Red bars are above it, teal bars below. Hover a bar for details."
)

# ---------------------------------------------------------------- 2. Nutri-Score
st.subheader("2. Does a better Nutri-Score mean less sugar?")

MEASURES = {
    "avg_sugar_100g": "Average sugar (g / 100 g)",
    "median_sugar_100g": "Median sugar (g / 100 g)",
    "avg_fiber_100g": "Average fiber (g / 100 g)",
    "pct_ultra_processed": "Share ultra-processed",
}
metric_col = st.selectbox("Measure", list(MEASURES), format_func=MEASURES.get)
metric_label = MEASURES[metric_col]

left, right = st.columns([3, 2])
with left:
    grade_chart = (
        alt.Chart(grades)
        .mark_bar()
        .encode(
            x=alt.X("nutriscore_grade:N", title="Nutri-Score", sort=list("ABCDE")),
            y=alt.Y(
                f"{metric_col}:Q",
                title=metric_label,
                axis=alt.Axis(format=".0%") if metric_col == "pct_ultra_processed" else alt.Axis(),
            ),
            color=alt.Color(
                "nutriscore_grade:N",
                scale=alt.Scale(domain=list("ABCDE"), range=GRADE_COLORS),
                legend=None,
            ),
            tooltip=[
                alt.Tooltip("nutriscore_grade:N", title="Grade"),
                alt.Tooltip("product_count:Q", title="Products"),
                alt.Tooltip("avg_sugar_100g:Q", title="Avg sugar (g)", format=".1f"),
                alt.Tooltip("avg_fiber_100g:Q", title="Avg fiber (g)", format=".1f"),
                alt.Tooltip("pct_ultra_processed:Q", title="Ultra-processed", format=".0%"),
            ],
        )
        .properties(height=320)
    )
    st.altair_chart(grade_chart, width="stretch")

with right:
    a = grades.set_index("nutriscore_grade")
    if {"A", "E"}.issubset(a.index):
        st.markdown(
            f"""
- **A** cereals average **{a.loc['A', 'avg_sugar_100g']:.1f} g** of sugar per 100 g,
  **E** cereals **{a.loc['E', 'avg_sugar_100g']:.1f} g**.
- Sugar is not the whole score: fiber, salt, fat and calories count too.
  A-grade cereals average {a.loc['A', 'avg_fiber_100g']:.1f} g fiber vs {a.loc['E', 'avg_fiber_100g']:.1f} g for E.
- Even among A-grade cereals, {a.loc['A', 'pct_ultra_processed']:.0%} are ultra-processed.
  A good grade says little about processing.
"""
        )
    st.dataframe(
        grades[["nutriscore_grade", "product_count", "avg_sugar_100g", "pct_ultra_processed"]].rename(
            columns={
                "nutriscore_grade": "Grade",
                "product_count": "Products",
                "avg_sugar_100g": "Avg sugar (g)",
                "pct_ultra_processed": "Ultra-processed",
            }
        ),
        hide_index=True,
        width="stretch",
        column_config={"Ultra-processed": st.column_config.NumberColumn(format="percent")},
    )

# ---------------------------------------------------------------- 3. sugar vs processing
st.subheader("3. Is low sugar the same as less processed?")
scatter = (
    alt.Chart(in_view)
    .mark_circle(opacity=0.75, stroke="white", strokeWidth=0.5)
    .encode(
        x=alt.X("avg_sugar_100g:Q", title="Average sugar (g per 100 g)"),
        y=alt.Y("pct_ultra_processed:Q", title="Share ultra-processed", axis=alt.Axis(format=".0%")),
        size=alt.Size("product_count:Q", title="Products", scale=alt.Scale(range=[40, 900])),
        color=alt.value("#3d5a80"),
        tooltip=[
            alt.Tooltip("brand:N", title="Brand"),
            alt.Tooltip("avg_sugar_100g:Q", title="Avg sugar (g)", format=".1f"),
            alt.Tooltip("pct_ultra_processed:Q", title="Ultra-processed", format=".0%"),
            alt.Tooltip("product_count:Q", title="Products"),
            alt.Tooltip("most_common_grade:N", title="Most common grade"),
        ],
    )
    .properties(height=380)
    .interactive()
)
st.altair_chart(scatter, width="stretch")
st.caption(
    "Each bubble is a brand (size = number of products). Brands in the top-left are low in sugar "
    "but still mostly ultra-processed, usually because they swap sugar for sweeteners or protein isolates. "
    "Scroll to zoom, drag to pan."
)

# ---------------------------------------------------------------- 4. product lookup
st.subheader("4. Look up products")
c1, c2, c3 = st.columns([2, 2, 1])
picked = c1.multiselect("Brand", sorted(products["brand"].dropna().unique()))
sugar_range = c2.slider("Sugar (g per 100 g)", 0.0, 100.0, (0.0, 100.0), step=1.0)
ultra_only = c3.checkbox("Ultra-processed only")

lookup = products[products["sugar_100g"].between(*sugar_range)]
if picked:
    lookup = lookup[lookup["brand"].isin(picked)]
if ultra_only:
    lookup = lookup[lookup["nova_group"] == 4]

st.dataframe(
    lookup.sort_values("sugar_100g", ascending=False).rename(
        columns={
            "product_name": "Product",
            "brand": "Brand",
            "nutriscore_grade": "Nutri-Score",
            "nova_group": "NOVA",
            "sugar_100g": "Sugar (g/100 g)",
            "fiber_100g": "Fiber (g/100 g)",
        }
    ),
    hide_index=True,
    width="stretch",
    height=320,
)
st.caption(f"{len(lookup):,} products match.")

# ---------------------------------------------------------------- notes
with st.expander("About the data"):
    loaded = last_load["loaded_at"].iloc[0] if not last_load.empty else None
    rows = last_load["rows_loaded"].iloc[0] if not last_load.empty else None
    st.markdown(
        f"""
- **Last refreshed:** {pd.to_datetime(loaded).strftime('%Y-%m-%d %H:%M UTC') if pd.notna(loaded) else 'unknown'}
  ({int(rows) if pd.notna(rows) else '?'} products loaded). Airflow reruns the pipeline daily.
- Open Food Facts is filled in by volunteers. Some products have no sugar, Nutri-Score or NOVA value,
  and the products returned are the most-scanned US cereals, **not a random sample** of the cereal aisle.
- Missing sugar values are left blank, never filled with 0, so averages are not made to look healthier.
  {graded_total:,} products have a valid Nutri-Score (A-E).
- NOVA group 4 = ultra-processed food.
"""
    )
