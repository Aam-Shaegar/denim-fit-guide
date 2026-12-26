CREATE TABLE rollout (
    shop text REFERENCES shop,
    version text,
    mode text NOT NULL CHECK (mode IN ('off','shadow','canary','live')),
    brands text[] NOT NULL,
    changed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shop,version)
);
CREATE UNIQUE INDEX one_serving_bundle ON rollout(shop) WHERE mode<>'off';
CREATE TABLE scoring_run (
    shop text,
    decision_id text,
    version text NOT NULL,
    mode text NOT NULL,
    latency_ms double precision NOT NULL,
    shown boolean NOT NULL,
    same_first boolean,
    failure text,
    PRIMARY KEY(shop,decision_id),
    FOREIGN KEY(shop,decision_id) REFERENCES decision ON DELETE CASCADE
);
ALTER TABLE rollout ENABLE ROW LEVEL SECURITY;
ALTER TABLE scoring_run ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON rollout USING (shop=current_setting('app.shop',true));
CREATE POLICY tenant ON scoring_run USING (shop=current_setting('app.shop',true));
