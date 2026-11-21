#!/bin/bash
# Runs once, when the PostgreSQL data volume is first created.
#
# Creates the login roles and the databases. Tables are not created here: the
# schema-init service applies sql/ddl/ so that later schema files also reach
# databases that already exist.
set -euo pipefail

psql --set ON_ERROR_STOP=1 \
     --username "$POSTGRES_USER" --dbname postgres \
     --set airflow_pw="$AIRFLOW_DB_PASSWORD" \
     --set app_pw="$WEATHER_APP_PASSWORD" \
     --set reader_pw="$WEATHER_READER_PASSWORD" <<'SQL'
CREATE ROLE airflow        LOGIN PASSWORD :'airflow_pw';
CREATE ROLE weather_app    LOGIN PASSWORD :'app_pw';
CREATE ROLE weather_reader LOGIN PASSWORD :'reader_pw';

-- Airflow's own metadata.
CREATE DATABASE airflow OWNER airflow;

-- Pipeline data: live runs, sample-mode runs, and a scratch copy for tests.
CREATE DATABASE weather        OWNER weather_app;
CREATE DATABASE weather_sample OWNER weather_app;
CREATE DATABASE weather_test   OWNER weather_app;

REVOKE ALL ON DATABASE airflow, weather, weather_sample, weather_test FROM PUBLIC;
GRANT CONNECT ON DATABASE weather, weather_sample, weather_test TO weather_reader;
SQL
