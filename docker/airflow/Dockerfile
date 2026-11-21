# Airflow plus the weather_pipeline package.
#
# The package is installed in editable mode from /opt/project. Docker Compose
# mounts the repository at the same path, so code changes take effect without
# rebuilding. Rebuild only when pyproject.toml changes.
FROM apache/airflow:2.10.5-python3.11

ARG AIRFLOW_CONSTRAINTS=https://raw.githubusercontent.com/apache/airflow/constraints-2.10.5/constraints-3.11.txt

COPY --chown=airflow:0 pyproject.toml /opt/project/pyproject.toml
COPY --chown=airflow:0 src /opt/project/src

RUN pip install --no-cache-dir --constraint "${AIRFLOW_CONSTRAINTS}" \
        --editable "/opt/project[test]"
