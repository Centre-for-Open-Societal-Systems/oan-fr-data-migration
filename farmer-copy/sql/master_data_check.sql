SELECT '@stop|ids missing in the target''s Master Data, '
       || CASE WHEN kind ~ '[[:cntrl:]]' THEN 'of a name that holds a control character' ELSE kind END || ': ' || count(*)
  FROM fc_need n
 WHERE CASE WHEN kind = 'location'
            THEN NOT EXISTS (SELECT 1 FROM g2p_geo_level_values g WHERE g.level_value_id = n.value)
            ELSE NOT EXISTS (SELECT 1 FROM g2p_attribute_values a
                              WHERE a.attribute_id = ANY(string_to_array(n.attributes, ',')) AND a.value_code = n.value) END
 GROUP BY kind ORDER BY kind;
ROLLBACK;
SELECT '@@ready';
