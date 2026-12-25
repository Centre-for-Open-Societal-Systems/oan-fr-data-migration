-- What each row is on the target (new, the same, changed, somebody else's), and the clashes.
-- Nothing is written to the registry here.

-- The numbers taken, given in the order of the old IDs
UPDATE fc_map m SET new = 'FR-' || n.value
  FROM (SELECT x.id, row_number() OVER (ORDER BY x.old COLLATE "C", x.id) AS k FROM fc_map x
         WHERE x.new IS NULL AND NOT EXISTS (SELECT 1 FROM g2p_register_farmers t WHERE t.internal_record_id = x.id)) q,
       (SELECT value, row_number() OVER (ORDER BY ord) AS k FROM fc_new) n
 WHERE m.id = q.id AND q.k = n.k;

-- Every reference follows: the Farmer ID, the search text, and the name of a farmer with no names.
-- Nothing else of a row is touched.
UPDATE fc_row f SET row = f.row || v.v, norm = f.norm || v.v
  FROM (SELECT g.tbl, g.key,
               jsonb_strip_nulls(jsonb_build_object(
                   'functional_record_id', CASE WHEN g.row ->> 'functional_record_id' = m.old THEN m.new END,
                   'search_text', CASE WHEN strpos(g.row ->> 'search_text', m.old) > 0 THEN replace(g.row ->> 'search_text', m.old, m.new) END,
                   'record_name', CASE WHEN g.row ->> 'record_name' = 'Farmer ' || left(m.old, 8) THEN 'Farmer ' || left(m.new, 8) END)) AS v
          FROM fc_row g JOIN fc_map m ON m.id = g.id
         WHERE g.tbl IN ('g2p_register_farmers', 'g2p_register_history_farmers') AND m.new IS NOT NULL) v
 WHERE f.tbl = v.tbl AND f.key = v.key;

-- An old Farmer ID anywhere else would be left behind: with or without FR-, in a text or in json
INSERT INTO fc_stop
SELECT 'an old Farmer ID is also in ' || f.tbl || '.' || e.key || ': ' || count(*)
  FROM fc_row f
 CROSS JOIN LATERAL jsonb_each_text(f.row) e
 CROSS JOIN LATERAL regexp_matches(e.value, '[0-9]{10,}', 'g') found(digits)
  JOIN fc_map m ON substr(m.old, 4) = found.digits[1] AND m.new IS DISTINCT FROM m.old AND m.new IS NOT NULL
 GROUP BY f.tbl, e.key;

-- Nor is another Farmer ID of FR- copied: on a farmer or its history, one that is not 10 digits
-- (numbered twice on the source), and in history any that is not the farmer's new ID. No value is
-- chosen for such a row. History without an FR- value (empty, temporary) is copied as it is.
INSERT INTO fc_stop
SELECT 'a Farmer ID that is not the new one would be copied in ' || f.tbl || ': ' || count(*)
  FROM fc_row f LEFT JOIN fc_map m ON m.id = f.id
 WHERE f.tbl IN ('g2p_register_farmers', 'g2p_register_history_farmers') AND (m.id IS NULL OR m.new IS NOT NULL)
   AND starts_with(f.row ->> 'functional_record_id', 'FR-')
   AND (f.row ->> 'functional_record_id' !~ '^FR-[0-9]{10}$'
        OR (f.tbl = 'g2p_register_history_farmers' AND f.row ->> 'functional_record_id' IS DISTINCT FROM m.new))
 GROUP BY f.tbl;

-- Against what the target has. Households and farmers first: their children are judged by them.
SELECT format($q$UPDATE fc_row f SET state = CASE
       WHEN NOT (%s) THEN 'clash'
       WHEN jsonb_strip_nulls((SELECT coalesce(jsonb_object_agg(e.key, e.value), '{}')
                                 FROM jsonb_each(to_jsonb(t)) e WHERE f.row ? e.key AND NOT e.key = ANY(%L::text[]))) = f.norm
            THEN 'same' ELSE 'changed' END
     FROM %I t WHERE f.tbl = %L AND t.%I = f.key$q$,
       CASE WHEN p.tbl = 'g2p_register_farmers'
              THEN $c$EXISTS (SELECT 1 FROM fc_map m WHERE m.id = f.id AND m.kept)$c$
            WHEN p.tbl = 'g2p_register_households'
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
SELECT '@nofr|' || count(*) FROM fc_row
 WHERE tbl = 'g2p_register_history_farmers' AND NOT starts_with(coalesce(row ->> 'functional_record_id', ''), 'FR-');
SELECT '@versions|' || coalesce(max(row ->> 'n'), '0') FROM fc_in
 WHERE tag = '@versions' AND coalesce(row ->> 'n', '') !~ '[[:cntrl:]]';

-- The numbers to reserve, and whether the target already has the record that carries each. Those
-- just taken from the generator are TAKEN already.
SELECT '@number|' || CASE tbl WHEN 'g2p_register_farmers' THEN 'farmer' ELSE 'household' END || E'\t'
       || substr(row ->> 'functional_record_id', 4) || E'\t' || (state <> 'new')
  FROM fc_row WHERE (tbl = 'g2p_register_households' OR (tbl = 'g2p_register_farmers'
          AND row ->> 'functional_record_id' NOT IN (SELECT 'FR-' || value FROM fc_new)))
   AND row ->> 'functional_record_id' ~ '^(FR|HH)-[0-9]{10}$';

SELECT '@md|' || kind || E'\t' || attributes || E'\t' || value FROM fc_md
 WHERE concat(kind, attributes, value) !~ '[[:cntrl:]]';
SELECT '@@ready';
