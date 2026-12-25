-- TAKEN numbers that no record of the target holds: what earlier runs that saved nothing left, and
-- any the generator gave to something that never wrote it
SELECT '@unused|' || count(*) FROM id_pool_farmer p
 WHERE p.status = 'TAKEN' AND NOT EXISTS (SELECT 1 FROM fc_used u WHERE u.id_value = p.id_value);
-- New Farmer numbers, taken as the generator takes one: a free one, locked, then marked TAKEN.
-- A number another session holds is passed over.
WITH picked AS MATERIALIZED (
    SELECT p.id_value FROM id_pool_farmer p
     WHERE p.status = 'AVAILABLE' AND p.id_value ~ '^[0-9]{10}$'
       AND NOT EXISTS (SELECT 1 FROM fc_used u WHERE u.id_value = p.id_value)
     LIMIT :need FOR UPDATE OF p SKIP LOCKED),
taken AS (
    UPDATE id_pool_farmer p SET status = 'TAKEN', issued_at = now() FROM picked WHERE p.id_value = picked.id_value
    RETURNING p.id_value)
SELECT '@new|' || id_value FROM taken;
SELECT '@@ready';
-- load.sh sends the numbers to reserve after this.
CREATE TEMP TABLE fc_number (id_type text, id_value text, have boolean) ON COMMIT DROP;
COPY fc_number FROM STDIN;
