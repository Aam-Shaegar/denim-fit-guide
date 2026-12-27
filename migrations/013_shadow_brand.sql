ALTER TABLE scoring_run ADD COLUMN brand text;
CREATE INDEX shadow_brand ON scoring_run(shop,version,brand)
    WHERE mode='shadow' AND failure IS NULL;
