-- Marks the household numbers, and the Farmer numbers the target already uses, TAKEN, so the
-- generator never gives them out.
-- Lock first: the generator skips locked rows, so it cannot issue one in between.
SELECT format('SELECT count(*) FROM (SELECT 1 FROM %I p JOIN fc_number n ON n.id_value = p.id_value AND n.id_type = %L FOR UPDATE OF p) l',
              'id_pool_' || t, t)
  FROM unnest(ARRAY['farmer', 'household']) t
\gexec
-- TAKEN already, with no record on the target that carries it
SELECT format($q$SELECT '@taken|' || count(*) FROM %I p JOIN fc_number n ON n.id_value = p.id_value AND n.id_type = %L
                  WHERE p.status = 'TAKEN' AND NOT n.have$q$, 'id_pool_' || t, t)
  FROM unnest(ARRAY['farmer', 'household']) t
\gexec
SELECT format($q$WITH added AS (
    INSERT INTO %1$I (id_value, status, issued_at) SELECT id_value, 'TAKEN', now() FROM fc_number WHERE id_type = %2$L
    ON CONFLICT (id_value) DO NOTHING RETURNING 1),
  updated AS (
    UPDATE %1$I p SET status = 'TAKEN', issued_at = now() FROM fc_number n
     WHERE n.id_type = %2$L AND p.id_value = n.id_value AND p.status = 'AVAILABLE' RETURNING 1)
  SELECT '@reserved|' || ((SELECT count(*) FROM added) + (SELECT count(*) FROM updated))$q$, 'id_pool_' || t, t)
  FROM unnest(ARRAY['farmer', 'household']) t
\gexec
SELECT format($q$SELECT '@stop|numbers that could not be marked TAKEN in %s: ' || count(*) FROM fc_number n
                  WHERE n.id_type = %L AND NOT EXISTS (SELECT 1 FROM %I p WHERE p.id_value = n.id_value AND p.status = 'TAKEN')
                 HAVING count(*) > 0$q$, 'id_pool_' || t, t, 'id_pool_' || t)
  FROM unnest(ARRAY['farmer', 'household']) t
\gexec
SELECT '@@ready';
