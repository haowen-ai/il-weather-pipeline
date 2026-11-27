-- Daily summaries and the views built on them (Technical Design, section 6,
-- "Marts").

-- One row per city and LOCAL calendar date (the city's timezone, e.g.
-- America/Chicago), not UTC. The transform recomputes a date from all of its
-- staging rows whenever new hours touch it.
CREATE TABLE mart.weather_daily (
    location_id            integer NOT NULL REFERENCES core.locations (location_id),
    local_date             date    NOT NULL,
    temp_min_c             numeric,
    temp_max_c             numeric,
    temp_mean_c            numeric,
    apparent_temp_mean_c   numeric,
    humidity_mean_pct      numeric,
    precipitation_sum_mm   numeric,
    rain_sum_mm            numeric,
    snowfall_sum_cm        numeric,
    wind_speed_mean_kmh    numeric,
    wind_speed_max_kmh     numeric,
    -- 24 on most days, 23 when clocks go forward, 25 when they go back.
    hours_expected         integer NOT NULL CHECK (hours_expected BETWEEN 23 AND 25),
    hours_present          integer NOT NULL CHECK (hours_present >= 0),
    provisional_hours      integer NOT NULL CHECK (provisional_hours >= 0),
    -- The analysis uses complete days only.
    is_complete            boolean GENERATED ALWAYS AS
                               (hours_present = hours_expected AND provisional_hours = 0) STORED,
    updated_at             timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (location_id, local_date),
    CHECK (hours_present <= hours_expected),
    CHECK (provisional_hours <= hours_present)
);

CREATE INDEX weather_daily_local_date_idx ON mart.weather_daily (local_date);


-- The views below read complete days only, and carry the city's name so the
-- dashboard and notebook need no join. "Baseline", not "climate normal":
-- 2021 to present is too short for a normal.

-- Mean and standard deviation of daily values per city and calendar month.
CREATE VIEW mart.monthly_baseline AS
SELECT
    d.location_id,
    l.name                                  AS city,
    extract(month FROM d.local_date)::int   AS month,
    count(*)                                AS days,
    min(d.local_date)                       AS first_date,
    max(d.local_date)                       AS last_date,
    avg(d.temp_mean_c)                      AS temp_mean_c,
    stddev_samp(d.temp_mean_c)              AS temp_mean_sd_c,
    avg(d.temp_min_c)                       AS temp_min_c,
    avg(d.temp_max_c)                       AS temp_max_c,
    avg(d.apparent_temp_mean_c)             AS apparent_temp_mean_c,
    avg(d.humidity_mean_pct)                AS humidity_mean_pct,
    avg(d.precipitation_sum_mm)             AS precipitation_daily_mean_mm,
    stddev_samp(d.precipitation_sum_mm)     AS precipitation_daily_sd_mm,
    avg(d.snowfall_sum_cm)                  AS snowfall_daily_mean_cm,
    avg(d.wind_speed_mean_kmh)              AS wind_speed_mean_kmh,
    stddev_samp(d.wind_speed_mean_kmh)      AS wind_speed_mean_sd_kmh
FROM mart.weather_daily d
JOIN core.locations l USING (location_id)
WHERE d.is_complete
GROUP BY d.location_id, l.name, extract(month FROM d.local_date);

-- Each complete day's mean temperature against its city's baseline for that
-- month. z_score is null when the month has fewer than two days or no spread.
CREATE VIEW mart.weather_daily_anomaly AS
SELECT
    d.location_id,
    b.city,
    d.local_date,
    d.temp_mean_c,
    b.temp_mean_c                                       AS baseline_temp_mean_c,
    d.temp_mean_c - b.temp_mean_c                       AS anomaly_c,
    (d.temp_mean_c - b.temp_mean_c) / nullif(b.temp_mean_sd_c, 0) AS z_score
FROM mart.weather_daily d
JOIN mart.monthly_baseline b
  ON b.location_id = d.location_id
 AND b.month = extract(month FROM d.local_date)::int
WHERE d.is_complete;

-- Monthly figures per city and year, for side-by-side comparison.
-- days_in_month lets the reader see how much of a month is complete.
CREATE VIEW mart.city_comparison_monthly AS
SELECT
    d.location_id,
    l.name                                  AS city,
    extract(year  FROM d.local_date)::int   AS year,
    extract(month FROM d.local_date)::int   AS month,
    count(*)                                AS complete_days,
    extract(day FROM (date_trunc('month', min(d.local_date)) + interval '1 month - 1 day'))::int
                                            AS days_in_month,
    avg(d.temp_mean_c)                      AS temp_mean_c,
    min(d.temp_min_c)                       AS temp_min_c,
    max(d.temp_max_c)                       AS temp_max_c,
    avg(d.apparent_temp_mean_c)             AS apparent_temp_mean_c,
    avg(d.humidity_mean_pct)                AS humidity_mean_pct,
    sum(d.precipitation_sum_mm)             AS precipitation_total_mm,
    sum(d.rain_sum_mm)                      AS rain_total_mm,
    sum(d.snowfall_sum_cm)                  AS snowfall_total_cm,
    avg(d.wind_speed_mean_kmh)              AS wind_speed_mean_kmh,
    max(d.wind_speed_max_kmh)               AS wind_speed_max_kmh,
    count(*) FILTER (WHERE d.precipitation_sum_mm >= 1)  AS wet_days
FROM mart.weather_daily d
JOIN core.locations l USING (location_id)
WHERE d.is_complete
GROUP BY d.location_id, l.name,
         extract(year FROM d.local_date), extract(month FROM d.local_date);
