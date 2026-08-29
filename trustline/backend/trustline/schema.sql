-- TRUSTLINE core DDL (project-build.md §4.1). This build's demo runs in-process
-- from recorded windows; this schema is what a persisted deployment would use.
CREATE EXTENSION IF NOT EXISTS postgis;

CREATE TABLE IF NOT EXISTS ais_message (
    id BIGSERIAL PRIMARY KEY,
    received_at TIMESTAMPTZ NOT NULL,
    reported_at TIMESTAMPTZ,
    mmsi INTEGER NOT NULL,
    msg_type SMALLINT NOT NULL,
    position GEOGRAPHY(POINT, 4326),
    sog_kn REAL, cog_deg REAL, heading_deg SMALLINT, rot REAL, nav_status SMALLINT,
    position_accuracy BOOLEAN,
    raw JSONB NOT NULL,
    source TEXT NOT NULL,
    ingest_batch UUID NOT NULL
);
CREATE INDEX IF NOT EXISTS ais_message_mmsi_time ON ais_message (mmsi, received_at DESC);
CREATE INDEX IF NOT EXISTS ais_message_gix ON ais_message USING GIST (position);

CREATE TABLE IF NOT EXISTS vessel_static (
    id BIGSERIAL PRIMARY KEY, mmsi INTEGER NOT NULL, observed_at TIMESTAMPTZ NOT NULL,
    imo INTEGER, call_sign TEXT, name TEXT, ship_type SMALLINT,
    dim_bow SMALLINT, dim_stern SMALLINT, dim_port SMALLINT, dim_starboard SMALLINT,
    destination TEXT, eta TEXT
);

CREATE TABLE IF NOT EXISTS ais_gap (
    id UUID PRIMARY KEY, mmsi INTEGER NOT NULL,
    gap_start TIMESTAMPTZ NOT NULL, gap_end TIMESTAMPTZ, duration_s INTEGER,
    last_position GEOGRAPHY(POINT, 4326), reappear_position GEOGRAPHY(POINT, 4326),
    implied_speed_kn REAL, classification TEXT NOT NULL, confidence REAL NOT NULL,
    rationale JSONB NOT NULL,
    CHECK (classification IN ('COVERAGE','SLOT_COLLISION','DEFENSIVE_SILENCE',
                              'STATIONARY_MOORED','TRANSMITTER_FAULT','UNEXPLAINED'))
);

-- SYNTHETIC for this build: reconstructed from published USPA notices.
CREATE TABLE IF NOT EXISTS transit_manifest (
    id UUID PRIMARY KEY, mmsi INTEGER NOT NULL, vessel_name TEXT,
    declared_from TIMESTAMPTZ NOT NULL, declared_until TIMESTAMPTZ NOT NULL,
    corridor_id TEXT NOT NULL, direction TEXT NOT NULL, port TEXT,
    provenance TEXT NOT NULL,
    CHECK (declared_until > declared_from)
);

CREATE TABLE IF NOT EXISTS integrity_verdict (
    id UUID PRIMARY KEY, mmsi INTEGER NOT NULL, computed_at TIMESTAMPTZ NOT NULL,
    verdict TEXT NOT NULL, posterior_db REAL NOT NULL, posterior_p REAL NOT NULL,
    observability TEXT NOT NULL, terms JSONB NOT NULL,
    weights_hash TEXT NOT NULL, code_version TEXT NOT NULL, inputs_digest TEXT NOT NULL,
    CHECK (verdict IN ('TRUSTED','ENV_DEGRADED','IDENTITY_ANOMALY','POSITION_FABRICATED','ABSTAIN'))
);

CREATE TABLE IF NOT EXISTS audit_log (
    id BIGSERIAL PRIMARY KEY, at TIMESTAMPTZ NOT NULL DEFAULT now(),
    actor TEXT NOT NULL, action TEXT NOT NULL, subject_mmsi INTEGER,
    detail JSONB NOT NULL, prev_hash TEXT NOT NULL, hash TEXT NOT NULL
);
