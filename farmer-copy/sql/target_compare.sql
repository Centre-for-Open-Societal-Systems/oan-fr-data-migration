-- What each row is on the target (new, the same, changed, somebody else's), and the clashes.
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

-- Against what the target has. Households and farmers first: their children are judged by them.
SELECT format($q$UPDATE fc_row f SET state = CASE
       WHEN NOT (%s) THEN 'clash'
       WHEN jsonb_strip_nulls((SELECT coalesce(jsonb_object_agg(e.key, e.value), '{}')
                                 FROM jsonb_each(to_jsonb(t)) e WHERE f.row ? e.key AND NOT e.key = ANY(%L::text[]))) = f.norm
            THEN 'same' ELSE 'changed' END
     FROM %I t WHERE f.tbl = %L AND t.%I = f.key$q$,
       CASE WHEN p.tbl IN ('g2p_register_farmers', 'g2p_register_households')
              THEN $c$t.functional_record_id IS NOT DISTINCT FROM f.row ->> 'functional_record_id'$c$
            WHEN p.tbl = ANY(:'register_tables'::text[])
              THEN $c$t.link_internal_record_id IS NOT DISTINCT FROM f.link OR EXISTS (SELECT 1 FROM fc_row o
                        WHERE o.id = f.link AND o.tbl IN ('g2p_register_farmers', 'g2p_register_households') AND o.state IN ('same', 'changed'))$c$
            ELSE 't.internal_record_id = f.id' END,
       :'skip_columns', p.tbl, p.tbl, p.pk)
  FROM fc_plan p ORDER BY p.ord
\gexec

CREATE TEMP TABLE fc_clash (kind text, ord int, n bigint) ON COMMIT DROP;
CREATE TEMP TABLE fc_hit (kind text, what text) ON COMMIT DROP;
INSERT INTO fc_hit SELECT 'internal ID', tbl || key FROM fc_row WHERE state = 'clash';

-- Internal ids in an intake form
SELECT format($q$INSERT INTO fc_hit SELECT 'internal ID', t.internal_record_id FROM %I t
                  WHERE t.internal_record_id IN (SELECT id FROM fc_row)$q$, c.table_name)
  FROM information_schema.columns c
 WHERE c.table_schema = 'public' AND c.table_name LIKE 'g2p\_intake\_form\_%' AND c.column_name = 'internal_record_id'
\gexec

-- Farmer and household IDs that another record has, in the register, its history or an intake form
SELECT format($q$INSERT INTO fc_hit SELECT %L, f.row ->> 'functional_record_id' FROM fc_row f
                  JOIN %I t ON t.functional_record_id = f.row ->> 'functional_record_id' AND t.internal_record_id <> f.id
                 WHERE f.tbl = %L$q$, k.kind, c.table_name, k.tbl)
  FROM (VALUES ('Farmer ID', 'g2p_register_farmers', 'farmers'), ('household ID', 'g2p_register_households', 'households')) k(kind, tbl, suffix)
  JOIN information_schema.columns c ON c.table_schema = 'public' AND c.column_name = 'functional_record_id'
   AND c.table_name IN ('g2p_register_' || k.suffix, 'g2p_register_history_' || k.suffix, 'g2p_intake_form_' || k.suffix)
\gexec
-- and numbers the target has given to a record that is still waiting to get it written
SELECT $q$INSERT INTO fc_hit
    SELECT CASE f.tbl WHEN 'g2p_register_farmers' THEN 'Farmer ID' ELSE 'household ID' END, f.row ->> 'functional_record_id'
      FROM fc_row f JOIN g2p_functional_id_generation_queue q
        ON q.resolved_id = substr(f.row ->> 'functional_record_id', 4) AND q.resolved_prefix = left(f.row ->> 'functional_record_id', 3)
       AND q.internal_record_id <> f.id
     WHERE f.tbl IN ('g2p_register_farmers', 'g2p_register_households')$q$
 WHERE EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name = 'g2p_functional_id_generation_queue' AND column_name = 'resolved_id')
\gexec

-- Fayda numbers (FAN, FIN, RID) of another farmer, registered or waiting for approval
CREATE TEMP TABLE fc_fayda ON COMMIT DROP AS
SELECT DISTINCT c.col, regexp_replace(f.row ->> c.col, '\s', '', 'g') AS value
  FROM fc_row f, unnest(ARRAY['foundational_id', 'fin', 'rid']) c(col)
 WHERE f.tbl = 'g2p_register_farmers' AND coalesce(regexp_replace(f.row ->> c.col, '\s', '', 'g'), '') <> '';
SELECT format($q$INSERT INTO fc_hit SELECT 'Fayda number', y.value FROM fc_fayda y
                  JOIN %I t ON regexp_replace(t.%I, '\s', '', 'g') = y.value
                 WHERE y.col = %L AND t.internal_record_id NOT IN (SELECT id FROM fc_row WHERE tbl = 'g2p_register_farmers') %s$q$,
              c.table_name, c.column_name, c.column_name,
              CASE WHEN c.table_name = 'g2p_intake_form_farmers'
                   THEN $c$AND EXISTS (SELECT 1 FROM g2p_intake_form_submissions s
                              WHERE s.submission_id::text = t.submission_id::text AND s.approval_status = 'PENDING')$c$
                   ELSE '' END)
  FROM information_schema.columns c
 WHERE c.table_schema = 'public' AND c.table_name IN ('g2p_register_farmers', 'g2p_intake_form_farmers')
   AND c.column_name IN ('foundational_id', 'fin', 'rid')
\gexec

-- Phone numbers of another farmer
CREATE TEMP TABLE fc_phone ON COMMIT DROP AS
SELECT DISTINCT regexp_replace(coalesce(nullif(row ->> 'phone_e164', ''), row ->> 'phone_number'), '\D', '', 'g') AS value
  FROM fc_row WHERE tbl = 'g2p_register_farmer_phones';
SELECT format($q$INSERT INTO fc_hit SELECT 'phone number', y.value FROM fc_phone y
                  JOIN %I t ON regexp_replace(coalesce(nullif(to_jsonb(t) ->> 'phone_e164', ''), to_jsonb(t) ->> 'phone_number'), '\D', '', 'g') = y.value
                 WHERE y.value <> '' AND t.internal_record_id NOT IN (SELECT id FROM fc_row WHERE tbl = 'g2p_register_farmer_phones')
                   AND coalesce(t.link_internal_record_id, '') NOT IN (SELECT id FROM fc_row WHERE tbl = 'g2p_register_farmers')$q$, t.tbl)
  FROM unnest(ARRAY['g2p_register_farmer_phones', 'g2p_intake_form_farmer_phones']) t(tbl)
 WHERE to_regclass('public.' || t.tbl) IS NOT NULL
\gexec

INSERT INTO fc_clash
SELECT k.kind, k.ord, count(DISTINCT h.what)
  FROM (VALUES ('Farmer ID', 1), ('household ID', 2), ('internal ID', 3), ('Fayda number', 4), ('phone number', 5)) k(kind, ord)
  LEFT JOIN fc_hit h USING (kind) GROUP BY k.kind, k.ord;

-- The Master Data ids the new rows use: locations, and the codes of the columns the target's forms
-- offer a list for (the three columns the migration keeps as free text left out)
CREATE TEMP TABLE fc_md (kind text, attributes text, value text) ON COMMIT DROP;
\if :check_master_data
INSERT INTO fc_md SELECT DISTINCT 'location', '', v.id
  FROM fc_row f,
       LATERAL (SELECT f.row ->> 'geo_lowest_level_value_id' AS id
                UNION ALL SELECT h #>> '{}' FROM jsonb_path_query(f.row, 'lax $.geo_code_hierarchy_json.**.level_value_id') h) v
 WHERE coalesce(v.id, '') <> '';
INSERT INTO fc_md
WITH bound AS (
    SELECT DISTINCT
           CASE WHEN w ->> 'widget-data-path' LIKE '%.%' THEN split_part(w ->> 'widget-data-path', '.', 1) ELSE s.section_register_id END AS register_id,
           regexp_replace(w ->> 'widget-data-path', '^.*[.]', '') AS col,
           w -> 'widget-data-source' -> 'params' ->> 'attribute_id' AS attribute
      FROM g2p_register_sections s, jsonb_path_query(to_jsonb(s.section_ui_schema), 'lax $.**') w
     WHERE jsonb_typeof(w) = 'object' AND w -> 'widget-data-source' -> 'params' ? 'attribute_id'),
coded AS (
    SELECT t.tbl, b.col, string_agg(DISTINCT b.attribute, ',') AS attributes
      FROM bound b
      JOIN g2p_register_definitions d USING (register_id)
      JOIN (VALUES ('Household', 'g2p_register_households'), ('Farmer', 'g2p_register_farmers'),
                   ('HouseholdMember', 'g2p_register_household_members'), ('FarmerPhone', 'g2p_register_farmer_phones'),
                   ('Land', 'g2p_register_lands'), ('Crop', 'g2p_register_crops'), ('Livestock', 'g2p_register_livestocks'),
                   ('FarmInputs', 'g2p_register_farm_inputs'), ('MembershipDetails', 'g2p_register_membership_details')) t(mnemonic, tbl)
        ON t.mnemonic = d.register_mnemonic
     WHERE NOT (t.tbl = 'g2p_register_lands' AND b.col IN ('current_land_use', 'means_of_acquisition', 'soil_fertility'))
     GROUP BY t.tbl, b.col)
SELECT DISTINCT c.tbl || '.' || c.col, c.attributes, v.code
  FROM coded c
  JOIN fc_row f ON f.tbl = c.tbl AND f.state = 'new'
 CROSS JOIN LATERAL jsonb_array_elements_text(CASE jsonb_typeof(f.row -> c.col) WHEN 'array' THEN f.row -> c.col
                                                   WHEN 'string' THEN jsonb_build_array(f.row -> c.col) ELSE '[]' END) v(code)
 WHERE v.code <> '';
\endif
-- A line break or other control character in a stored value would start a new line of the answer,
-- which load.sh or the next psql would read as its own. Such a value stops the run.
INSERT INTO fc_stop
SELECT DISTINCT 'a control character in a ' || CASE WHEN kind = 'location' THEN 'location id' ELSE 'code or in its column' END
  FROM fc_md WHERE concat(kind, attributes, value) ~ '[[:cntrl:]]';
INSERT INTO fc_stop
SELECT DISTINCT 'a control character in the count of what is left out or of the history versions'
  FROM fc_in WHERE tag IN ('@left', '@versions') AND concat(row ->> 'what', row ->> 'n') ~ '[[:cntrl:]]';

SELECT '@stop|' || CASE WHEN why ~ '[[:cntrl:]]' THEN 'a name or value holds a control character; the reason is withheld' ELSE why END
  FROM fc_stop ORDER BY why;
SELECT '@clash|' || kind || '|' || n FROM fc_clash ORDER BY ord;
SELECT '@count|' || tbl || '|' || count(*) || '|' || count(*) FILTER (WHERE state = 'new') || '|'
       || count(*) FILTER (WHERE state = 'same') || '|' || count(*) FILTER (WHERE state = 'changed')
  FROM fc_row GROUP BY tbl, ord ORDER BY ord;
SELECT '@emptied|' || col || '|' || n FROM fc_emptied ORDER BY col;
SELECT '@left|' || (row ->> 'what') || '|' || (row ->> 'n') FROM fc_in
 WHERE tag = '@left' AND concat(row ->> 'what', row ->> 'n') !~ '[[:cntrl:]]';
SELECT '@versions|' || coalesce(max(row ->> 'n'), '0') FROM fc_in
 WHERE tag = '@versions' AND coalesce(row ->> 'n', '') !~ '[[:cntrl:]]';

-- The numbers to reserve, and whether the target already has the record that carries each
SELECT '@number|' || CASE tbl WHEN 'g2p_register_farmers' THEN 'farmer' ELSE 'household' END || E'\t'
       || substr(row ->> 'functional_record_id', 4) || E'\t' || (state <> 'new')
  FROM fc_row WHERE tbl IN ('g2p_register_farmers', 'g2p_register_households') AND row ->> 'functional_record_id' ~ '^(FR|HH)-[0-9]{10}$';

SELECT '@md|' || kind || E'\t' || attributes || E'\t' || value FROM fc_md
 WHERE concat(kind, attributes, value) !~ '[[:cntrl:]]';
SELECT '@@ready';
