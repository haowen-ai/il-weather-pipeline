-- Typed hourly rows built from raw.api_responses (Technical Design, section 6:
-- "staging.weather_hourly" and "staging.weather_forecast_hourly").
--
-- Measures keep the API's units: °C, %, mm, cm (snowfall), km/h, degrees.
-- Measures carry no range checks on purpose: values that look wrong stay in
-- the table and are reported by the quality checks (section 8).

-- History: one row per city and UTC hour. The same city-hour arrives many
-- times (daily refresh, backfill); the transform keeps the value from the
-- newest response, ordered by (source_fetched_at, source_response_id).
CREATE TABLE staging.weather_hourly (
    location_id            integer     NOT NULL REFERENCES core.locations (location_id),
    observed_at            timestamptz NOT NULL,
    temperature_c          numeric,
    apparent_temperature_c numeric,
    relative_humidity_pct  numeric,
    precipitation_mm       numeric,
    rain_mm                numeric,
    snowfall_cm            numeric,
    wind_speed_kmh         numeric,
    wind_direction_deg     numeric,
    -- True while the hour is younger than archive.settle_hours at fetch time.
    is_provisional         boolean     NOT NULL,
    source_fetched_at      timestamptz NOT NULL,
    source_response_id     bigint      NOT NULL REFERENCES raw.api_responses (response_id),
    loaded_at              timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (location_id, observed_at),
    -- Open-Meteo hours fall on the hour.
    CHECK (observed_at = date_trunc('hour', observed_at)),
    -- A stored hour never lies in the future of the response it came from.
    CHECK (observed_at <= source_fetched_at)
);

-- The quality checks and the dashboard read one window across all cities.
CREATE INDEX weather_hourly_observed_at_idx ON staging.weather_hourly (observed_at);

-- Forecast: the next seven days, one row per city and UTC hour. Replaced as a
-- whole by each run once all ten cities' forecasts are present.
CREATE TABLE staging.weather_forecast_hourly (
    location_id            integer     NOT NULL REFERENCES core.locations (location_id),
    valid_at               timestamptz NOT NULL,
    temperature_c          numeric,
    apparent_temperature_c numeric,
    relative_humidity_pct  numeric,
    precipitation_mm       numeric,
    rain_mm                numeric,
    snowfall_cm            numeric,
    wind_speed_kmh         numeric,
    wind_direction_deg     numeric,
    -- When the forecast was fetched.
    issued_at              timestamptz NOT NULL,
    source_response_id     bigint      NOT NULL REFERENCES raw.api_responses (response_id),
    loaded_at              timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (location_id, valid_at),
    CHECK (valid_at = date_trunc('hour', valid_at))
);
