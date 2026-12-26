CREATE TABLE storefront (
    shop text REFERENCES shop,
    origin text,
    PRIMARY KEY (shop, origin)
);

CREATE TABLE access_session (
    shop text,
    session_id text,
    origin text NOT NULL,
    owner_id text NOT NULL,
    role text NOT NULL,
    token_hash text NOT NULL,
    expires_at timestamptz NOT NULL DEFAULT now()+interval '15 minutes',
    minute timestamptz NOT NULL DEFAULT date_trunc('minute',now()),
    hits integer NOT NULL DEFAULT 0,
    PRIMARY KEY (shop, session_id),
    UNIQUE (shop, token_hash),
    FOREIGN KEY (shop, origin) REFERENCES storefront ON DELETE CASCADE
);

CREATE INDEX expiring_sessions ON access_session(shop,expires_at);

ALTER TABLE storefront ENABLE ROW LEVEL SECURITY;
ALTER TABLE access_session ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON storefront USING (shop=current_setting('app.shop',true));
CREATE POLICY tenant ON access_session USING (shop=current_setting('app.shop',true));
