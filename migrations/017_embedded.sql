CREATE TABLE embed_context (
    shop text,
    session_id text,
    style_id text NOT NULL,
    version text NOT NULL,
    published_at timestamptz NOT NULL,
    PRIMARY KEY (shop,session_id),
    FOREIGN KEY (shop,session_id) REFERENCES access_session ON DELETE CASCADE,
    FOREIGN KEY (shop,version) REFERENCES catalog
);
ALTER TABLE embed_context ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON embed_context USING (shop=current_setting('app.shop',true))
    WITH CHECK (shop=current_setting('app.shop',true));
