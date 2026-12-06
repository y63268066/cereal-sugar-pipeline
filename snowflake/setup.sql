-- One-time Snowflake setup for the cereal sugar project.
-- Run this in a Snowsight worksheet as ACCOUNTADMIN (or any role that can
-- create warehouses, databases and roles).

use role accountadmin;

-- Small warehouse that turns itself off after a minute of no queries.
create warehouse if not exists cereal_wh
    warehouse_size = 'XSMALL'
    auto_suspend = 60
    auto_resume = true
    initially_suspended = true;

create database if not exists cereal_db;
create schema if not exists cereal_db.raw;       -- landing zone for the Python loader
create schema if not exists cereal_db.staging;   -- dbt staging models (views)
create schema if not exists cereal_db.marts;     -- dbt mart models (tables)

-- Role used by the loader, dbt, Streamlit and Airflow.
create role if not exists cereal_role;
grant usage on warehouse cereal_wh to role cereal_role;
grant usage, create schema on database cereal_db to role cereal_role;
grant all on schema cereal_db.raw to role cereal_role;
grant all on schema cereal_db.staging to role cereal_role;
grant all on schema cereal_db.marts to role cereal_role;
grant all on future tables in schema cereal_db.raw to role cereal_role;
grant all on future tables in schema cereal_db.staging to role cereal_role;
grant all on future views in schema cereal_db.staging to role cereal_role;
grant all on future tables in schema cereal_db.marts to role cereal_role;
grant all on future views in schema cereal_db.marts to role cereal_role;

-- Replace YOUR_USERNAME with your Snowflake login name (top-left menu in Snowsight).
grant role cereal_role to user YOUR_USERNAME;

-- Key-pair login for scripts (Snowflake blocks plain passwords for most
-- programmatic logins now). Paste the public key body from rsa_key.pub,
-- without the BEGIN/END lines and without line breaks.
-- alter user YOUR_USERNAME set rsa_public_key = 'MIIBIjANBgkqh...';

use role cereal_role;
use warehouse cereal_wh;
use schema cereal_db.raw;

-- Raw products: one row per product, full API record kept as VARIANT.
create table if not exists cereal_products (
    raw_json     variant       not null,
    source_file  varchar,
    extracted_at timestamp_tz,
    loaded_at    timestamp_tz  not null default current_timestamp()
);

-- One row per pipeline run, so the app can show when the data was refreshed.
create table if not exists load_log (
    run_id        varchar       not null,
    extracted_at  timestamp_tz,
    loaded_at     timestamp_tz  not null default current_timestamp(),
    rows_loaded   number        not null
);

create file format if not exists ndjson_format
    type = json
    strip_outer_array = false;

create stage if not exists cereal_stage
    file_format = ndjson_format;

-- Quick checks after the first load:
-- select count(*) from cereal_db.raw.cereal_products;
-- select raw_json:product_name::string, raw_json:nutriments:sugars_100g::float
-- from cereal_db.raw.cereal_products limit 10;
