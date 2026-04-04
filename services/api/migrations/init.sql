-- init.sql — Run once on first container start
-- Requires timescaledb extension (timescale/timescaledb Docker image)

CREATE EXTENSION IF NOT EXISTS timescaledb;
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";

-- ─── Alerts ──────────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS alerts (
    id               UUID        NOT NULL DEFAULT uuid_generate_v4(),
    camera_id        TEXT        NOT NULL,
    camera_name      TEXT        NOT NULL,
    location         TEXT        NOT NULL,
    crime_type       TEXT        NOT NULL,
    severity         TEXT        NOT NULL,
    confidence       FLOAT       NOT NULL,
    timestamp        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    thumbnail_url    TEXT,
    clip_url         TEXT,
    pa_triggered     BOOLEAN     NOT NULL DEFAULT FALSE,
    related_cameras  JSONB       NOT NULL DEFAULT '[]',
    validated_by     TEXT,
    validated_at     TIMESTAMPTZ,
    validation_status TEXT       DEFAULT 'pending',   -- pending | confirmed | false_positive
    PRIMARY KEY (timestamp, id)
);

-- TimescaleDB hypertable for efficient time-range queries
SELECT create_hypertable('alerts', 'timestamp', if_not_exists => TRUE);

CREATE INDEX IF NOT EXISTS idx_alerts_camera    ON alerts (camera_id, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_severity  ON alerts (severity, timestamp DESC);
CREATE INDEX IF NOT EXISTS idx_alerts_crime     ON alerts (crime_type);
CREATE INDEX IF NOT EXISTS idx_alerts_validation ON alerts (validation_status);

-- ─── Camera metrics (time-series) ────────────────────────────────
CREATE TABLE IF NOT EXISTS camera_metrics (
    time        TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    camera_id   TEXT        NOT NULL,
    fps         FLOAT,
    latency_ms  FLOAT,
    status      TEXT
);

SELECT create_hypertable('camera_metrics', 'time', if_not_exists => TRUE);

CREATE INDEX IF NOT EXISTS idx_metrics_camera ON camera_metrics (camera_id, time DESC);

-- Retention policy: keep raw metrics for 30 days
SELECT add_retention_policy('camera_metrics', INTERVAL '30 days', if_not_exists => TRUE);

-- ─── Users / auth ─────────────────────────────────────────────────
CREATE TABLE IF NOT EXISTS users (
    id           UUID    PRIMARY KEY DEFAULT uuid_generate_v4(),
    username     TEXT    NOT NULL UNIQUE,
    password_hash TEXT   NOT NULL,
    role         TEXT    NOT NULL DEFAULT 'operator',  -- operator | supervisor | admin
    active       BOOLEAN NOT NULL DEFAULT TRUE,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

-- Default admin user (password: admin123 — CHANGE IN PRODUCTION)
INSERT INTO users (username, password_hash, role)
VALUES (
    'admin',
    '$2b$12$RV.rJEfV.cIm2oploYGnA.fguTHYv0AIaCHhHsHdPGJkAWn3On07C',
    'admin'
) ON CONFLICT (username) DO NOTHING;
