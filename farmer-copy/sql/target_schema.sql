-- Can the target take the rows at all? Names of tables and columns, and counts, only.
CREATE TEMP TABLE fc_plan ON COMMIT DROP AS
SELECT t.tbl, t.ord, to_regclass('public.' || t.tbl) IS NOT NULL AS present,
       (SELECT a.attname::text FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = i.indkey[0]
         WHERE i.indrelid = to_regclass('public.' || t.tbl) AND i.indisprimary AND i.indnatts = 1) AS pk
  FROM unnest(:'copy_tables'::text[]) WITH ORDINALITY t(tbl, ord)
 WHERE EXISTS (SELECT 1 FROM fc_in WHERE tag = t.tbl);
CREATE INDEX ON fc_in (tag);

CREATE TEMP TABLE fc_col ON COMMIT DROP AS
SELECT row ->> 'tbl' AS tbl, row ->> 'col' AS col, row ->> 'type' AS type FROM fc_in WHERE tag = '@col';

-- The target's columns
CREATE TEMP TABLE fc_tcol ON COMMIT DROP AS
SELECT p.tbl, a.attname::text AS col, format_type(a.atttypid, a.atttypmod) AS type, a.attnotnull AS required,
       a.atthasdef OR a.attidentity <> '' AS has_default, a.attgenerated <> '' AS generated,
       coalesce(pg_get_expr(d.adbin, d.adrelid) LIKE 'nextval(%', a.attidentity <> '') AS from_sequence
  FROM fc_plan p
  JOIN pg_attribute a ON a.attrelid = to_regclass('public.' || p.tbl) AND a.attnum > 0 AND NOT a.attisdropped
  LEFT JOIN pg_attrdef d ON d.adrelid = a.attrelid AND d.adnum = a.attnum;

-- What the source said it would not allow
INSERT INTO fc_stop SELECT (row ->> 'why') || ': ' || (row ->> 'n') FROM fc_in WHERE tag = '@stop';

INSERT INTO fc_stop SELECT 'the target has no table ' || tbl FROM fc_plan WHERE NOT present;
INSERT INTO fc_stop SELECT 'the target table ' || tbl || ' has no single-column primary key' FROM fc_plan WHERE present AND pk IS NULL;
-- A source column that holds data and is not on the target
INSERT INTO fc_stop
SELECT DISTINCT 'the target has no column ' || c.tbl || '.' || c.col || ', and the source has data in it'
  FROM fc_col c JOIN fc_plan p ON p.tbl = c.tbl AND p.present
 WHERE NOT EXISTS (SELECT 1 FROM fc_tcol t WHERE t.tbl = c.tbl AND t.col = c.col)
   AND EXISTS (SELECT 1 FROM fc_in i WHERE i.tag = c.tbl AND i.row ->> c.col IS NOT NULL);
INSERT INTO fc_stop
SELECT 'column type differs: ' || c.tbl || '.' || c.col || ' is ' || c.type || ' on the source and ' || t.type || ' on the target'
  FROM fc_col c JOIN fc_tcol t USING (tbl, col) WHERE c.type <> t.type;
INSERT INTO fc_stop
SELECT 'the target requires ' || t.tbl || '.' || t.col || ', which the source does not have'
  FROM fc_tcol t WHERE t.required AND NOT t.has_default
   AND NOT EXISTS (SELECT 1 FROM fc_col c WHERE c.tbl = t.tbl AND c.col = t.col);
INSERT INTO fc_stop
SELECT 'the target requires ' || t.tbl || '.' || t.col || ', which would be empty in some rows'
  FROM fc_tcol t JOIN fc_col c USING (tbl, col)
 WHERE t.required
   AND EXISTS (SELECT 1 FROM fc_in i WHERE i.tag = t.tbl
                  AND (i.row ->> t.col IS NULL OR t.col = ANY(:'empty_columns'::text[])));
INSERT INTO fc_stop
SELECT 'generated column on the target: ' || tbl || '.' || col FROM fc_tcol WHERE generated;
-- A trigger on insert could send or change something
INSERT INTO fc_stop
SELECT 'the target has an insert trigger ' || g.tgname || ' on ' || c.relname
  FROM pg_trigger g JOIN pg_class c ON c.oid = g.tgrelid
 WHERE NOT g.tgisinternal AND g.tgenabled <> 'D' AND (g.tgtype::int & 4) <> 0
   AND g.tgrelid IN (SELECT to_regclass('public.' || tbl) FROM fc_plan
                     UNION ALL SELECT to_regclass('public.g2p_completion_score_computation_queue'));

-- Register, section and tab ids of the copied rows must be the target's own
SELECT format($q$INSERT INTO fc_stop
    SELECT format('%%s ids in %%s that the target does not have: %%s', %L, %L, count(DISTINCT i.row ->> %L))
      FROM fc_in i WHERE i.tag = %L AND coalesce(i.row ->> %L, '') <> ''
       AND NOT EXISTS (SELECT 1 FROM %I m WHERE m.%I = i.row ->> %L)
    HAVING count(*) > 0$q$, m.col, p.tbl, m.col, p.tbl, m.col, m.of_table, m.col, m.col)
  FROM fc_plan p
  JOIN (VALUES ('register_id', 'g2p_register_definitions'), ('section_id', 'g2p_register_sections'),
               ('tab_id', 'g2p_register_ui_tabs')) m(col, of_table) ON EXISTS (SELECT 1 FROM fc_col c WHERE c.tbl = p.tbl AND c.col = m.col)
 WHERE to_regclass('public.' || m.of_table) IS NOT NULL
\gexec

SELECT '@stop|' || CASE WHEN why ~ '[[:cntrl:]]' THEN 'a name or value holds a control character; the reason is withheld' ELSE why END
  FROM fc_stop ORDER BY why;
SELECT '@sequences|' || count(*) FROM fc_tcol t
 WHERE from_sequence AND NOT EXISTS (SELECT 1 FROM fc_col c WHERE c.tbl = t.tbl AND c.col = t.col);
SELECT '@@ready';
