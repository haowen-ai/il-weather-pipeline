-- staging.weather_hourly -> mart.weather_daily
-- (Technical Design, section 6 "Marts" and section 8).
--
-- Reads pg_temp.affected_hours, filled by load_hourly.sql in the same
-- transaction. The last statement returns the counts.
--
-- A day is a LOCAL calendar date in the city's timezone. Every date touched by
-- a new or changed hour is recomputed from all of its staging rows, not just
-- the new ones. hours_expected is worked out per date, because a local day has
-- 23 hours when clocks go forward and 25 when they go back.

CREATE TEMP TABLE affected_days ON COMMIT DROP AS
SELECT DISTINCT
    a.location_id,
    (a.observed_at AT TIME ZONE l.timezone)::date AS local_date,
    l.timezone
FROM affected_hours a
JOIN core.locations l USING (location_id);

-- Each day's [start, end) in UTC, from local midnight to the next local midnight.
CREATE TEMP TABLE day_bounds ON COMMIT DROP AS
SELECT
    location_id,
    local_date,
    (local_date::timestamp       AT TIME ZONE timezone) AS day_start,
    ((local_date + 1)::timestamp AT TIME ZONE timezone) AS day_end
FROM affected_days;

DELETE FROM mart.weather_daily w
USING day_bounds b
WHERE w.location_id = b.location_id
  AND w.local_date  = b.local_date;

INSERT INTO mart.weather_daily (
    location_id, local_date,
    temp_min_c, temp_max_c, temp_mean_c, apparent_temp_mean_c,
    humidity_mean_pct, precipitation_sum_mm, rain_sum_mm, snowfall_sum_cm,
    wind_speed_mean_kmh, wind_speed_max_kmh,
    hours_expected, hours_present, provisional_hours, updated_at
)
SELECT
    b.location_id,
    b.local_date,
    min(h.temperature_c),
    max(h.temperature_c),
    avg(h.temperature_c),
    avg(h.apparent_temperature_c),
    avg(h.relative_humidity_pct),
    sum(h.precipitation_mm),
    sum(h.rain_mm),
    sum(h.snowfall_cm),
    avg(h.wind_speed_kmh),
    max(h.wind_speed_kmh),
    (extract(epoch FROM b.day_end - b.day_start) / 3600)::int,
    count(*),
    count(*) FILTER (WHERE h.is_provisional),
    now()
FROM day_bounds b
JOIN staging.weather_hourly h
  ON h.location_id = b.location_id
 AND h.observed_at >= b.day_start
 AND h.observed_at <  b.day_end
GROUP BY b.location_id, b.local_date, b.day_start, b.day_end;

SELECT (SELECT count(*) FROM affected_days) AS days_rebuilt;
