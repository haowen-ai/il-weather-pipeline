-- Run history: what each DAG run did and how long it took
-- (Technical Design, section 6, "ops schema").

-- One row per DAG run.
CREATE TABLE ops.pipeline_runs (
    dag_id       text        NOT NULL,
    run_id       text        NOT NULL,
    run_type     text        NOT NULL CHECK (run_type IN ('scheduled', 'backfill')),
    -- Null only when the run failed before its window could be worked out.
    window_start date,
    window_end   date,
    logical_date timestamptz,
    source_mode  text        NOT NULL CHECK (source_mode IN ('api', 'sample')),
    started_at   timestamptz NOT NULL,
    ended_at     timestamptz,
    duration_s   numeric(12, 3),
    status       text        NOT NULL DEFAULT 'running'
                             CHECK (status IN ('running', 'success', 'failed')),
    PRIMARY KEY (dag_id, run_id),
    CHECK (window_end >= window_start)
);

CREATE INDEX pipeline_runs_started_at_idx ON ops.pipeline_runs (started_at DESC);

-- One row per task instance. map_index is -1 for a task that is not mapped,
-- and 0..n-1 for the per-city copies of a mapped task.
CREATE TABLE ops.task_metrics (
    dag_id     text    NOT NULL,
    run_id     text    NOT NULL,
    task_id    text    NOT NULL,
    map_index  integer NOT NULL DEFAULT -1,
    try_number integer,
    state      text,
    started_at timestamptz,
    ended_at   timestamptz,
    duration_s numeric(12, 3),
    rows_in    bigint,
    rows_out   bigint,
    api_calls  integer,
    error      text,
    PRIMARY KEY (dag_id, run_id, task_id, map_index),
    FOREIGN KEY (dag_id, run_id)
        REFERENCES ops.pipeline_runs (dag_id, run_id) ON DELETE CASCADE
);

-- One row per quality check per run, whether it passed or not.
CREATE TABLE ops.dq_results (
    run_id         text        NOT NULL,
    check_name     text        NOT NULL,
    severity       text        NOT NULL CHECK (severity IN ('blocking', 'warning')),
    passed         boolean     NOT NULL,
    observed_value numeric,
    threshold      numeric,
    details        jsonb,
    checked_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, check_name)
);
