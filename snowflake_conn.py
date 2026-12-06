"""Shared Snowflake connection settings for the loader and the Streamlit app.

Reads credentials from environment variables (or a .env file). Uses key-pair
auth when SNOWFLAKE_PRIVATE_KEY_PATH is set, and falls back to a password.
"""

import os
from pathlib import Path

import snowflake.connector
from dotenv import load_dotenv

load_dotenv(Path(__file__).resolve().parent / ".env")


def connection_params() -> dict:
    params = {
        "account": os.environ["SNOWFLAKE_ACCOUNT"],
        "user": os.environ["SNOWFLAKE_USER"],
        "role": os.getenv("SNOWFLAKE_ROLE", "CEREAL_ROLE"),
        "warehouse": os.getenv("SNOWFLAKE_WAREHOUSE", "CEREAL_WH"),
        "database": os.getenv("SNOWFLAKE_DATABASE", "CEREAL_DB"),
    }

    key_path = os.getenv("SNOWFLAKE_PRIVATE_KEY_PATH")
    if key_path:
        params["private_key_file"] = os.path.expanduser(key_path)
        if os.getenv("SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"):
            params["private_key_file_pwd"] = os.environ["SNOWFLAKE_PRIVATE_KEY_PASSPHRASE"]
    else:
        params["password"] = os.environ["SNOWFLAKE_PASSWORD"]

    return params


def get_connection(**overrides):
    return snowflake.connector.connect(**{**connection_params(), **overrides})
