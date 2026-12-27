CREATE INDEX exchange_children ON order_line(shop,exchange_parent_id) WHERE exchange_parent_id IS NOT NULL;

CREATE TEMP TABLE exchange_members ON COMMIT DROP AS
WITH RECURSIVE tree AS (
    SELECT shop,line_id AS root,line_id,visit_id
    FROM order_line l WHERE exchange_parent_id IS NULL AND EXISTS (
        SELECT 1 FROM order_line c WHERE c.shop=l.shop AND c.exchange_parent_id=l.line_id
    )
    UNION ALL
    SELECT child.shop,t.root,child.line_id,child.visit_id
    FROM tree t JOIN order_line child ON child.shop=t.shop AND child.exchange_parent_id=t.line_id
)
SELECT shop,line_id,root,visit_id FROM tree;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1 FROM exchange_members GROUP BY shop,root HAVING count(DISTINCT visit_id)>1
    ) THEN
        RAISE EXCEPTION 'resolve conflicting exchange assignments before migration';
    END IF;
END $$;

UPDATE order_line l SET visit_id=chain.visit_id
FROM exchange_members m JOIN (
    SELECT shop,root,min(visit_id) AS visit_id FROM exchange_members GROUP BY shop,root
) chain USING(shop,root)
WHERE l.shop=m.shop AND l.line_id=m.line_id AND l.visit_id IS NULL AND chain.visit_id IS NOT NULL;
