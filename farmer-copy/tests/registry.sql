-- A small stand-in for a Farmer registry's database: the tables the copy reads and writes,
-- with the column types, keys and required columns of the registry's models. Made-up shapes
-- only; it is not the registry's schema.
CREATE EXTENSION IF NOT EXISTS pgcrypto;
CREATE TABLE g2p_register_definitions (register_id text PRIMARY KEY, register_mnemonic text NOT NULL, completion_score_required boolean NOT NULL DEFAULT false);
CREATE TABLE g2p_register_ui_tabs (tab_id text PRIMARY KEY);
CREATE TABLE g2p_register_sections (section_id text PRIMARY KEY, register_id text NOT NULL, section_register_id text NOT NULL, is_list boolean NOT NULL DEFAULT false, section_ui_schema jsonb);

DO $$
DECLARE name text;
BEGIN
  FOREACH name IN ARRAY ARRAY['households', 'farmers', 'household_members', 'farmer_phones', 'lands', 'crops', 'livestocks', 'farm_inputs', 'membership_details'] LOOP
    EXECUTE format('CREATE TABLE g2p_register_%s (
        internal_record_id varchar PRIMARY KEY, functional_record_id varchar UNIQUE, link_internal_record_id varchar,
        record_name varchar, record_image_document_id text, created_by varchar NOT NULL, created_at timestamp NOT NULL,
        last_approved_at timestamp NOT NULL, last_approved_by varchar NOT NULL, search_text text,
        record_status varchar NOT NULL, record_status_reason varchar)', name);
    EXECUTE format('CREATE TABLE g2p_register_history_%s (
        history_record_id varchar PRIMARY KEY, internal_record_id varchar NOT NULL, tab_id varchar NOT NULL,
        section_id varchar NOT NULL, change_request_id varchar, submission_id varchar, change_request_source varchar NOT NULL,
        is_primary_section boolean NOT NULL DEFAULT false, functional_record_id varchar, link_internal_record_id varchar,
        subject_internal_record_id varchar, record_name varchar, record_image_document_id text, record_status varchar NOT NULL DEFAULT ''ACTIVE'',
        created_by varchar NOT NULL, created_at timestamp NOT NULL, approved_by varchar NOT NULL, approved_at timestamp NOT NULL)', name);
  END LOOP;
  FOREACH name IN ARRAY ARRAY['g2p_register_farmers', 'g2p_register_history_farmers', 'g2p_intake_form_farmers'] LOOP
    IF name = 'g2p_intake_form_farmers' THEN
      CREATE TABLE g2p_intake_form_farmers (submission_id uuid, internal_record_id varchar, functional_record_id varchar, link_internal_record_id varchar);
    END IF;
    EXECUTE format('ALTER TABLE %I ADD first_name varchar, ADD foundational_id varchar, ADD fin varchar, ADD rid varchar,
        ADD gender varchar, ADD birth_date date, ADD phone_numbers jsonb, ADD geo_lowest_level_value_id varchar,
        ADD geo_code_hierarchy_json jsonb, ADD latitude double precision, ADD enumerator_latitude numeric(10,7),
        ADD enumerator_user_id varchar, ADD fayda_response varchar, ADD legacy_farmer_id varchar', name);
  END LOOP;
  FOREACH name IN ARRAY ARRAY['g2p_register_lands', 'g2p_register_history_lands'] LOOP
    EXECUTE format('ALTER TABLE %I ADD certificate_storage_id text, ADD certificate_provided boolean, ADD land_ownership_type varchar,
        ADD land_size double precision, ADD unit varchar, ADD current_land_use varchar, ADD soil_fertility varchar,
        ADD means_of_acquisition varchar', name);
  END LOOP;
  FOREACH name IN ARRAY ARRAY['g2p_register_farmer_phones', 'g2p_register_history_farmer_phones'] LOOP
    EXECUTE format('ALTER TABLE %I ADD phone_type varchar, ADD phone_number varchar, ADD phone_e164 varchar', name);
  END LOOP;
END $$;

CREATE TABLE g2p_intake_form_submissions (submission_id uuid PRIMARY KEY, approval_status varchar NOT NULL);
CREATE TABLE g2p_intake_form_farmer_phones (submission_id uuid, internal_record_id varchar, link_internal_record_id varchar, phone_number varchar, phone_e164 varchar);
CREATE TABLE g2p_register_scores (internal_record_id varchar PRIMARY KEY, register_id varchar NOT NULL, computed_score double precision NOT NULL);
CREATE TABLE g2p_register_score_history (internal_record_id varchar PRIMARY KEY, register_id varchar NOT NULL, computed_score double precision NOT NULL);
CREATE TABLE g2p_register_section_completion_score (id varchar PRIMARY KEY, register_id varchar NOT NULL, internal_record_id varchar NOT NULL, section_id varchar NOT NULL, computed_section_completion_score double precision NOT NULL);
CREATE TABLE g2p_register_change_requests (change_request_id varchar PRIMARY KEY, internal_record_id varchar NOT NULL);
CREATE TABLE g2p_register_section_documents (internal_record_id varchar, document_id varchar, section_id varchar);
CREATE TABLE g2p_functional_id_generation_queue (queue_id varchar PRIMARY KEY, register_id varchar NOT NULL, internal_record_id varchar NOT NULL, resolved_id varchar, resolved_prefix varchar);
CREATE TABLE g2p_completion_score_computation_queue (queue_id varchar PRIMARY KEY, register_id varchar NOT NULL, internal_record_id varchar NOT NULL, section_id varchar NOT NULL, compute_status varchar NOT NULL, compute_number_of_attempts integer NOT NULL);
CREATE TABLE outgoing_raw_data (id serial PRIMARY KEY, internal_record_id varchar);

INSERT INTO g2p_register_definitions VALUES ('reg-farmer', 'Farmer', true), ('reg-household', 'Household', false), ('reg-land', 'Land', false);
INSERT INTO g2p_register_ui_tabs VALUES ('tab-1');
INSERT INTO g2p_register_sections VALUES
 ('sec-identity', 'reg-farmer', 'reg-farmer', false, '{"widgets": [{"widget-data-path": "reg-farmer.gender", "widget-data-source": {"params": {"attribute_id": "GENDER"}}}]}'),
 ('sec-lands', 'reg-farmer', 'reg-land', true, '{"widgets": [{"widget-data-path": "unit", "widget-data-source": {"params": {"attribute_id": "LAND_SIZE_UNIT"}}}]}');
