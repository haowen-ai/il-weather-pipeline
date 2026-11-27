-- raw.api_responses (archive) -> staging.weather_hourly
-- (Technical Design, section 6 "staging.weather_hourly" and section 8).
--
-- Parameters: %(run_id)s, %(settle_hours)s.
-- Runs inside the transform transaction, after which rebuild_daily.sql reads
-- pg_temp.affected_hours. The last statement returns the counts.
--
-- 1. Unnest the hourly arrays of this run's archive responses.
-- 2. Drop hours later than the fetch (not yet observed) and hours with every
--    measure null. Mark hours younger than settle_hours as provisional.
-- 3. Keep one candidate per city-hour: the newest (fetched_at, response_id).
--    A single INSERT ... ON CONFLICT fails if its input repeats a key.
-- 4. Upsert. A stored row is replaced only by a candidate whose
--    (source_fetched_at, source_response_id) is >= its own, so re-processing
--    an old response can never undo a newer value.

CREATE TEMP TABLE affected_hours (
    location_id integer     NOT NULL,
    observed_at timestamptz NOT NULL
) ON COMMIT DROP;

CREATE TEMP TABLE hourly_candidates ON COMMIT DROP AS
WITH unnested AS (
    SELECT
        r.response_id,
        r.location_id,
        r.fetched_at,
        -- The archive is requested with timezone=GMT, so times are UTC.
        (t.ts::timestamp AT TIME ZONE 'UTC') AS observed_at,
        h,
        (t.i - 1)::int                        AS k
    FROM raw.api_responses r
    CROSS JOIN LATERAL (SELECT r.payload -> 'hourly' AS h) p
    CROSS JOIN LATERAL jsonb_array_elements_text(p.h -> 'time')
                       WITH ORDINALITY AS t (ts, i)
    WHERE r.run_id = %(run_id)s
      AND r.source = 'archive'
),
typed AS (
    SELECT
        response_id,
        location_id,
        fetched_at,
        observed_at,
        (h -> 'temperature_2m'       ->> k)::numeric AS temperature_c,
        (h -> 'apparent_temperature' ->> k)::numeric AS apparent_temperature_c,
        (h -> 'relative_humidity_2m' ->> k)::numeric AS relative_humidity_pct,
        (h -> 'precipitation'        ->> k)::numeric AS precipitation_mm,
        (h -> 'rain'                 ->> k)::numeric AS rain_mm,
        (h -> 'snowfall'             ->> k)::numeric AS snowfall_cm,
        (h -> 'wind_speed_10m'       ->> k)::numeric AS wind_speed_kmh,
        (h -> 'wind_direction_10m'   ->> k)::numeric AS wind_direction_deg
    FROM unnested
)
SELECT
    *,
    observed_at > fetched_at - make_interval(hours => %(settle_hours)s) AS is_provisional
FROM typed;

CREATE TEMP TABLE hourly_winners ON COMMIT DROP AS
SELECT DISTINCT ON (location_id, observed_at) *
FROM hourly_candidates
WHERE observed_at <= fetched_at
  AND num_nonnulls(temperature_c, apparent_temperature_c, relative_humidity_pct,
                   precipitation_mm, rain_mm, snowfall_cm,
                   wind_speed_kmh, wind_direction_deg) > 0
ORDER BY location_id, observed_at, fetched_at DESC, response_id DESC;

WITH upserted AS (
    INSERT INTO staging.weather_hourly AS s (
        location_id, observed_at,
        temperature_c, apparent_temperature_c, relative_humidity_pct,
        precipitation_mm, rain_mm, snowfall_cm, wind_speed_kmh, wind_direction_deg,
        is_provisional, source_fetched_at, source_response_id, loaded_at
    )
    SELECT
        location_id, observed_at,
        temperature_c, apparent_temperature_c, relative_humidity_pct,
        precipitation_mm, rain_mm, snowfall_cm, wind_speed_kmh, wind_direction_deg,
        is_provisional, fetched_at, response_id, now()
    FROM hourly_winners
    ON CONFLICT (location_id, observed_at) DO UPDATE SET
        temperature_c          = EXCLUDED.temperature_c,
        apparent_temperature_c = EXCLUDED.apparent_temperature_c,
        relative_humidity_pct  = EXCLUDED.relative_humidity_pct,
        precipitation_mm       = EXCLUDED.precipitation_mm,
        rain_mm                = EXCLUDED.rain_mm,
        snowfall_cm            = EXCLUDED.snowfall_cm,
        wind_speed_kmh         = EXCLUDED.wind_speed_kmh,
        wind_direction_deg     = EXCLUDED.wind_direction_deg,
        is_provisional         = EXCLUDED.is_provisional,
        source_fetched_at      = EXCLUDED.source_fetched_at,
        source_response_id     = EXCLUDED.source_response_id,
        loaded_at              = EXCLUDED.loaded_at
    WHERE (EXCLUDED.source_fetched_at, EXCLUDED.source_response_id)
       >= (s.source_fetched_at, s.source_response_id)
    RETURNING s.location_id, s.observed_at
)
INSERT INTO affected_hours (location_id, observed_at)
SELECT location_id, observed_at FROM upserted;

SELECT
    (SELECT count(*) FROM hourly_candidates) AS hours_read,
    (SELECT count(*) FROM hourly_winners)    AS hours_kept,
    (SELECT count(*) FROM affected_hours)    AS hours_written;
