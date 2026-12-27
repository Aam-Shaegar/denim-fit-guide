CREATE TABLE showcase (
    shop text PRIMARY KEY REFERENCES shop,
    revision integer NOT NULL CHECK (revision>0),
    draft jsonb NOT NULL,
    live jsonb,
    previous jsonb,
    published_at timestamptz,
    visible boolean NOT NULL DEFAULT false,
    tested_version text,
    tested_style text,
    tested_skus text[] NOT NULL DEFAULT '{}',
    FOREIGN KEY (shop,tested_version) REFERENCES catalog,
    CHECK (NOT visible OR live IS NOT NULL),
    CHECK ((live IS NULL)=(published_at IS NULL)),
    CHECK ((tested_version IS NULL)=(tested_style IS NULL)),
    CHECK ((tested_version IS NULL)=(cardinality(tested_skus)=0))
);

ALTER TABLE showcase ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON showcase USING (shop=current_setting('app.shop',true))
    WITH CHECK (shop=current_setting('app.shop',true));
