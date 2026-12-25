-- Step 1, run beside the source database:  psql -X -q -A -t <connection> < export.sql
-- Plain SQL for psql, in one read-only snapshot. Writes one stream to standard output and nothing
-- to disk: one line per item, <tag><tab><json>, then the end mark with the row count, the line
-- count and a SHA-256 of all the lines. load.sh refuses a stream that does not match it.
\set ON_ERROR_STOP on
\set QUIET on
\set VERBOSITY sqlstate
\set SHOW_CONTEXT never
\set HISTFILE /dev/null
\pset format unaligned
\pset tuples_only on
\encoding UTF8
SET application_name = 'farmer-copy';
\set FETCH_COUNT 1000
\set format 2
\if :{?lock_timeout}
\else
\set lock_timeout 5s
\endif
\if :{?statement_timeout}
\else
\set statement_timeout 10min
\endif

-- The records to copy: the ones the migration wrote and has not removed. Change this to choose others.
\set selected 'SELECT gen2_id FROM migration.migrated_record WHERE removed_run_id IS NULL'

-- The register tables, parents first
\set register_tables '{g2p_register_households,g2p_register_farmers,g2p_register_household_members,g2p_register_farmer_phones,g2p_register_lands,g2p_register_crops,g2p_register_livestocks,g2p_register_farm_inputs,g2p_register_membership_details}'

-- Everything that is copied, in the order it is written
\set copy_tables '{g2p_register_households,g2p_register_farmers,g2p_register_household_members,g2p_register_farmer_phones,g2p_register_lands,g2p_register_crops,g2p_register_livestocks,g2p_register_farm_inputs,g2p_register_membership_details,g2p_register_history_households,g2p_register_history_farmers,g2p_register_history_household_members,g2p_register_history_farmer_phones,g2p_register_history_lands,g2p_register_history_crops,g2p_register_history_livestocks,g2p_register_history_farm_inputs,g2p_register_history_membership_details,g2p_register_scores,g2p_register_score_history,g2p_register_section_completion_score}'

-- Holds rows about a record, and is left out on purpose. Intake form tables (g2p_intake_form_*) too.
\set left_tables '{g2p_register_change_requests,g2p_register_section_documents,g2p_register_document_history,g2p_functional_id_generation_queue,g2p_completion_score_computation_queue,g2p_score_compute_queue,g2p_register_export_data_queue,outgoing_raw_data,deduplication_register_results}'

-- References to files that are not copied, and to change requests that are not copied: written empty
\set empty_columns '{record_image_document_id,certificate_storage_id,change_request_id}'

-- Not compared: the emptied columns, and what the app derives from one of them
\set skip_columns '{record_image_document_id,certificate_storage_id,change_request_id,certificate_provided}'

BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SET LOCAL timezone = 'UTC';
SET LOCAL datestyle = 'ISO';
SET LOCAL extra_float_digits = 1;
SET LOCAL work_mem = '256MB';  -- so that sorting does not spill rows to the server's disk
SET LOCAL lock_timeout = :'lock_timeout';
SET LOCAL statement_timeout = :'statement_timeout';

-- The copied tables the source has, with the rows of each that are selected
\set plan 'SELECT t.tbl, t.ord, (SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0] WHERE i.indrelid = to_regclass(''public.'' || t.tbl) AND i.indisprimary) AS pk, CASE WHEN t.tbl = ANY(:''register_tables''::text[]) THEN format(''internal_record_id IN (%s)'', :''selected'') WHEN t.tbl LIKE ''g2p_register_history_%'' THEN format(''internal_record_id IN (%s) AND internal_record_id IN (SELECT internal_record_id FROM %I)'', :''selected'', replace(t.tbl, ''history_'', '''')) ELSE format(''internal_record_id IN (%s) AND internal_record_id IN (SELECT internal_record_id FROM g2p_register_farmers UNION ALL SELECT internal_record_id FROM g2p_register_households)'', :''selected'') END AS cond FROM unnest(:''copy_tables''::text[]) WITH ORDINALITY t(tbl, ord) WHERE to_regclass(''public.'' || t.tbl) IS NOT NULL'

\set all_selected 'SELECT internal_record_id FROM (SELECT internal_record_id FROM g2p_register_households UNION ALL SELECT internal_record_id FROM g2p_register_farmers UNION ALL SELECT internal_record_id FROM g2p_register_household_members UNION ALL SELECT internal_record_id FROM g2p_register_farmer_phones UNION ALL SELECT internal_record_id FROM g2p_register_lands UNION ALL SELECT internal_record_id FROM g2p_register_crops UNION ALL SELECT internal_record_id FROM g2p_register_livestocks UNION ALL SELECT internal_record_id FROM g2p_register_farm_inputs UNION ALL SELECT internal_record_id FROM g2p_register_membership_details) r WHERE internal_record_id IN (' :selected ')'

-- Every part of the stream is one query that returns (o: order, tag, j). They are joined into one
-- query text, so that the lines and the hash over them come from the same statement.
SELECT string_agg(format('SELECT %s AS n, o::text AS o, tag::text AS tag, j::jsonb AS j FROM (%s) s%s', n, q, n), ' UNION ALL ') AS parts
  FROM (
    SELECT 0, format($f$SELECT '' AS o, '@format' AS tag, jsonb_build_object('v', %L) AS j$f$, :'format')
    UNION ALL
    -- columns of each table
    SELECT 1, format($f$SELECT %L || lpad(a.attnum::text, 5, '0') AS o, '@col' AS tag,
              jsonb_build_object('tbl', %L, 'col', a.attname, 'type', format_type(a.atttypid, a.atttypmod)) AS j
              FROM pg_attribute a WHERE a.attrelid = to_regclass(%L) AND a.attnum > 0 AND NOT a.attisdropped$f$,
              lpad(p.ord::text, 3, '0'), p.tbl, 'public.' || p.tbl)
      FROM (:plan) p
    UNION ALL
    -- the rows
    SELECT 100 + p.ord, format('SELECT t.%I::text AS o, %L AS tag, to_jsonb(t) AS j FROM %I t WHERE %s', p.pk, p.tbl, p.tbl, p.cond)
      FROM (:plan) p
    UNION ALL
    -- count and content hash of each table, the columns that are not compared left out
    SELECT 200, format($f$SELECT %L AS o, '@hash' AS tag, jsonb_build_object('tbl', %L, 'n', count(*), 'h',
              md5(coalesce(string_agg(md5(jsonb_strip_nulls(to_jsonb(t) - %L::text[])::text), '' ORDER BY t.%I::text COLLATE "C"), ''))) AS j
              FROM %I t WHERE %s HAVING count(*) > 0$f$, p.tbl, p.tbl, :'skip_columns', p.pk, p.tbl, p.cond)
      FROM (:plan) p
    UNION ALL
    -- what stops the copy
    SELECT 300, format($f$SELECT %L AS o, '@stop' AS tag, jsonb_build_object('why', %L, 'n', count(*)) AS j FROM %I t WHERE %s HAVING count(*) > 0$f$,
              c.why, c.why, c.tbl, c.cond)
      FROM (VALUES
        ('source farmers without a Farmer ID of FR- and at least 10 digits (not numbered yet)', 'g2p_register_farmers',
         format($c$internal_record_id IN (%s) AND coalesce(functional_record_id, '') !~ '^FR-[0-9]{10,}$'$c$, :'selected')),
        ('source households without a household ID of HH- and 10 digits (not numbered yet)', 'g2p_register_households',
         format($c$internal_record_id IN (%s) AND coalesce(functional_record_id, '') !~ '^HH-[0-9]{10}$'$c$, :'selected')),
        ('source farmers waiting for a new Fayda check (fayda_response ID_CHANGED)', 'g2p_register_farmers',
         format($c$internal_record_id IN (%s) AND to_jsonb(t) ->> 'fayda_response' = 'ID_CHANGED'$c$, :'selected'))
      ) c(why, tbl, cond)
     WHERE to_regclass('public.' || c.tbl) IS NOT NULL
    UNION ALL
    SELECT 300, format($f$SELECT %L AS o, '@stop' AS tag, jsonb_build_object('why', %L, 'n', count(*)) AS j FROM %I t
              WHERE %s AND submission_id IS NOT NULL HAVING count(*) > 0$f$,
              p.tbl, 'history rows that point to an intake submission, in ' || p.tbl, p.tbl, p.cond)
      FROM (:plan) p WHERE p.tbl LIKE 'g2p_register_history_%'
    UNION ALL
    -- links: a selected record whose parent is not selected
    SELECT 300, format($f$SELECT %L AS o, '@stop' AS tag, jsonb_build_object('why', %L, 'n', count(*)) AS j FROM %I t
              WHERE %s AND link_internal_record_id <> '' AND link_internal_record_id NOT IN (%s) HAVING count(*) > 0$f$,
              p.tbl, 'records linked to a record that is not selected, in ' || p.tbl, p.tbl, p.cond, :'all_selected')
      FROM (:plan) p WHERE p.tbl = ANY(:'register_tables'::text[])
    UNION ALL
    -- and a child of a selected record that is not selected (one the migration removed is left out)
    SELECT 300, format($f$SELECT %L AS o, '@stop' AS tag, jsonb_build_object('why', %L, 'n', count(*)) AS j FROM %I t
              WHERE link_internal_record_id IN (%s) AND internal_record_id NOT IN (%s)
                AND internal_record_id NOT IN (SELECT gen2_id FROM migration.migrated_record WHERE removed_run_id IS NOT NULL)
              HAVING count(*) > 0$f$,
              p.tbl, 'records of a selected record that are not selected themselves, in ' || p.tbl, p.tbl, :'all_selected', :'all_selected')
      FROM (:plan) p WHERE p.tbl = ANY(:'register_tables'::text[])
    UNION ALL
    -- a table nobody has classified that holds rows about a selected record
    SELECT 300, format($f$SELECT %L AS o, '@stop' AS tag, jsonb_build_object('why', %L, 'n', count(*)) AS j FROM %I WHERE %I::text IN (%s) HAVING count(*) > 0$f$,
              c.table_name || '.' || c.column_name, 'rows in ' || c.table_name || ', a table the copy does not know', c.table_name, c.column_name, :'all_selected')
      FROM information_schema.columns c
      JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name AND t.table_type = 'BASE TABLE'
     WHERE c.table_schema = 'public'
       AND c.column_name IN ('internal_record_id', 'link_internal_record_id', 'subject_internal_record_id')
       AND NOT c.table_name = ANY(:'copy_tables'::text[]) AND NOT c.table_name = ANY(:'left_tables'::text[])
       AND c.table_name NOT LIKE 'g2p\_intake\_form\_%'
    UNION ALL
    -- what is left out, counted
    SELECT 400, format($f$SELECT %L AS o, '@left' AS tag, jsonb_build_object('what', %L, 'n', count(*)) AS j FROM %I WHERE internal_record_id IN (%s)$f$,
              t.tbl, t.tbl, t.tbl, :'all_selected')
      FROM unnest(:'left_tables'::text[]) t(tbl)
      JOIN information_schema.columns c ON c.table_schema = 'public' AND c.table_name = t.tbl AND c.column_name = 'internal_record_id'
    UNION ALL
    SELECT 401, format($f$SELECT '' AS o, '@left' AS tag, jsonb_build_object('what', 'selected ids in no register table (intake drafts and the like)', 'n', count(*)) AS j
              FROM (%s) s(id) WHERE id NOT IN (%s)$f$, :'selected', :'all_selected')
    UNION ALL
    -- history versions that will not show on the history page once their change request reference is empty
    SELECT 500, format($f$SELECT '' AS o, '@versions' AS tag, jsonb_build_object('n', count(DISTINCT change_request_id)) AS j FROM (%s) v$f$,
              string_agg(format('SELECT change_request_id FROM %I WHERE %s AND submission_id IS NULL', p.tbl, p.cond), ' UNION ALL '))
      FROM (:plan) p WHERE p.tbl LIKE 'g2p_register_history_%' HAVING count(*) > 0
  ) x(n, q)
\gset

WITH lines AS (
    SELECT n, o, tag, tag || chr(9) || replace(j::text, chr(92), chr(92) || chr(92)) AS line
      FROM (:parts) a
)
SELECT line FROM (
    SELECT n, o, line FROM lines
    UNION ALL
    SELECT 2147483647, '', concat_ws(chr(9), '@end', :'format',
               count(*) FILTER (WHERE tag NOT LIKE '@%'), count(*),
               encode(sha256(convert_to(string_agg(line || chr(10), '' ORDER BY n, o COLLATE "C", line COLLATE "C"), 'UTF8')), 'hex'))
      FROM lines
) x
 ORDER BY n, o COLLATE "C", line COLLATE "C";

ROLLBACK;
