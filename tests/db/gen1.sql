-- The parts of farmer profile's (Odoo) database the migration reads, empty.
CREATE TABLE ir_config_parameter (id serial PRIMARY KEY, key text, value text);
CREATE TABLE ir_model_fields (id serial PRIMARY KEY, model text, name text, ttype text, store boolean, relation text,
  relation_field text, relation_table text, column1 text, field_description jsonb);
CREATE TABLE ir_model_data (id serial PRIMARY KEY, module text, model text, res_id integer);
CREATE TABLE ir_model_fields_selection (id serial PRIMARY KEY, field_id integer, value varchar, name jsonb);
CREATE TABLE res_users (id integer PRIMARY KEY, login varchar, share boolean);
-- Odoo's field tracking: a message on the record, one tracking value per field changed
CREATE TABLE mail_message (id serial PRIMARY KEY, model varchar, res_id integer, date timestamp);
CREATE TABLE mail_tracking_value (id serial PRIMARY KEY, mail_message_id integer, field_id integer,
  old_value_char varchar, new_value_char varchar, create_uid integer);
CREATE TABLE g2p_lang (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_import_source (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_enumerator (id integer PRIMARY KEY, name varchar, enumerator_user_id varchar, data_collection_date date,
  enum_latitude numeric, enum_longitude numeric, enum_altitude double precision, enum_accuracy double precision);
CREATE TABLE g2p_region (id integer PRIMARY KEY, code varchar, name varchar);
CREATE TABLE g2p_zone (id integer PRIMARY KEY, code varchar, name varchar);
CREATE TABLE g2p_woreda (id integer PRIMARY KEY, code varchar, name varchar);
CREATE TABLE g2p_kebele (id integer PRIMARY KEY, code varchar, name varchar);
CREATE TABLE res_partner (
  id integer PRIMARY KEY, name varchar, active boolean DEFAULT true, is_registrant boolean DEFAULT true,
  is_group boolean DEFAULT false, kind integer,
  given_name varchar, family_name varchar, gf_name_eng varchar, first_name_amh varchar, family_name_amh varchar,
  gf_name_amh varchar, first_name_other varchar, family_name_other varchar, gf_name_other varchar, gender varchar,
  birthdate date, birthdate_not_exact boolean, age_int integer, martial_status varchar, education varchar, is_disabled varchar, farming_type varchar,
  has_personal_phone varchar, has_national_id varchar, hh_is_household_head varchar, is_psnp_user boolean, email varchar,
  registration_date date, partner_latitude numeric, partner_longitude numeric, farmer_id varchar, unique_id varchar, state varchar DEFAULT 'approved',
  rejection_reason text, odk_instance_id varchar, is_duplicated boolean, size_of_family integer, number_of_children_in_family integer,
  number_of_males_in_family integer, number_of_females_in_family integer, other_family_member_own_land varchar,
  other_farmer_in_hh varchar, father_included boolean, mother_included boolean, is_farmer varchar, occupation varchar,
  address text, disabled timestamp, disabled_reason text, additional_g2p_info jsonb, "primary_Language" integer,
  rec_import_source integer, enumerator_id integer, region integer, zone integer, woreda integer, kebele integer,
  do_you_use_fertilizer varchar, do_you_use_pesticide varchar, do_you_use_insecticide varchar,
  do_you_use_improved_seed varchar, amount_fertilizer_utilized double precision, amount_pesticide_utilized double precision,
  amount_insecticide_utilized double precision, amount_improved_seed_utilized double precision,
  access_to_machinery varchar, irrigation_types varchar, has_finance_access varchar,
  is_member_of_primary_cooperative varchar, primary_cooperatives integer, is_member_of_cooperative_union varchar,
  cooperative_unions integer, is_member_in_farmer_cluster varchar, role_in_farmer_cluster varchar,
  primary_commodity integer,
  create_uid integer, create_date timestamp DEFAULT '2025-01-01', write_date timestamp DEFAULT '2025-01-02', is_orphan varchar);
CREATE TABLE g2p_imported_record_source (id integer PRIMARY KEY, name jsonb);
CREATE TABLE g2p_res_partner_source_rel (partner_id integer, source_id integer);
-- A group's kind (g2p_registry_group's two): only a Household is a household (the mapping sheet's Household tab)
CREATE TABLE g2p_group_kind (id integer PRIMARY KEY, name varchar);
INSERT INTO g2p_group_kind VALUES (1, 'Household'), (2, 'Family');
CREATE TABLE g2p_primary_cooperative (id integer PRIMARY KEY, code varchar, name varchar);
INSERT INTO g2p_primary_cooperative VALUES (1, 'Wegahita', 'Wegahita'), (2, 'Hiwet', 'Hiwet'), (3, 'Other PC', 'Other PC');
CREATE TABLE g2p_cooperative_union (id integer PRIMARY KEY, code varchar, name varchar);
INSERT INTO g2p_cooperative_union VALUES (1, 'Hadnet raya', 'Hadnet raya'), (2, 'Other CU', 'Other CU');
CREATE TABLE g2p_primary_commodity (id integer PRIMARY KEY, code varchar, name varchar);
INSERT INTO g2p_primary_commodity VALUES (1, 'teff', 'Teff'), (2, 'malt', 'Malt Barley');
CREATE TABLE g2p_group_membership (id integer PRIMARY KEY, "group" integer, individual integer, start_date timestamp,
  ended_date timestamp, status varchar, is_ended boolean);
CREATE TABLE g2p_group_membership_kind (id integer PRIMARY KEY, name varchar);
INSERT INTO g2p_group_membership_kind VALUES (1, 'Head'), (4, 'Son');
CREATE TABLE g2p_group_membership_g2p_group_membership_kind_rel (g2p_group_membership_id integer,
  g2p_group_membership_kind_id integer);
CREATE TABLE g2p_id_type (id integer PRIMARY KEY, name varchar);
INSERT INTO g2p_id_type VALUES (1, 'UID'), (2, 'FAN'), (3, 'RID');
CREATE TABLE g2p_reg_id (id integer PRIMARY KEY, partner_id integer, id_type integer, value varchar, status varchar,
  expiry_date date, fayda_processed varchar, fayda_response_status text, description varchar);
CREATE TABLE g2p_hh_income (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_hh_income_res_partner_rel (res_partner_id integer, g2p_hh_income_id integer);
CREATE TABLE g2p_phone_number (id integer PRIMARY KEY, partner_id integer, phone_no varchar, phone_type varchar,
  disabled timestamp, create_uid integer, create_date timestamp DEFAULT '2025-01-01',
  write_date timestamp DEFAULT '2025-01-01', date_collected date);
CREATE TABLE g2p_land_information (id integer PRIMARY KEY, partner_id integer, land_id varchar, ownership_type varchar,
  total_land_area numeric, certficate_provided boolean, land_certificate integer, year_of_acquisition date, polygon_data text,
  current_land_use text, soil_fertility text, means_of_acquisition text, remark varchar, land_kebele integer,
  integration_status varchar, api_response_status varchar, api_last_attempted_at timestamp,
  create_uid integer, create_date timestamp DEFAULT '2025-01-01', write_date timestamp DEFAULT '2025-01-01');
CREATE TABLE g2p_crop (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_season (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_crop_information (id integer PRIMARY KEY, partner_id integer, crop integer, season integer,
  collected_gc date, collected_ec varchar, is_diseased varchar,
  create_uid integer, create_date timestamp DEFAULT '2025-01-01', write_date timestamp DEFAULT '2025-01-01');
CREATE TABLE g2p_illness_type (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_crop_information_g2p_illness_type_rel (g2p_crop_information_id integer, g2p_illness_type_id integer);
CREATE TABLE g2p_livestock_type (id integer PRIMARY KEY, name varchar);
INSERT INTO g2p_livestock_type VALUES (1, 'Cattle'), (2, 'Goat');
CREATE TABLE g2p_livestock_information (id integer PRIMARY KEY, partner_id integer, livestock_type integer,
  number_of_livestock integer, season integer, collected_gc date, collected_ec varchar, is_diseased varchar,
  create_uid integer, create_date timestamp DEFAULT '2025-01-01', write_date timestamp DEFAULT '2025-01-01');
CREATE TABLE g2p_illness_type_g2p_livestock_information_rel (g2p_livestock_information_id integer, g2p_illness_type_id integer);
CREATE TABLE g2p_water_source (id integer PRIMARY KEY, name varchar);
INSERT INTO g2p_water_source VALUES (1, 'Rainfed'), (2, 'Well Water(GroundWater)');
CREATE TABLE crop_water (crop_water_source_rel integer, g2p_water_source_id integer);
CREATE TABLE livestock_water (livestock_water_source_rel integer, g2p_water_source_id integer);
CREATE TABLE g2p_machinery (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_machinery_res_partner_rel (res_partner_id integer, g2p_machinery_id integer);
CREATE TABLE g2p_finance_access (id integer PRIMARY KEY, name varchar);
CREATE TABLE g2p_finance_access_res_partner_rel (res_partner_id integer, g2p_finance_access_id integer);
CREATE TABLE ir_attachment (id serial PRIMARY KEY, res_model varchar, res_field varchar, res_id integer, store_fname varchar,
  db_datas bytea, file_size integer);
CREATE TABLE storage_file (id integer PRIMARY KEY, name varchar, relative_path varchar, file_size integer, checksum varchar,
  mimetype varchar, active boolean DEFAULT true, to_delete boolean DEFAULT false, registrant_id integer, backend_id integer,
  create_uid integer, create_date timestamp DEFAULT '2025-01-01');
CREATE INDEX ON g2p_group_membership (individual);
CREATE INDEX ON g2p_group_membership ("group");
CREATE INDEX ON g2p_phone_number (partner_id);
CREATE INDEX ON g2p_land_information (partner_id);
CREATE TABLE res_partner_change_request (id integer PRIMARY KEY, partner_id integer, name varchar, state varchar,
  request_source varchar, requested_by integer, validator integer, new_values jsonb, update_message text,
  replace_related_records boolean, validated_on timestamp, create_date timestamp);
