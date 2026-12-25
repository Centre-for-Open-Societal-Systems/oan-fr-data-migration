-- The stream's rows as they will be written, and what the target needs before they can be judged.
-- Nothing is written to the registry here.

-- The rows as they will be written: file and change request references empty
CREATE TEMP TABLE fc_emptied ON COMMIT DROP AS
SELECT e.col, count(*) FILTER (WHERE coalesce(i.row ->> e.col, '') <> '') AS n
  FROM unnest(:'empty_columns'::text[]) e(col) LEFT JOIN fc_in i ON i.tag NOT LIKE '@%' AND i.row ? e.col
 GROUP BY e.col;

CREATE TEMP TABLE fc_row (tbl text, ord int, key text, id text, link text, row jsonb, norm jsonb, state text) ON COMMIT DROP;
SELECT format($q$INSERT INTO fc_row
    SELECT %L, %s, v.row ->> %L, v.row ->> 'internal_record_id', v.row ->> 'link_internal_record_id', v.row,
           jsonb_strip_nulls((SELECT coalesce(jsonb_object_agg(e.key, e.value), '{}')
                                FROM jsonb_each(to_jsonb(x)) e WHERE v.row ? e.key AND NOT e.key = ANY(%L::text[]))), 'new'
      FROM (SELECT i.row
                   || coalesce((SELECT jsonb_object_agg(c, NULL::text) FROM unnest(%L::text[]) c WHERE i.row ? c), '{}')
                   || CASE WHEN coalesce(i.row ->> 'certificate_storage_id', '') <> '' AND i.row ? 'certificate_provided'
                           THEN '{"certificate_provided": false}'::jsonb ELSE '{}' END AS row
              FROM fc_in i WHERE i.tag = %L) v,
           LATERAL jsonb_populate_record(NULL::%I, v.row) x$q$,
              p.tbl, p.ord, p.pk, :'skip_columns', :'empty_columns', p.tbl, p.tbl)
  FROM fc_plan p ORDER BY p.ord
\gexec
CREATE INDEX ON fc_row (tbl, key);
CREATE INDEX ON fc_row (id);

-- The rows arrived as they left the source
INSERT INTO fc_stop
SELECT 'rows changed on the way from the source: ' || s.tbl
  FROM (SELECT row ->> 'tbl' AS tbl, (row ->> 'n')::bigint AS n, row ->> 'h' AS h FROM fc_in WHERE tag = '@hash') s
  LEFT JOIN (SELECT tbl, count(*) AS n, md5(string_agg(md5(norm::text), '' ORDER BY key COLLATE "C")) AS h
               FROM fc_row GROUP BY tbl) r USING (tbl)
 WHERE (s.n, s.h) IS DISTINCT FROM (r.n, r.h);

-- Farmer IDs. Every farmer gets a new one, and keeps it when the copy runs again: that is the
-- farmer of the target with the same internal id and the same legacy_farmer_id (which is copied as
-- it is, and may be empty).
CREATE TEMP TABLE fc_map (id text PRIMARY KEY, old text, new text, kept boolean NOT NULL DEFAULT false) ON COMMIT DROP;
INSERT INTO fc_map (id, old) SELECT id, row ->> 'functional_record_id' FROM fc_row WHERE tbl = 'g2p_register_farmers';
UPDATE fc_map m SET new = t.functional_record_id, kept = true
  FROM g2p_register_farmers t, fc_row f
 WHERE t.internal_record_id = m.id AND f.tbl = 'g2p_register_farmers' AND f.id = m.id
   AND to_jsonb(t) ->> 'legacy_farmer_id' IS NOT DISTINCT FROM f.row ->> 'legacy_farmer_id'
   AND t.functional_record_id ~ '^FR-[0-9]{10}$';
-- THE CHOICE OF THE NEW FARMER ID, in this one place: a farmer who has none here gets a number of
-- the target's ID generator. To use another number, set it in fc_map.new now.

SELECT '@stop|' || CASE WHEN why ~ '[[:cntrl:]]' THEN 'a name or value holds a control character; the reason is withheld' ELSE why END
  FROM fc_stop ORDER BY why;
SELECT '@need|' || count(*) FROM fc_map m
 WHERE m.new IS NULL AND NOT EXISTS (SELECT 1 FROM g2p_register_farmers t WHERE t.internal_record_id = m.id);
-- Farmer numbers that must not be given: those a record of the target holds, and every number in
-- legacy_farmer_id or among the source's Farmer IDs (they may be on cards)
SELECT format($q$SELECT '@used|' || substr(functional_record_id, 4) FROM %I WHERE functional_record_id ~ '^FR-[0-9]{10}$'$q$, table_name)
  FROM information_schema.columns
 WHERE table_schema = 'public' AND column_name = 'functional_record_id'
   AND table_name IN ('g2p_register_farmers', 'g2p_register_history_farmers', 'g2p_intake_form_farmers')
\gexec
SELECT $q$SELECT '@used|' || resolved_id FROM g2p_functional_id_generation_queue WHERE resolved_prefix = 'FR-' AND resolved_id ~ '^[0-9]{10}$'$q$
 WHERE EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'g2p_functional_id_generation_queue' AND column_name = 'resolved_id')
\gexec
SELECT '@used|' || substr(v.id, 4)
  FROM (SELECT old AS id FROM fc_map
        UNION ALL SELECT row ->> 'legacy_farmer_id' FROM fc_row WHERE tbl = 'g2p_register_farmers'
        UNION ALL SELECT to_jsonb(t) ->> 'legacy_farmer_id' FROM g2p_register_farmers t) v
 WHERE v.id ~ '^FR-[0-9]{10}$';
SELECT '@@ready';
-- load.sh sends the numbers taken from the ID generator after this.
CREATE TEMP TABLE fc_new (ord serial, value text) ON COMMIT DROP;
COPY fc_new (value) FROM STDIN;
