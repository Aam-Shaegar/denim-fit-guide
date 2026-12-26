DO $$
DECLARE
    t text;
BEGIN
    FOREACH t IN ARRAY ARRAY['shop','catalog','variant','measurement','decision','replay','stock','job','issue']
    LOOP
        EXECUTE format('ALTER TABLE %I ENABLE ROW LEVEL SECURITY', t);
        EXECUTE format('CREATE POLICY tenant ON %I USING (shop=current_setting(''app.shop'',true)) WITH CHECK (shop=current_setting(''app.shop'',true))', t);
    END LOOP;
END $$;
