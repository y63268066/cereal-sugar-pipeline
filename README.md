# Cereal Sugar Check: an end-to-end data pipeline

MLDS 430 Data Warehousing final project, Fall 2026. Keyu (Ben) Yan.

Cereal boxes often look healthier than their labels turn out to be. This project pulls
about 500 breakfast cereals sold in the US from the Open Food Facts API, lands them in
Snowflake, models them with dbt, and serves a Streamlit app that answers three questions:

1. Which cereal brands have the most sugar per 100 g, and which have the least?
2. Does a better Nutri-Score actually mean less sugar?
3. How many cereals are ultra-processed (NOVA group 4)?

Airflow runs the whole pipeline once a day, so the app always shows a recent snapshot.

![Streamlit app](docs/dashboard.png)

## What I found (snapshot of Dec 2026)

- Sugar does follow the Nutri-Score. A-grade cereals average about 4 g of sugar per 100 g,
  E-grade cereals about 27 g.
- The grade isn't only about sugar, though. A-grade cereals also have more fiber, and fiber
  raises the score.
- Around 6 in 10 cereals are ultra-processed, and that includes about a quarter of A-grade cereals.
- Low sugar doesn't mean less processed. The two lowest-sugar brands (Catalina Crunch and
  Magic Spoon) are 100% ultra-processed because they replace sugar with sweeteners and
  protein isolates.

Numbers shift a little with each daily refresh because Open Food Facts is edited constantly.

## Architecture

```mermaid
flowchart LR
    A[Open Food Facts<br>search API] -->|extract_cereals.py<br>paged, rate-limited| B[data/raw/*.json]
    B -->|load_to_snowflake.py<br>PUT + COPY INTO| C[(Snowflake<br>RAW.CEREAL_PRODUCTS)]
    C -->|dbt| D[STAGING.STG_CEREALS]
    D --> E[MARTS.FCT_BRAND_SUGAR]
    D --> F[MARTS.FCT_SUGAR_BY_GRADE]
    E --> G[Streamlit app]
    F --> G
    D --> G
    H[Airflow DAG<br>daily] -.orchestrates.-> A
```

| Step | Tool | What happens |
|---|---|---|
| Extract | Python + `requests` | Calls `world.openfoodfacts.org/api/v2/search` filtered to the *breakfast-cereals* category and *United States*, 100 products per page, 5 pages. Sends a custom User-Agent, waits 7 s between calls (limit is 10/min), retries with exponential backoff on 429/5xx. Saves each page as JSON plus a manifest. |
| Load | `snowflake-connector-python` | Flattens the pages into one NDJSON file, `PUT`s it to an internal stage and `COPY`s it into `RAW.CEREAL_PRODUCTS` (one row per product, full record in a `VARIANT` column). The delete and the copy run in one transaction, so reruns never duplicate rows. Each run also writes a row to `RAW.LOAD_LOG`. |
| Transform | dbt | One staging view and two mart tables (below), a seed for brand cleanup, 24 tests, and docs for every model and column. |
| Serve | Streamlit + Altair | Four interactive components that read the marts directly from Snowflake. |
| Orchestrate | Airflow | `cereal_sugar_pipeline` DAG: extract → load → dbt source freshness → dbt build, daily at 09:00 UTC. |

## Repo layout

```
cereal-sugar-pipeline/
├── extract/extract_cereals.py      # API -> data/raw/page_NNN.json
├── load/load_to_snowflake.py       # data/raw -> RAW.CEREAL_PRODUCTS
├── snowflake_conn.py               # shared Snowflake connection (key pair or password)
├── snowflake/setup.sql             # warehouse, database, schemas, role, raw tables, stage
├── cereal_dbt/                     # dbt project
│   ├── models/staging/             # _sources.yml, stg_cereals.sql + .yml
│   ├── models/marts/               # fct_brand_sugar.sql, fct_sugar_by_grade.sql, _marts.yml
│   ├── seeds/brand_aliases.csv     # merges brand spellings
│   ├── tests/                      # singular test + generic value_between test
│   ├── macros/generate_schema_name.sql
│   ├── dbt_project.yml
│   └── profiles.yml                # reads credentials from env vars, safe to commit
├── streamlit_app/app.py
├── airflow/dags/cereal_pipeline_dag.py
├── docs/dashboard.png
├── requirements.txt                # pipeline env
├── requirements-airflow.txt        # separate Airflow env
└── .env.example
```

## Data source

[Open Food Facts](https://world.openfoodfacts.org) is a free, open database of packaged
foods maintained by volunteers. No API key is needed. I request only the fields the models
use: `code`, `product_name`, `brands`, `nutriscore_grade`, `nova_group`, `nutriments`,
`countries_tags`, `last_modified_t`. Results are sorted by number of scans, so the
snapshot leans toward cereals people actually buy.

## dbt models

| Model | Layer | Materialized | Grain | What it does |
|---|---|---|---|---|
| `stg_cereals` | staging | view | 1 row per barcode | Pulls sugar, fiber and calories per 100 g, Nutri-Score and NOVA group out of the nested JSON. Takes the first brand from the comma-separated list, maps it through the `brand_aliases` seed (e.g. *Nature's Path Organic* → *Nature's Path*, *Cheerios* → *General Mills*), otherwise trims and title-cases it. Keeps Nutri-Score only if it is A-E and NOVA only if it is 1-4. Drops duplicate barcodes, keeping the most recently edited record. |
| `fct_brand_sugar` | mart | table | 1 row per brand | Brands with at least 3 products (`var('min_products_per_brand')`): product count, products with a sugar value, average / median / min / max sugar, ultra-processed count and share, most common grade. |
| `fct_sugar_by_grade` | mart | table | 1 row per Nutri-Score grade | Product count, average and median sugar, average fiber, ultra-processed share for each grade A-E. |

Lineage: `source(raw.cereal_products)` + `seed(brand_aliases)` → `stg_cereals` → both marts.
Run `dbt docs generate && dbt docs serve` to see the graph.

**Missing values.** Missing or impossible sugar values (outside 0-100 g) stay null and are
never filled with 0, which would make averages look healthier than they are. Each mart
keeps `products_with_sugar` so you can see how many products an average is based on.

**Tests (24).**
- Source: `not_null` on `raw_json` and `loaded_at`, plus a freshness check on `loaded_at` (warn after 2 days, error after 7).
- `stg_cereals`: `unique` + `not_null` on `barcode`, `accepted_values` on Nutri-Score (A-E) and NOVA (1-4), sugar between 0 and 100.
- Marts: `unique` + `not_null` on the grouping column, `product_count` ≥ 1, averages between 0 and 100, shares between 0 and 1.
- Seed: `unique` + `not_null` on `raw_brand`.
- Singular test `assert_grade_totals_match_staging`: every graded product in staging is counted exactly once in `fct_sugar_by_grade`.
- `value_between` is a small generic test in `tests/generic/`, so the project needs no packages.

**Schemas.** `generate_schema_name` is overridden so models land in `CEREAL_DB.STAGING` and
`CEREAL_DB.MARTS` instead of dbt's default `MARTS_STAGING`.

## Streamlit app

| # | Component | Source | Interaction |
|---|---|---|---|
| KPIs | Products analyzed, brands in view, average sugar, % ultra-processed | marts + staging | Update with the sidebar filter |
| 1 | Brand ranking bar chart: highest and lowest average sugar, colored above/below the overall average | `fct_brand_sugar` | Sidebar slider for minimum products per brand, slider for how many brands, toggle most / least / both, tooltips |
| 2 | Nutri-Score chart with a short readout | `fct_sugar_by_grade` | Dropdown to switch between average sugar, median sugar, fiber and % ultra-processed |
| 3 | Sugar vs. ultra-processed scatter, one bubble per brand | `fct_brand_sugar` | Follows the sidebar filter, zoom / pan, tooltips |
| 4 | Product lookup table | `stg_cereals` | Brand multiselect, sugar range slider, ultra-processed checkbox |

An "About the data" section shows when the data was last refreshed (from `RAW.LOAD_LOG`)
and the caveats below.

## How to run it

Needs Python 3.10-3.12 (3.11 is safest for Airflow), a Snowflake account and git.
Airflow runs on macOS / Linux, or WSL on Windows.

### 1. Snowflake

1. Create a key pair (Snowflake no longer accepts plain passwords for most script logins):
   ```bash
   openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out ~/.ssh/snowflake/rsa_key.p8 -nocrypt
   openssl rsa -in ~/.ssh/snowflake/rsa_key.p8 -pubout -out ~/.ssh/snowflake/rsa_key.pub
   ```
2. Open `snowflake/setup.sql` in a Snowsight worksheet, replace `YOUR_USERNAME`, paste the
   public key into the `alter user` line, and run the whole script.

### 2. Python environment and credentials

```bash
git clone https://github.com/y63268066/cereal-sugar-pipeline.git
cd cereal-sugar-pipeline
python3 -m venv .venv
source .venv/bin/activate          # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env               # then fill in .env
```

### 3. Run the pipeline by hand

```bash
python extract/extract_cereals.py          # ~1 minute (rate limit)
python load/load_to_snowflake.py

cd cereal_dbt
set -a; source ../.env; set +a             # dbt reads credentials from env vars
dbt debug --profiles-dir .                 # connection check
dbt build --profiles-dir .                 # seed + run + test
dbt docs generate --profiles-dir . && dbt docs serve --profiles-dir .
cd ..
```

### 4. Start the app

```bash
streamlit run streamlit_app/app.py
```

### 5. Airflow (orchestration)

![Airflow DAG run](docs/airflow_dag.png)

Airflow goes in its own environment so it doesn't clash with dbt's dependencies. The DAG calls
the scripts and dbt from `.venv`.

```bash
python3 -m venv airflow_venv
source airflow_venv/bin/activate
pip install -r requirements-airflow.txt
export AIRFLOW_HOME="$PWD/airflow_home"
export AIRFLOW__CORE__DAGS_FOLDER="$PWD/airflow/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False
export OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES   # macOS only: stops tasks from crashing on fork
export NO_PROXY="*"                              # macOS only: same reason, for HTTP calls inside tasks
airflow standalone                         # prints the admin password, UI at http://localhost:8080
```

In the UI, unpause `cereal_sugar_pipeline` and trigger it. The four tasks run in order and the
DAG then reruns every day at 09:00 UTC. To test without the UI:
`airflow dags test cereal_sugar_pipeline`.

## Design choices

- **API over Fivetran.** I used Fivetran in an earlier assignment and wanted to write the
  extraction myself: paging, rate limiting, retries.
- **Raw JSON in a VARIANT column.** The load step doesn't need to know the schema. If I
  want another nutrient later, I only change the staging model.
- **Full refresh, not incremental.** 500 rows reload in seconds, and a full refresh means
  products that disappear from the API also disappear from the warehouse.
- **Streamlit over Tableau.** The whole app is code in this repo, versioned with the rest.
- **Two virtual environments.** Airflow and dbt pin conflicting versions of some packages,
  so the DAG shells out to `.venv` instead of importing dbt.

## Limitations

- Open Food Facts is crowd-sourced. Some products are missing sugar, Nutri-Score or NOVA
  values, and a few values are typos (anything above 100 g per 100 g is dropped).
- The products are the most-scanned US cereals, not a random sample, so results describe
  this set of products, not the whole cereal aisle.
- Brand cleanup uses a hand-made seed. New spellings that show up later fall back to
  title case until they're added to `brand_aliases.csv`.
- Each brand counts once per product, not by sales volume.

## Possible next steps

- Keep daily snapshots (dbt snapshot) to track reformulations over time.
- Compare cereals with another category, such as granola bars or yogurt.
- Deploy the app to Streamlit Community Cloud with a read-only Snowflake role.
