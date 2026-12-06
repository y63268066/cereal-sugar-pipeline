# Cereal Sugar Check

Pulls about 500 US breakfast cereals from the Open Food Facts API, loads them into Snowflake,
models them with dbt and shows the results in Streamlit. Airflow runs it daily.

**Findings**
- Better Nutri-Score, less sugar: A-grade cereals average about 4 g per 100 g, E-grade about 27 g.
- About 6 in 10 cereals are ultra-processed (NOVA 4), including a quarter of A-grade ones.
- The lowest-sugar brands (Catalina Crunch, Magic Spoon) are 100% ultra-processed.

## Pipeline

```mermaid
flowchart LR
    A[Open Food Facts API] --> B[Python extract]
    B --> C[(Snowflake RAW)]
    C --> D[dbt: stg_cereals]
    D --> E[fct_brand_sugar]
    D --> F[fct_sugar_by_grade]
    E --> G[Streamlit]
    F --> G
```

| Part | File | What it does |
|---|---|---|
| Extract | `extract/extract_cereals.py` | 5 pages x 100 products, rate-limited, retries on 503 |
| Load | `load/load_to_snowflake.py` | Stage + COPY INTO a VARIANT column, one transaction, logged per run |
| Transform | `cereal_dbt/` | 1 staging view, 2 marts, 1 seed, 24 tests |
| App | `streamlit_app/app.py` | Brand ranking, Nutri-Score chart, sugar vs. processing scatter, product lookup |
| Orchestration | `airflow/dags/cereal_pipeline_dag.py` | extract → load → freshness → dbt build, daily, 2 retries |

## Repo layout

```
cereal-sugar-pipeline/
├── extract/extract_cereals.py           # API -> data/raw/*.json
├── load/load_to_snowflake.py            # data/raw -> Snowflake RAW
├── snowflake_conn.py                    # shared Snowflake connection
├── snowflake/setup.sql                  # warehouse, database, schemas, role, raw tables
├── cereal_dbt/
│   ├── models/staging/                  # stg_cereals + source definitions
│   ├── models/marts/                    # fct_brand_sugar, fct_sugar_by_grade
│   ├── seeds/brand_aliases.csv          # brand name cleanup
│   ├── tests/                           # custom tests
│   ├── dbt_project.yml
│   └── profiles.yml                     # reads credentials from .env
├── streamlit_app/app.py
├── airflow/dags/cereal_pipeline_dag.py
├── docs/                                # screenshots
├── requirements.txt
├── requirements-airflow.txt
└── .env.example
```

## Screenshots

Streamlit app

![Streamlit app](docs/dashboard.png)

Airflow DAG run

![Airflow DAG run](docs/airflow_dag.png)

## Run it

Needs Python 3.10+ and a Snowflake account. Commands are for macOS / Linux.

**1. Snowflake (once)**
```bash
mkdir -p ~/.ssh/snowflake
openssl genrsa 2048 | openssl pkcs8 -topk8 -inform PEM -out ~/.ssh/snowflake/rsa_key.p8 -nocrypt
openssl rsa -in ~/.ssh/snowflake/rsa_key.p8 -pubout -out ~/.ssh/snowflake/rsa_key.pub
grep -v "PUBLIC KEY" ~/.ssh/snowflake/rsa_key.pub | tr -d '\n'   # copy this output
```
Open `snowflake/setup.sql` in a Snowsight worksheet, replace `YOUR_USERNAME` in the `grant role` and `alter user` lines,
uncomment the `alter user` line, paste the key between the quotes, and Run All.

**2. Install**
```bash
git clone https://github.com/y63268066/cereal-sugar-pipeline.git
cd cereal-sugar-pipeline
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env    # fill in SNOWFLAKE_ACCOUNT, SNOWFLAKE_USER, SNOWFLAKE_PRIVATE_KEY_PATH
```

**3. Run the pipeline**
```bash
python extract/extract_cereals.py
python load/load_to_snowflake.py
cd cereal_dbt && set -a && source ../.env && set +a && dbt build --profiles-dir . && cd ..
streamlit run streamlit_app/app.py
```

**4. Airflow (optional, separate env)**
```bash
python3 -m venv airflow_venv && source airflow_venv/bin/activate
pip install -r requirements-airflow.txt
export AIRFLOW_HOME="$PWD/airflow_home" AIRFLOW__CORE__DAGS_FOLDER="$PWD/airflow/dags"
export AIRFLOW__CORE__LOAD_EXAMPLES=False OBJC_DISABLE_INITIALIZE_FORK_SAFETY=YES NO_PROXY="*"
airflow standalone      # open localhost:8080, unpause cereal_sugar_pipeline
```

## Notes

- Open Food Facts is crowd-sourced and often returns 503. The extract retries on its own.
- Missing sugar values stay null, never 0, so averages aren't flattered.
- Products are the most-scanned US cereals, not a random sample.
