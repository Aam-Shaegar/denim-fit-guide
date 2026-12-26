CREATE TABLE order_line (
    shop text REFERENCES shop,
    line_id text,
    sku text NOT NULL,
    decision_id text,
    exchange_parent_id text,
    visit_id text,
    PRIMARY KEY (shop,line_id),
    CHECK (exchange_parent_id IS DISTINCT FROM line_id),
    FOREIGN KEY (shop,decision_id) REFERENCES decision,
    FOREIGN KEY (shop,exchange_parent_id) REFERENCES order_line
);
CREATE TABLE order_event (
    shop text,
    event_id text,
    line_id text NOT NULL,
    kind text NOT NULL,
    occurred_at timestamptz NOT NULL,
    received_at timestamptz NOT NULL DEFAULT clock_timestamp(),
    schema_version smallint NOT NULL CHECK (schema_version=1),
    quantity integer NOT NULL CHECK (quantity>0),
    payload jsonb NOT NULL,
    PRIMARY KEY (shop,event_id),
    FOREIGN KEY (shop,line_id) REFERENCES order_line
);
CREATE INDEX events_by_time ON order_event(shop,received_at,occurred_at);
CREATE INDEX events_by_line ON order_event(shop,line_id,kind);
CREATE TABLE reconciliation (
    shop text REFERENCES shop,
    day date,
    expected integer CHECK (expected>=0),
    delivered integer NOT NULL,
    complete boolean NOT NULL,
    checked_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shop,day)
);
CREATE TABLE history_link (
    shop text,
    owner_id text NOT NULL,
    decision_id text,
    PRIMARY KEY (shop,decision_id),
    FOREIGN KEY (shop,decision_id) REFERENCES decision,
    FOREIGN KEY (shop,owner_id) REFERENCES profile ON DELETE CASCADE
);
DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['order_line','order_event','reconciliation','history_link']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY tenant ON %I USING (shop=current_setting(''app.shop'',true)) WITH CHECK (shop=current_setting(''app.shop'',true))',t);
    END LOOP;
END $$;
