"""
Daily run of the whole cereal pipeline:

    extract_cereals -> load_to_snowflake -> dbt_source_freshness -> dbt_build

Each task shells out to the project's own virtual environment (.venv), so
Airflow and dbt can live in separate environments without package conflicts.
Snowflake credentials are read from the project's .env file by each script
and by dbt (exported in the bash command below).

Set CEREAL_PROJECT_DIR if the repo is not two folders above this file.
"""

import os
from datetime import datetime, timedelta
from pathlib import Path

from airflow import DAG

try:  # Airflow 3
    from airflow.providers.standard.operators.bash import BashOperator
except ImportError:  # Airflow 2
    from airflow.operators.bash import BashOperator

PROJECT_DIR = Path(os.getenv("CEREAL_PROJECT_DIR", Path(__file__).resolve().parents[2]))
VENV_BIN = PROJECT_DIR / ".venv" / "bin"
DBT_DIR = PROJECT_DIR / "cereal_dbt"

# Load .env into the shell, then cd into the project. Every task starts with this.
PREFIX = f"set -euo pipefail; cd '{PROJECT_DIR}'; set -a; source .env; set +a; "

default_args = {
    "owner": "keyu",
    "retries": 2,
    "retry_delay": timedelta(minutes=5),
}

with DAG(
    dag_id="cereal_sugar_pipeline",
    description="Open Food Facts cereals -> Snowflake -> dbt, refreshed daily",
    default_args=default_args,
    start_date=datetime(2026, 12, 1),
    schedule="0 9 * * *",  # 09:00 UTC every day
    catchup=False,
    max_active_runs=1,
    tags=["mlds430", "snowflake", "dbt"],
    doc_md=__doc__,
) as dag:

    extract = BashOperator(
        task_id="extract_cereals",
        bash_command=PREFIX + f"'{VENV_BIN}/python' extract/extract_cereals.py",
        execution_timeout=timedelta(minutes=30),
    )

    load = BashOperator(
        task_id="load_to_snowflake",
        bash_command=PREFIX + f"'{VENV_BIN}/python' load/load_to_snowflake.py",
        execution_timeout=timedelta(minutes=10),
    )

    freshness = BashOperator(
        task_id="dbt_source_freshness",
        bash_command=PREFIX + f"cd '{DBT_DIR}' && '{VENV_BIN}/dbt' source freshness --profiles-dir .",
    )

    build = BashOperator(
        task_id="dbt_build",
        # build = seed + run + test, in dependency order; a failing test stops downstream models
        bash_command=PREFIX + f"cd '{DBT_DIR}' && '{VENV_BIN}/dbt' build --profiles-dir .",
        execution_timeout=timedelta(minutes=20),
    )

    extract >> load >> freshness >> build
