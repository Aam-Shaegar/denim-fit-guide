ALTER TABLE scoring_run ADD COLUMN proposed_status text
    CHECK (proposed_status IN ('compare','need_input','recommend','abstain'));
ALTER TABLE scoring_run ADD COLUMN proposed_sku text;
ALTER TABLE scoring_run ADD CHECK (
    (proposed_status IS NOT DISTINCT FROM 'recommend') = (proposed_sku IS NOT NULL)
);

ALTER TABLE training_input ADD COLUMN predicted_fit double precision
    CHECK (predicted_fit BETWEEN 0 AND 1);
ALTER TABLE training_input ADD COLUMN predicted_risk double precision
    CHECK (predicted_risk BETWEEN 0 AND 1);
ALTER TABLE training_input ADD CHECK ((predicted_fit IS NULL) = (predicted_risk IS NULL));
