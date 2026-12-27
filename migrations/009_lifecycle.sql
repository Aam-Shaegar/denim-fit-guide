ALTER TABLE shop ADD COLUMN suspended boolean NOT NULL DEFAULT false;
ALTER TABLE shop ADD CHECK (NOT suspended OR (NOT enabled AND NOT integration_enabled));
