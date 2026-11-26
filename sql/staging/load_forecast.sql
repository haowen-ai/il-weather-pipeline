-- raw.api_responses (forecast) -> staging.weather_forecast_hourly
-- (Technical Design, section 6 "staging.weather_forecast_hourly").
--
-- Parameter: %(run_id)s. The last statement returns the counts.
--
-- The table is replaced as a whole, and only when this run fetched a forecast
-- for every city in core.locations. Otherwise it is left as it was, so the
-- dashboard never shows a forecast with cities missing.

CREATE TEMP TABLE forecast_latest ON COMMIT DROP AS
SELECT DISTINCT ON (location_id) response_id, location_id, fetched_at, payload
FROM raw.api_responses
WHERE run_id = %(run_id)s
  AND source = 'forecast'
ORDER BY location_id, fetched_at DESC, response_id DESC;

CREATE TEMP TABLE forecast_ready ON COMMIT DROP AS
SELECT
    (SELECT count(*) FROM forecast_latest) > 0
    AND (SELECT count(*) FROM forecast_latest)
      = (SELECT count(*) FROM core.locations) AS ready;

DELETE FROM staging.weather_forecast_hourly
WHERE (SELECT ready FROM forecast_ready);

INSERT INTO staging.weather_forecast_hourly (
    location_id, valid_at,
    temperature_c, apparent_temperature_c, relative_humidity_pct,
    precipitation_mm, rain_mm, snowfall_cm, wind_speed_kmh, wind_direction_deg,
    issued_at, source_response_id, loaded_at
)
SELECT
    f.location_id,
    (t.ts::timestamp AT TIME ZONE 'UTC'),
    (h -> 'temperature_2m'       ->> k)::numeric,
    (h -> 'apparent_temperature' ->> k)::numeric,
    (h -> 'relative_humidity_2m' ->> k)::numeric,
    (h -> 'precipitation'        ->> k)::numeric,
    (h -> 'rain'                 ->> k)::numeric,
    (h -> 'snowfall'             ->> k)::numeric,
    (h -> 'wind_speed_10m'       ->> k)::numeric,
    (h -> 'wind_direction_10m'   ->> k)::numeric,
    f.fetched_at,
    f.response_id,
    now()
FROM forecast_latest f
CROSS JOIN LATERAL (SELECT f.payload -> 'hourly' AS h) p
CROSS JOIN LATERAL jsonb_array_elements_text(p.h -> 'time') WITH ORDINALITY AS t (ts, i)
CROSS JOIN LATERAL (SELECT (t.i - 1)::int AS k) kk
WHERE (SELECT ready FROM forecast_ready);

SELECT
    (SELECT count(*) FROM forecast_latest)                  AS cities_fetched,
    (SELECT ready FROM forecast_ready)                      AS replaced,
    (SELECT count(*) FROM staging.weather_forecast_hourly)  AS forecast_rows;
