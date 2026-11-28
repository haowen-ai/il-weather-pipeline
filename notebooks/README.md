# Notebooks

`eda.ipynb` answers the six questions in section 6 of the
[Project Blueprint](../docs/PROJECT_BLUEPRINT.md), one chart each. It is
committed with its output, so you can read it on GitHub without running
anything.

## Running it

The notebook reads the `weather` database as the read-only `weather_reader`
role, using the password in `.env`. Start the stack and load history first
(see the main README), then start JupyterLab in its own container:

```
make notebook
```

and open http://localhost:8888/lab/tree/notebooks/eda.ipynb. To re-run every
cell and save the output in place:

```
make notebook-run
```

Without Docker, any Python 3.11 environment works too:

```
pip install -r notebooks/requirements.txt
jupyter lab notebooks/eda.ipynb
```

## What it uses

- Complete days only: `mart.weather_daily.is_complete`, or for hourly
  questions, hours whose local date is complete.
- Local time (America/Chicago) for hours of the day and seasons.
- Winter is December to February, summer June to August.
- Values are shown in °F, mph, and inches; the database stores °C, km/h,
  mm, and cm.
- The data is ECMWF IFS model output on a 9 km grid, not station readings.
