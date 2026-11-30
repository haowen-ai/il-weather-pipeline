"""Compute every number and chart series the deck shows, into data/findings.json.

Same rules as notebooks/eda.ipynb: complete local days only, local time
(America/Chicago), meteorological seasons, °F / mph / inches. Reads the
database as the read-only weather_reader role.

Run from the repository root:  python slides/make_data.py
"""

import json
import os
import warnings
from decimal import Decimal
from pathlib import Path

import numpy as np
import pandas as pd
import psycopg2
from dotenv import load_dotenv
from PIL import Image, ImageChops

# Snowfall is blank outside November-March, so some windows are empty.
warnings.filterwarnings("ignore", message="Mean of empty slice")
ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "slides" / "data" / "findings.json"
load_dotenv(ROOT / ".env")
conn = psycopg2.connect(host=os.getenv("WEATHER_DB_HOST", "localhost"),
                        port=int(os.getenv("POSTGRES_PORT") or 5432), dbname="weather",
                        user="weather_reader", password=os.environ["WEATHER_READER_PASSWORD"])
conn.set_session(readonly=True)


def query(sql):
    with conn.cursor() as cur:
        cur.execute(sql)
        df = pd.DataFrame(cur.fetchall(), columns=[c.name for c in cur.description])
    for col in df.columns:
        if len(df[col].dropna()) and isinstance(df[col].dropna().iloc[0], Decimal):
            df[col] = df[col].astype(float)
    return df


SEASON = {12: "Winter", 1: "Winter", 2: "Winter", 3: "Spring", 4: "Spring", 5: "Spring",
          6: "Summer", 7: "Summer", 8: "Summer", 9: "Fall", 10: "Fall", 11: "Fall"}
r1 = lambda x: round(float(x), 1)

cities = query("SELECT name AS city, latitude, longitude FROM core.locations ORDER BY latitude DESC")
north_to_south = cities.city.tolist()

daily = query("""
    SELECT l.name AS city, d.local_date, d.temp_mean_c, d.temp_min_c, d.temp_max_c,
           d.precipitation_sum_mm, d.snowfall_sum_cm, d.wind_speed_mean_kmh
    FROM mart.weather_daily d JOIN core.locations l USING (location_id)
    WHERE d.is_complete""")
daily["local_date"] = pd.to_datetime(daily.local_date)
daily["month"] = daily.local_date.dt.month
daily["temp_f"] = daily.temp_mean_c * 1.8 + 32

hourly = query("""
    SELECT l.name AS city, h.observed_at, h.observed_at AT TIME ZONE l.timezone AS local_time,
           h.temperature_c::float8 AS t, h.apparent_temperature_c::float8 AS a,
           h.snowfall_cm::float8 AS snow_cm, h.wind_speed_kmh::float8 AS w,
           h.precipitation_mm::float8 AS precip_mm
    FROM staging.weather_hourly h JOIN core.locations l USING (location_id)
    JOIN mart.weather_daily d ON d.location_id = h.location_id
     AND d.local_date = (h.observed_at AT TIME ZONE l.timezone)::date
    WHERE d.is_complete""")
hourly["hour"] = hourly.local_time.dt.hour
hourly["month"] = hourly.local_time.dt.month
hourly["year"] = hourly.local_time.dt.year
hourly["season"] = hourly.month.map(SEASON)

out = {"cities": [{"city": r.city, "lat": r.latitude, "lon": r.longitude} for r in cities.itertuples()]}

# ------------------------------------------------------------ data and pipeline facts
runs = query("""
    SELECT run_type, duration_s::float8 AS duration_s, started_at FROM ops.pipeline_runs
    WHERE status = 'success' ORDER BY started_at DESC""")
counts = query("""
    SELECT (SELECT count(*) FROM staging.weather_hourly) AS hours,
           (SELECT count(*) FROM mart.weather_daily) AS days,
           (SELECT count(*) FROM mart.weather_daily WHERE is_complete) AS complete_days,
           (SELECT pg_database_size('weather')) AS db_bytes""").iloc[0]
api = query("""
    SELECT r.run_type, sum(t.api_calls) AS calls FROM ops.task_metrics t
    JOIN ops.pipeline_runs r USING (dag_id, run_id) GROUP BY r.run_type""").set_index("run_type").calls
out["facts"] = {
    "hours": int(counts.hours), "days": int(counts.days), "complete_days": int(counts.complete_days),
    "db_mb": round(int(counts.db_bytes) / 1e6),
    "first_day": f"{daily.local_date.min():%d %b %Y}", "last_day": f"{daily.local_date.max():%d %b %Y}",
    "backfill_s": round(runs[runs.run_type == "backfill"].duration_s.iloc[0]),
    "scheduled_s": round(runs[runs.run_type == "scheduled"].duration_s.iloc[0]),
    "backfill_api_calls": int(api.get("backfill", 0)),
}

# ------------------------------------------------------------ Q1 north-south
temp = daily.pivot(index="local_date", columns="city", values="temp_f")
gap = (temp.Carbondale - temp.Rockford).dropna()
by_month = gap.groupby(gap.index.month).mean()
out["q1"] = {"months": [r1(v) for v in by_month],
             "winter": r1(gap[gap.index.month.isin([12, 1, 2])].mean()),
             "summer": r1(gap[gap.index.month.isin([6, 7, 8])].mean())}

# ------------------------------------------------------------ Q2 lakefront
t_h = hourly.pivot(index="observed_at", columns="city", values="t") * 1.8
when = hourly.drop_duplicates("observed_at").set_index("observed_at")[["hour", "season"]]
diff = t_h[["Chicago", "Evanston", "Moline"]].sub(t_h.Rockford, axis=0).join(when)
q2 = {}
for season, (lo, hi) in {"Summer": (12, 17), "Winter": (0, 5)}.items():
    prof = diff[diff.season == season].groupby("hour")[["Chicago", "Evanston", "Moline"]].mean()
    window = diff[(diff.season == season) & diff.hour.between(lo, hi)][["Chicago", "Evanston"]].mean()
    q2[season.lower()] = {c: [r1(v) for v in prof[c]] for c in prof.columns}
    q2[season.lower()]["window"] = {c: r1(v) for c, v in window.items()}
out["q2"] = q2

# ------------------------------------------------------------ Q3 wind, Q4 feels-like
wind = (hourly.groupby("city").w.mean() / 1.609344).sort_values(ascending=False)
out["q3"] = {"order": wind.index.tolist(), "mph": [r1(v) for v in wind],
             "mph_2dp": [round(float(v), 2) for v in wind]}
hourly["gap_f"] = (hourly.a - hourly.t) * 1.8
winter_gap = hourly[hourly.season == "Winter"].groupby("city").gap_f.mean()
summer_pm = hourly[(hourly.season == "Summer") & hourly.hour.between(12, 17)].groupby("city").gap_f.mean()
out["q4"] = {"winter_all": r1(winter_gap.mean()), "winter_city": winter_gap.idxmin(),
             "winter_city_value": r1(winter_gap.min()), "summer_city": summer_pm.idxmax(),
             "summer_city_value": r1(summer_pm.max())}

# ------------------------------------------------------------ Q5 snowfall per whole season
full = query("""SELECT city, year, month FROM mart.city_comparison_monthly
                WHERE complete_days = days_in_month""")
snow = hourly.merge(full, on=["city", "year", "month"])
snow["season_year"] = snow.year - (snow.month < 7)
months = snow.groupby(["city", "season_year"]).month.nunique()
whole = months[months == 12].index
per_season = (snow.groupby(["city", "season_year"]).snow_cm.sum() / 2.54).loc[whole]
avg = per_season.groupby("city").mean().reindex(north_to_south)
seasons = sorted({y for _, y in whole})
out["q5"] = {"order": north_to_south, "snow_in": [round(float(v), 2) for v in avg],
             "seasons": f"{seasons[0]}–{str(seasons[0] + 1)[2:]} to {seasons[-1]}–{str(seasons[-1] + 1)[2:]}", "n_seasons": len(seasons)}

# ------------------------------------------------------------ Q5 Evanston precipitation by month and hour
# Same rules as section 5b of the notebook: full calendar months for monthly totals, hours of
# complete days by local clock hour (the value at a time stamp is the hour before it).
mt = query("""SELECT city, year, month, precipitation_total_mm::float8 / 25.4 AS p
              FROM mart.city_comparison_monthly WHERE complete_days = days_in_month""")
p_month = mt.groupby(["city", "month"]).p.mean().unstack()
p_hour = (hourly.groupby(["city", "hour"]).precip_mm.mean() / 25.4).unstack()
WARM = list(range(3, 11))
half = mt.assign(warm=mt.month.isin(WARM)).groupby(["city", "year", "warm"]).p.mean().unstack()
wetter = (half[True] > half[False]).groupby("city").agg(["sum", "count"])
r_month, r_hour = p_month.T.corr()["Evanston"].drop("Evanston"), p_hour.T.corr()["Evanston"].drop("Evanston")
ev_m, ev_h = p_month.loc["Evanston"], p_hour.loc["Evanston"]
ev_days = daily[daily.city == "Evanston"].local_date
out["q5_evanston"] = {
    "months_in": [round(float(v), 2) for v in ev_m], "hours_in": [round(float(v), 4) for v in ev_h],
    "hour_mean_in": round(float(ev_h.mean()), 4),
    "warm_in": round(float(ev_m[WARM].mean()), 1), "cold_in": round(float(ev_m.drop(WARM).mean()), 1),
    "ratio": round(float(ev_m[WARM].mean() / ev_m.drop(WARM).mean()), 1),
    "warm_wetter_years": int(wetter.loc["Evanston", "sum"]), "years": int(wetter.loc["Evanston", "count"]),
    "first_day": f"{ev_days.min():%b %Y}", "last_day": f"{ev_days.max():%b %Y}",
    "top_hours": sorted(int(h) for h in ev_h.nlargest(2).index),
    "similar_months": [c for c in north_to_south if c in r_month.index and r_month[c] >= 0.8],
    "similar_hours": [c for c in north_to_south if c in r_hour.index and r_hour[c] >= 0.8],
    "warm_wetter_every_year": [c for c in north_to_south if c != "Evanston" and wetter.loc[c, "sum"] == wetter.loc[c, "count"]],
}

# ------------------------------------------------------------ Q6 widespread extremes
FEATURES = {"temp_f": "both", "range_f": "both", "precip_in": "high", "wind_mph": "high", "snow_in": "high"}
LABEL = {"temp_f": "Mean temperature", "range_f": "Daily range", "precip_in": "Precipitation",
         "wind_mph": "Mean wind", "snow_in": "Snowfall"}
d = daily.assign(range_f=(daily.temp_max_c - daily.temp_min_c) * 1.8,
                 precip_in=daily.precipitation_sum_mm / 25.4,
                 wind_mph=daily.wind_speed_mean_kmh / 1.609344,
                 snow_in=(daily.snowfall_sum_cm / 2.54).where(daily.month.isin([11, 12, 1, 2, 3])))
md = d.local_date.dt.strftime("%m-%d").replace("02-29", "02-28")
d["doy"] = pd.to_datetime("2021-" + md).dt.dayofyear
records = []
for city, g in d.groupby("city"):
    g = g.reset_index(drop=True)
    gapd = np.abs(g.doy.values[:, None] - g.doy.values[None, :])
    win = np.minimum(gapd, 365 - gapd) <= 15
    for col, sides in FEATURES.items():
        x = g[col].to_numpy(); valid = ~np.isnan(x); w = win & valid[None, :]
        above = (w & (x[None, :] >= x[:, None])).sum(1); below = (w & (x[None, :] <= x[:, None])).sum(1)
        high = above <= below if sides == "both" else np.ones(len(x), bool)
        usual = np.nanmean(np.where(w, x[None, :], np.nan), axis=1)
        rank = np.where(high, above, below)
        keep = valid & (rank == 1)
        for i in np.flatnonzero(keep):
            records.append((g.local_date[i], LABEL[col], "high" if high[i] else "low", city, x[i] - usual[i]))
rec = pd.DataFrame(records, columns=["date", "feature", "direction", "city", "departure"])
events = (rec.groupby(["date", "feature", "direction"]).agg(cities=("city", "size"), departure=("departure", "mean"))
          .reset_index().sort_values(["cities", "departure"], ascending=[False, True]))
out["q6"] = [{"date": f"{e.date:%d %b %Y}", "feature": e.feature, "direction": e.direction,
              "cities": int(e.cities), "departure": r1(e.departure)} for e in events.head(6).itertuples()]

# Each city's furthest-from-usual mean-temperature day among its rank-1 days (the notebook's
# per-city table), so one chart in one unit shows every city.
temp_rec = rec[rec.feature == "Mean temperature"].assign(size=lambda r: r.departure.abs())
top = temp_rec.sort_values("size", ascending=False).groupby("city").head(1).set_index("city").loc[north_to_south]
out["q6_city"] = [{"city": c, "date": f"{r.date:%d %b %Y}", "departure": r1(r.departure)} for c, r in top.iterrows()]

OUT.parent.mkdir(parents=True, exist_ok=True)
OUT.write_text(json.dumps(out, indent=1, default=float))
print(f"Wrote {OUT.relative_to(ROOT)}")

# ------------------------------------------------------------ diagrams: trim the white margin
for name in ["architecture", "dag"]:
    src = ROOT / "slides" / "assets" / f"{name}.svg.png"
    if src.exists():
        im = Image.open(src).convert("RGB")
        box = ImageChops.difference(im, Image.new("RGB", im.size, "white")).getbbox()
        pad = 20
        im.crop((max(box[0] - pad, 0), max(box[1] - pad, 0),
                 min(box[2] + pad, im.width), min(box[3] + pad, im.height))).save(
            ROOT / "slides" / "assets" / f"{name}.png")
        src.unlink()
        print(f"Trimmed {name}.png")
