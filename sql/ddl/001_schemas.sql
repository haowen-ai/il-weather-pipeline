-- The five schemas of the pipeline database (Technical Design, section 6),
-- and read access for the dashboard and notebook role.

CREATE SCHEMA core;
CREATE SCHEMA raw;
CREATE SCHEMA staging;
CREATE SCHEMA mart;
CREATE SCHEMA ops;

-- weather_reader may read everything the dashboard shows. It gets no access to
-- raw, which holds the unprocessed API responses.
GRANT USAGE ON SCHEMA core, staging, mart, ops TO weather_reader;

-- Applies to tables and views that weather_app creates from here on, so later
-- schema files do not need their own GRANT statements.
ALTER DEFAULT PRIVILEGES FOR ROLE weather_app IN SCHEMA core, staging, mart, ops
    GRANT SELECT ON TABLES TO weather_reader;
