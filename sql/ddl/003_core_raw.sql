-- Cities and raw API responses (Technical Design, section 6:
-- "core.locations" and "raw.api_responses").

-- One row per configured city. A city is geocoded once and never again, so
-- its coordinates cannot drift between runs. The grid cell is filled in from
-- the first archive response, which reports the model cell actually used.
CREATE TABLE core.locations (
    location_id    serial           PRIMARY KEY,
    name           text             NOT NULL,
    admin1         text             NOT NULL,
    country_code   text             NOT NULL,
    latitude       double precision NOT NULL CHECK (latitude  BETWEEN  -90 AND  90),
    longitude      double precision NOT NULL CHECK (longitude BETWEEN -180 AND 180),
    grid_latitude  double precision          CHECK (grid_latitude  BETWEEN  -90 AND  90),
    grid_longitude double precision          CHECK (grid_longitude BETWEEN -180 AND 180),
    elevation_m    double precision,
    -- IANA name, e.g. America/Chicago; used to assign hours to local dates.
    timezone       text             NOT NULL,
    geocoded_at    timestamptz      NOT NULL,
    UNIQUE (name, admin1, country_code),
    -- The grid cell is set as a pair or not at all.
    CHECK ((grid_latitude IS NULL) = (grid_longitude IS NULL))
);

-- One row per API response, stored exactly as received. Append-only:
-- fetching the same window again adds a row and never edits an old one.
CREATE TABLE raw.api_responses (
    response_id bigserial   PRIMARY KEY,
    source      text        NOT NULL CHECK (source IN ('geocoding', 'archive', 'forecast')),
    -- e.g. archive:Chicago,Illinois,US:2023-01-01:2023-12-31
    request_key text        NOT NULL,
    location_id integer     REFERENCES core.locations (location_id),
    request_url text        NOT NULL,
    payload     jsonb       NOT NULL,
    -- Drives the provisional/final rule and picks the winner per city-hour.
    fetched_at  timestamptz NOT NULL,
    run_id      text        NOT NULL,
    -- Geocoding responses belong to no city yet; the others always do.
    CHECK ((source = 'geocoding') = (location_id IS NULL))
);

-- The transform reads the archive and forecast responses of one run.
CREATE INDEX api_responses_run_idx ON raw.api_responses (run_id, source);

-- Looking up a city's responses in fetch order, newest first.
CREATE INDEX api_responses_location_fetched_idx
    ON raw.api_responses (location_id, fetched_at DESC);

-- raw stays off-limits to weather_reader (see 001_schemas.sql); core.locations
-- is covered by the default privileges granted there.
