ALTER TABLE access_session ADD COLUMN counted boolean NOT NULL DEFAULT false;
ALTER TABLE staff ADD COLUMN login_window timestamptz;
ALTER TABLE staff ADD COLUMN login_attempts integer NOT NULL DEFAULT 0;
ALTER TABLE decision ADD COLUMN expired boolean NOT NULL DEFAULT false;
ALTER TABLE job ADD COLUMN uploaded_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE job ADD COLUMN cleared_at timestamptz;

CREATE TABLE usage_day (
    shop text REFERENCES shop,
    day date,
    visits bigint NOT NULL DEFAULT 0,
    compared bigint NOT NULL DEFAULT 0,
    recommended bigint NOT NULL DEFAULT 0,
    abstained bigint NOT NULL DEFAULT 0,
    prompted bigint NOT NULL DEFAULT 0,
    PRIMARY KEY (shop,day)
);

ALTER TABLE usage_day ENABLE ROW LEVEL SECURITY;
CREATE POLICY tenant ON usage_day USING (shop=current_setting('app.shop',true));

CREATE FUNCTION count_decision() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO usage_day (shop,day,compared,recommended,abstained,prompted)
    VALUES(NEW.shop,(NEW.created_at AT TIME ZONE 'UTC')::date,
        (NEW.status='compare')::int,(NEW.status='recommend')::int,
        (NEW.status='abstain')::int,(NEW.status='need_input')::int)
    ON CONFLICT(shop,day) DO UPDATE SET
        compared=usage_day.compared+excluded.compared,
        recommended=usage_day.recommended+excluded.recommended,
        abstained=usage_day.abstained+excluded.abstained,
        prompted=usage_day.prompted+excluded.prompted;
    RETURN NEW;
END $$;
CREATE TRIGGER aggregate_decision AFTER INSERT ON decision FOR EACH ROW EXECUTE FUNCTION count_decision();
INSERT INTO usage_day(shop,day,compared,recommended,abstained,prompted)
SELECT shop,(created_at AT TIME ZONE 'UTC')::date,
    count(*) FILTER(WHERE status='compare'), count(*) FILTER(WHERE status='recommend'),
    count(*) FILTER(WHERE status='abstain'), count(*) FILTER(WHERE status='need_input')
FROM decision GROUP BY 1,2;

CREATE FUNCTION clear_session() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    DELETE FROM replay WHERE shop=OLD.shop AND session_id=OLD.session_id;
    RETURN OLD;
END $$;
CREATE TRIGGER replay_expiry AFTER DELETE ON access_session FOR EACH ROW EXECUTE FUNCTION clear_session();
CREATE INDEX scoring_version ON scoring_run(shop,version,mode);
CREATE INDEX events_by_kind ON order_event(shop,kind,occurred_at);
CREATE INDEX stock_by_style ON variant(shop,version,style_id);
CREATE INDEX expired_diagnostics ON decision(shop,created_at) WHERE NOT expired;
