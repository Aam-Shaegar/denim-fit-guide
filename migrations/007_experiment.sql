CREATE TABLE experiment (
    shop text REFERENCES shop,
    code text,
    salt text NOT NULL,
    state text NOT NULL CHECK(state IN ('running','closed','interrupted')),
    started timestamptz NOT NULL DEFAULT now(),
    stopped timestamptz,
    catalog_version text NOT NULL,
    policy_version text NOT NULL,
    model_version text,
    required_per_arm integer NOT NULL CHECK(required_per_arm>1),
    conversion_guard double precision NOT NULL CHECK(conversion_guard BETWEEN 0 AND 1),
    cost_kopecks integer NOT NULL CHECK(cost_kopecks>=0),
    PRIMARY KEY (shop,code),
    FOREIGN KEY (shop,catalog_version) REFERENCES catalog,
    FOREIGN KEY (shop,model_version) REFERENCES rollout
);

CREATE UNIQUE INDEX one_experiment ON experiment(shop) WHERE state='running';

CREATE TABLE assignment (
    shop text,
    code text,
    visitor_hash text,
    visit_id text NOT NULL,
    arm text NOT NULL CHECK(arm IN ('control','widget')),
    assigned_at timestamptz NOT NULL DEFAULT now(),
    opened_at timestamptz,
    PRIMARY KEY(shop,code,visitor_hash),
    UNIQUE(shop,visit_id),
    FOREIGN KEY (shop,code) REFERENCES experiment,
    CHECK (opened_at IS NULL OR arm='widget')
);
ALTER TABLE experiment ENABLE ROW LEVEL SECURITY;
ALTER TABLE assignment ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON experiment USING (shop=current_setting('app.shop',true));
CREATE POLICY tenant ON assignment USING (shop=current_setting('app.shop',true));

ALTER TABLE order_line ADD FOREIGN KEY (shop,visit_id) REFERENCES assignment(shop,visit_id) NOT VALID;
ALTER TABLE order_line ADD COLUMN catalog_version text;
ALTER TABLE order_line ADD FOREIGN KEY (shop,catalog_version) REFERENCES catalog;
CREATE INDEX order_visit ON order_line(shop,visit_id);
CREATE INDEX decision_time ON decision(shop,created_at);

CREATE FUNCTION protect_experiment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.active_version IS DISTINCT FROM NEW.active_version AND EXISTS (
        SELECT 1 FROM experiment WHERE shop=NEW.shop AND state='running') THEN
        RAISE EXCEPTION 'catalog frozen by experiment' USING ERRCODE='23514';
    END IF;
    IF NOT NEW.enabled AND OLD.enabled THEN
        UPDATE experiment SET state='interrupted',stopped=now() WHERE shop=NEW.shop AND state='running';
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER freeze_shop BEFORE UPDATE ON shop FOR EACH ROW EXECUTE FUNCTION protect_experiment();
