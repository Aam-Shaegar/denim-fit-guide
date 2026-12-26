ALTER TABLE shop ADD COLUMN integration_enabled boolean NOT NULL DEFAULT true;
ALTER TABLE shop ADD COLUMN revision integer NOT NULL DEFAULT 1;
CREATE TABLE staff (
    shop text REFERENCES shop,
    owner_id text,
    role text NOT NULL CHECK (role IN ('support','technologist','manager','analyst','admin')),
    last_step bigint NOT NULL DEFAULT -1,
    PRIMARY KEY (shop,owner_id)
);
CREATE TABLE audit (
    shop text REFERENCES shop,
    id bigint GENERATED ALWAYS AS IDENTITY,
    occurred_at timestamptz NOT NULL DEFAULT now(),
    operator text NOT NULL,
    action text NOT NULL,
    target text NOT NULL,
    PRIMARY KEY (shop,id)
);
CREATE TABLE profile (
    shop text REFERENCES shop,
    owner_id text,
    consent_at timestamptz NOT NULL DEFAULT now(),
    history boolean NOT NULL,
    training boolean NOT NULL,
    deleted_at timestamptz,
    PRIMARY KEY (shop,owner_id),
    CHECK (deleted_at IS NULL OR (NOT history AND NOT training))
);
CREATE TABLE reference_item (
    shop text,
    owner_id text,
    id text,
    label text NOT NULL,
    waist_mm smallint NOT NULL CHECK (waist_mm BETWEEN 1 AND 2000),
    inseam_mm smallint NOT NULL CHECK (inseam_mm BETWEEN 1 AND 2000),
    hip_mm smallint CHECK (hip_mm BETWEEN 1 AND 2000),
    rise_mm smallint CHECK (rise_mm BETWEEN 1 AND 2000),
    cut text NOT NULL,
    stretch smallint CHECK (stretch BETWEEN 0 AND 100),
    revision integer NOT NULL DEFAULT 1,
    PRIMARY KEY (shop,owner_id,id),
    FOREIGN KEY (shop,owner_id) REFERENCES profile ON DELETE CASCADE
);
CREATE TABLE training_input (
    shop text,
    owner_id text,
    decision_id text,
    sku text,
    features jsonb NOT NULL,
    captured_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shop,decision_id,sku),
    FOREIGN KEY (shop,decision_id) REFERENCES decision,
    FOREIGN KEY (shop,owner_id) REFERENCES profile ON DELETE CASCADE
);
CREATE TABLE quarantine (
    shop text REFERENCES shop,
    batch text,
    since timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shop,batch)
);
ALTER TABLE issue ADD COLUMN checked_version text;
ALTER TABLE issue ADD FOREIGN KEY (shop, checked_version) REFERENCES catalog;
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['staff','audit','profile','reference_item','training_input','quarantine']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY tenant ON %I USING (shop=current_setting(''app.shop'',true)) WITH CHECK (shop=current_setting(''app.shop'',true))',t);
    END LOOP;
END $$;
