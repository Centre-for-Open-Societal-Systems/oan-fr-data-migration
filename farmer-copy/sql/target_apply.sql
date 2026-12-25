-- Writes the new rows and checks the result, still in the same uncommitted transaction.

-- Every row the target had in the copied tables, before writing
CREATE TEMP TABLE fc_older (at text, tbl text, h text) ON COMMIT DROP;
SELECT format($q$INSERT INTO fc_older SELECT 'before', %L, md5(coalesce(string_agg(md5(to_jsonb(t)::text), '' ORDER BY t.%I::text COLLATE "C"), ''))
                  FROM %I t WHERE t.%I::text NOT IN (SELECT key FROM fc_row WHERE tbl = %L AND state = 'new')$q$,
              tbl, pk, tbl, pk, tbl)
  FROM fc_plan
\gexec

-- Only rows that are not there yet
SELECT format('INSERT INTO %I (%s) SELECT %s FROM fc_row f, LATERAL jsonb_populate_record(NULL::%I, f.row) x WHERE f.tbl = %L AND f.state = %L',
              p.tbl, string_agg(quote_ident(t.col), ', ' ORDER BY t.col), string_agg('x.' || quote_ident(t.col), ', ' ORDER BY t.col),
              p.tbl, p.tbl, 'new')
  FROM fc_plan p
  JOIN fc_tcol t ON t.tbl = p.tbl
  JOIN fc_col c ON c.tbl = t.tbl AND c.col = t.col
 WHERE EXISTS (SELECT 1 FROM fc_row r WHERE r.tbl = p.tbl AND r.state = 'new')
 GROUP BY p.tbl, p.ord ORDER BY p.ord
\gexec

-- Completion scores: the registry computes them only for a record that is queued
CREATE TEMP TABLE fc_queued (n bigint) ON COMMIT DROP;
\if :queue_scores
WITH q AS (
    INSERT INTO g2p_completion_score_computation_queue
           (queue_id, register_id, internal_record_id, section_id, compute_status, compute_number_of_attempts)
    SELECT gen_random_uuid()::text, d.register_id, f.id, s.section_id, 'PENDING', 0
      FROM fc_row f
      JOIN g2p_register_definitions d ON d.completion_score_required
       AND d.register_mnemonic = CASE f.tbl WHEN 'g2p_register_farmers' THEN 'Farmer' WHEN 'g2p_register_households' THEN 'Household' END
      JOIN g2p_register_sections s ON s.register_id = d.register_id AND (s.section_register_id = d.register_id OR s.is_list)
     WHERE f.state = 'new'
    RETURNING 1)
INSERT INTO fc_queued SELECT count(*) FROM q;
\endif

-- Same count and same content per table on both sides
SELECT format($q$INSERT INTO fc_stop
    SELECT 'check failed, rows differ from the source after writing: ' || %L
      FROM (SELECT count(*) AS n, count(t.%I) AS found,
                   md5(coalesce(string_agg(md5(jsonb_strip_nulls((SELECT coalesce(jsonb_object_agg(e.key, e.value), '{}')
                        FROM jsonb_each(to_jsonb(t)) e WHERE f.row ? e.key AND NOT e.key = ANY(%L::text[])))::text), '' ORDER BY f.key COLLATE "C")
                        FILTER (WHERE f.state <> 'changed'), '')) AS target,
                   md5(coalesce(string_agg(md5(f.norm::text), '' ORDER BY f.key COLLATE "C") FILTER (WHERE f.state <> 'changed'), '')) AS source
              FROM fc_row f LEFT JOIN %I t ON t.%I = f.key WHERE f.tbl = %L) c
     WHERE c.found <> c.n OR c.target <> c.source$q$, tbl, pk, :'skip_columns', tbl, pk, tbl)
  FROM fc_plan
\gexec

-- Every link of the source exists on the target
SELECT format($q$INSERT INTO fc_stop
    SELECT 'check failed, links missing on the target: ' || count(*) FROM fc_row f
     WHERE f.tbl = ANY(%L::text[]) AND coalesce(f.link, '') <> '' AND NOT EXISTS (SELECT 1 FROM (%s) a WHERE a.internal_record_id = f.link)
    HAVING count(*) > 0$q$, :'register_tables',
              string_agg(format('SELECT internal_record_id FROM %I', t.tbl), ' UNION ALL '))
  FROM unnest(:'register_tables'::text[]) t(tbl) WHERE to_regclass('public.' || t.tbl) IS NOT NULL
\gexec

-- The Farmer IDs, proved on what is now in the target's tables
INSERT INTO fc_stop
SELECT 'check failed, farmers without a Farmer ID of FR- and 10 digits: ' || count(*)
  FROM fc_map m LEFT JOIN g2p_register_farmers t ON t.internal_record_id = m.id
 WHERE coalesce(t.functional_record_id, '') !~ '^FR-[0-9]{10}$' HAVING count(*) > 0;
INSERT INTO fc_stop
SELECT 'check failed, Farmer IDs that two farmers have: ' || count(*)
  FROM (SELECT functional_record_id FROM g2p_register_farmers
         WHERE functional_record_id IN (SELECT new FROM fc_map)
         GROUP BY functional_record_id HAVING count(*) > 1) d HAVING count(*) > 0;
SELECT format($q$INSERT INTO fc_stop
    SELECT 'check failed, an old Farmer ID is left in ' || %L || ': ' || count(*)
      FROM %I t
     CROSS JOIN LATERAL regexp_matches(to_jsonb(t)::text, '[0-9]{10,}', 'g') found(digits)
      JOIN fc_map m ON substr(m.old, 4) = found.digits[1] AND m.new <> m.old
     WHERE t.%I::text IN (SELECT key FROM fc_row WHERE tbl = %L)
    HAVING count(*) > 0$q$, tbl, tbl, pk, tbl)
  FROM fc_plan
\gexec
SELECT format($q$INSERT INTO fc_stop
    SELECT 'check failed, legacy_farmer_id differs from the source in ' || %L || ': ' || count(*)
      FROM fc_row f LEFT JOIN %I t ON t.%I::text = f.key
     WHERE f.tbl = %L AND to_jsonb(t) ->> 'legacy_farmer_id' IS DISTINCT FROM f.row ->> 'legacy_farmer_id'
    HAVING count(*) > 0$q$, tbl, tbl, pk, tbl)
  FROM fc_plan WHERE tbl IN ('g2p_register_farmers', 'g2p_register_history_farmers')
\gexec

-- The target's older rows are as they were
SELECT format($q$INSERT INTO fc_older SELECT 'after', %L, md5(coalesce(string_agg(md5(to_jsonb(t)::text), '' ORDER BY t.%I::text COLLATE "C"), ''))
                  FROM %I t WHERE t.%I::text NOT IN (SELECT key FROM fc_row WHERE tbl = %L AND state = 'new')$q$,
              tbl, pk, tbl, pk, tbl)
  FROM fc_plan
\gexec
INSERT INTO fc_stop
SELECT 'check failed, older rows of the target changed: ' || tbl
  FROM fc_older GROUP BY tbl HAVING count(DISTINCT h) <> 1 OR count(*) <> 2;

SELECT '@stop|' || CASE WHEN why ~ '[[:cntrl:]]' THEN 'a name or value holds a control character; the reason is withheld' ELSE why END
  FROM fc_stop ORDER BY why;
SELECT '@queued|' || coalesce(sum(n), 0) FROM fc_queued;
-- Old Farmer ID and new, for the file load.sh writes on a real run
SELECT '@list|' || old || E'\t' || new FROM fc_map
 WHERE :'write_list' = '1' AND NOT kept AND old <> new AND NOT EXISTS (SELECT 1 FROM fc_stop) ORDER BY old COLLATE "C";
SELECT '@@ready';
