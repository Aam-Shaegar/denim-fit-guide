CREATE TABLE shop (
    shop text PRIMARY KEY CHECK (shop ~ '^[A-Za-z0-9_-]{1,60}$'),
    active_version text,
    next_version integer NOT NULL DEFAULT 1,
    enabled boolean NOT NULL DEFAULT true,
    retention_days integer NOT NULL DEFAULT 30 CHECK (retention_days BETWEEN 1 AND 365)
);

CREATE TABLE catalog (
    shop text REFERENCES shop,
    version text,
    created_at timestamptz NOT NULL DEFAULT now(),
    digest text NOT NULL,
    PRIMARY KEY (shop, version),
    UNIQUE (shop, digest)
);

ALTER TABLE shop ADD FOREIGN KEY (shop, active_version) REFERENCES catalog;

CREATE TABLE variant (
    shop text,
    version text,
    sku text,
    style_id text NOT NULL,
    color text NOT NULL,
    batch text NOT NULL,
    size text NOT NULL,
    brand text NOT NULL,
    scale text NOT NULL,
    region text NOT NULL,
    cut text NOT NULL,
    stretch smallint CHECK (stretch BETWEEN 0 AND 100),
    valid_from date NOT NULL,
    valid_until date NOT NULL CHECK (valid_until > valid_from),
    PRIMARY KEY (shop, version, sku),
    UNIQUE (shop, version, style_id, color, batch, size),
    FOREIGN KEY (shop, version) REFERENCES catalog
);

CREATE TABLE measurement (
    shop text,
    version text,
    sku text,
    zone text CHECK (zone IN ('waist','inseam','hip','rise')),
    mm smallint NOT NULL CHECK (mm BETWEEN 1 AND 2000),
    tolerance smallint NOT NULL CHECK (tolerance BETWEEN 0 AND 50),
    method text NOT NULL CHECK (method IN ('flat_v1','body','guide')),
    source text NOT NULL,
    PRIMARY KEY (shop, version, sku, zone),
    FOREIGN KEY (shop, version, sku) REFERENCES variant
);

CREATE TABLE stock (
    shop text REFERENCES shop,
    sku text,
    quantity integer NOT NULL CHECK (quantity >= 0),
    observed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shop, sku)
);

CREATE TABLE replay (
    shop text REFERENCES shop,
    session_id text,
    request_key text,
    fingerprint text NOT NULL,
    state text NOT NULL DEFAULT 'processing' CHECK (state IN ('processing','done')),
    answer jsonb,
    expires_at timestamptz NOT NULL DEFAULT now() + interval '15 minutes',
    PRIMARY KEY (shop, session_id, request_key),
    CHECK ((state = 'done') = (answer IS NOT NULL))
);

CREATE INDEX expiring_answers ON replay(expires_at);

CREATE TABLE decision (
    shop text REFERENCES shop,
    decision_id text,
    catalog_version text,
    policy_version text NOT NULL,
    model_version text,
    status text NOT NULL,
    reason text,
    fallback text,
    method text NOT NULL,
    sources text[] NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shop, decision_id),
    FOREIGN KEY (shop, catalog_version) REFERENCES catalog
);

CREATE TABLE job (
    shop text REFERENCES shop,
    id bigint GENERATED ALWAYS AS IDENTITY,
    kind text NOT NULL,
    dedup text NOT NULL,
    object_key text NOT NULL,
    state text NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','running','done','failed')),
    attempts integer NOT NULL DEFAULT 0,
    ready_at timestamptz NOT NULL DEFAULT now(),
    created_at timestamptz NOT NULL DEFAULT now(),
    result text,
    PRIMARY KEY (shop, id),
    UNIQUE (shop, kind, dedup)
);

CREATE INDEX pending ON job(shop, ready_at) WHERE state IN ('pending','running');

CREATE TABLE issue (
    shop text REFERENCES shop,
    id bigint GENERATED ALWAYS AS IDENTITY,
    job_id bigint,
    row_number integer,
    batch text,
    problem text NOT NULL,
    resolved_at timestamptz,
    PRIMARY KEY (shop, id),
    FOREIGN KEY (shop, job_id) REFERENCES job,
    UNIQUE (shop, job_id, row_number)
);
