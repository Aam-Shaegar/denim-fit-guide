CREATE TABLE office_account (
    shop text,
    owner_id text,
    password_hash text,
    factor bytea,
    invitation_hash text,
    expires_at timestamptz,
    changed_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (shop, owner_id),
    UNIQUE (shop, invitation_hash),
    FOREIGN KEY (shop, owner_id) REFERENCES staff ON DELETE CASCADE,
    CHECK (
        (password_hash IS NOT NULL AND factor IS NOT NULL AND invitation_hash IS NULL AND expires_at IS NULL)
        OR (password_hash IS NULL AND factor IS NULL AND invitation_hash IS NOT NULL AND expires_at IS NOT NULL)
    )
);

ALTER TABLE office_account ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON office_account USING (shop=current_setting('app.shop',true))
    WITH CHECK (shop=current_setting('app.shop',true));
