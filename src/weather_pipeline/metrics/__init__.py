"""Run and task metrics, written to the ``ops`` schema.

``store`` holds the SQL and knows nothing about Airflow.
``airflow_adapter`` reads Airflow's own records of a run and passes them on.
"""
