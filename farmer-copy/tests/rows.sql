-- Made-up records: :count farmers from number :first, with Farmer IDs from :base,
-- and (when :legacy is 1) an older number in legacy_farmer_id for all but every seventh; each each in a household, with a member, a
-- phone, a land, a crop, livestock, inputs, a membership and two history versions.
-- The names hold the characters that break a careless transport: Ethiopic letters, quotes,
-- backslashes, tabs and new lines.
CREATE TEMP TABLE n AS SELECT i, md5('farmer' || i) AS farmer, md5('household' || i) AS household
  FROM generate_series(:first, :first + :count - 1) i;
INSERT INTO g2p_register_households (internal_record_id, functional_record_id, record_name, created_by, created_at, last_approved_at, last_approved_by, record_status)
SELECT household, 'HH-' || (3000000000 + i), 'Household ' || i, 'maker', '2026-01-02 03:04:05.000006', '2026-02-03', 'checker', 'ACTIVE' FROM n;
INSERT INTO g2p_register_farmers (internal_record_id, functional_record_id, record_name, record_image_document_id, created_by, created_at, last_approved_at, last_approved_by, record_status,
    search_text, legacy_farmer_id, first_name, foundational_id, gender, birth_date, phone_numbers, geo_lowest_level_value_id, geo_code_hierarchy_json, latitude, enumerator_latitude, enumerator_user_id)
SELECT farmer, 'FR-' || (:base + i), CASE WHEN i = 3 THEN 'Farmer ' || left('FR-' || (:base + i), 8) ELSE 'Secretname ' || i END, 'photo-' || i, 'maker', '2026-01-02 03:04:05.000006', '2026-02-03', 'checker', 'ACTIVE',
       'FR-' || (:base + i) || ' Secretname ' || i, CASE WHEN :legacy = 1 AND i % 7 <> 0 THEN 'FR-' || (4000000000 + i) END,
       E'Secretname አበበ \'q\' "d" \\ back\ttab\nline ' || i, '10000000000' || lpad(i::text, 5, '0'), 'male', '1980-05-06',
       jsonb_build_array('+2519' || lpad(i::text, 8, '0')), 'kebele-1', '{"hierarchy": [{"level_value_id": "region-1"}, {"level_value_id": "kebele-1"}]}',
       9.0123456789012345, 9.1234567, 'enumerator-7'
  FROM n;
INSERT INTO g2p_register_household_members (internal_record_id, link_internal_record_id, created_by, created_at, last_approved_at, last_approved_by, record_status)
SELECT md5('member' || i), household, 'maker', now(), now(), 'checker', 'ACTIVE' FROM n;
INSERT INTO g2p_register_farmer_phones (internal_record_id, link_internal_record_id, created_by, created_at, last_approved_at, last_approved_by, record_status, phone_type, phone_number, phone_e164)
SELECT md5('phone' || i), farmer, 'maker', now(), now(), 'checker', 'ACTIVE', 'primary', '09' || lpad(i::text, 8, '0'), '+2519' || lpad(i::text, 8, '0') FROM n;
INSERT INTO g2p_register_lands (internal_record_id, link_internal_record_id, created_by, created_at, last_approved_at, last_approved_by, record_status,
    certificate_storage_id, certificate_provided, land_ownership_type, land_size, unit, current_land_use, soil_fertility, means_of_acquisition)
SELECT md5('land' || i), farmer, 'maker', now(), now(), 'checker', 'ACTIVE', 'certificate-' || i, true, 'owner', 1.25, 'HECTARE', 'Agricultural', 'Medium', 'Inheritance' FROM n;
INSERT INTO g2p_register_crops (internal_record_id, link_internal_record_id, created_by, created_at, last_approved_at, last_approved_by, record_status)
SELECT md5('crop' || i), farmer, 'maker', now(), now(), 'checker', 'ACTIVE' FROM n;
INSERT INTO g2p_register_livestocks (internal_record_id, link_internal_record_id, created_by, created_at, last_approved_at, last_approved_by, record_status)
SELECT md5('livestock' || i), farmer, 'maker', now(), now(), 'checker', 'ACTIVE' FROM n;
INSERT INTO g2p_register_farm_inputs (internal_record_id, link_internal_record_id, created_by, created_at, last_approved_at, last_approved_by, record_status)
SELECT md5('inputs' || i), farmer, 'maker', now(), now(), 'checker', 'ACTIVE' FROM n;
INSERT INTO g2p_register_membership_details (internal_record_id, link_internal_record_id, created_by, created_at, last_approved_at, last_approved_by, record_status)
SELECT md5('membership' || i), farmer, 'maker', now(), now(), 'checker', 'ACTIVE' FROM n;
INSERT INTO g2p_register_history_farmers (history_record_id, internal_record_id, tab_id, section_id, change_request_id, change_request_source, subject_internal_record_id,
    functional_record_id, record_image_document_id, created_by, created_at, approved_by, approved_at, first_name, legacy_farmer_id)
SELECT md5('h' || v || i), farmer, 'tab-1', 'sec-identity', CASE WHEN v = 2 THEN md5('cr' || i) END, 'STAFF_PORTAL', farmer,
       'FR-' || (:base + i), 'photo-' || i, 'maker', '2026-01-02', 'checker', '2026-02-03', 'Secretname ' || i,
       CASE WHEN :legacy = 1 AND i % 7 <> 0 THEN 'FR-' || (4000000000 + i) END
  FROM n, generate_series(1, 2) v;
INSERT INTO g2p_register_section_documents SELECT farmer, 'doc-' || i, 'sec-identity' FROM n;
INSERT INTO g2p_register_change_requests SELECT md5('cr' || i), farmer FROM n;
