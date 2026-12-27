ALTER TABLE shop ADD COLUMN guest_generation bigint NOT NULL DEFAULT 0;
ALTER TABLE embed_context ADD COLUMN generation bigint NOT NULL DEFAULT -1;

CREATE FUNCTION advance_guests() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.guest_generation = OLD.guest_generation + 1;
    RETURN NEW;
END $$;

CREATE TRIGGER changed_guest_access
BEFORE UPDATE OF active_version,enabled,suspended ON shop
FOR EACH ROW WHEN (
    OLD.active_version IS DISTINCT FROM NEW.active_version
    OR OLD.enabled IS DISTINCT FROM NEW.enabled
    OR OLD.suspended IS DISTINCT FROM NEW.suspended
)
EXECUTE FUNCTION advance_guests();
