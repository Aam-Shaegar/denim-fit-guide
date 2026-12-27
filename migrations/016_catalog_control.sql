CREATE TABLE catalog_mapping (
    shop text PRIMARY KEY REFERENCES shop,
    mapping jsonb NOT NULL
);
ALTER TABLE catalog_mapping ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON catalog_mapping USING (shop=current_setting('app.shop',true))
    WITH CHECK (shop=current_setting('app.shop',true));

ALTER TABLE job ADD COLUMN replacement jsonb;
ALTER TABLE job ADD COLUMN stock_time timestamptz;
ALTER TABLE job ADD COLUMN stock_applied integer;
ALTER TABLE job ADD COLUMN stock_kept integer;
CREATE INDEX job_queue ON job(shop,kind,state,id);
CREATE INDEX catalog_time ON catalog(shop,created_at DESC);
