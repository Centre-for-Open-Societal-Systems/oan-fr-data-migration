"""What happens to every farmer profile field, and where every Gen2 column comes from.

This is the field report's source of truth (report.py). The farmer profile
side is discovered from Odoo at run time (inventory.py), so a field this map
does not name still appears, as "Not reviewed", and the Gen2 side is read
from the registry's models, so a Gen2 column this map does not name appears
as "Not in farmer profile". transform.py does the work; keep the two in step
(tests/test_fieldmap.py checks every Gen2 column named here exists).
"""

# -- statuses of a farmer profile field ---------------------------------------------------
MIGRATED = "Migrated"                      # its value is carried to a Gen2 column
RECOMPUTED = "Recomputed in Gen2"          # Gen2 computes it again from migrated data
NOT_YET = "Not migrated yet"               # Gen2 has a column; this migration does not write it yet
NO_COLUMN = "No Gen2 column"               # cannot be added: Gen2 has nowhere to put it
WORKFLOW = "Not carried: Odoo workflow"    # the old system's review, change-request, consent or sharing state
TECHNICAL = "Odoo technical"               # Odoo bookkeeping, not farmer data
UNREVIEWED = "Not reviewed"                # a field this map does not know yet: review it

SOURCE_STATUSES = [MIGRATED, RECOMPUTED, NOT_YET, NO_COLUMN, WORKFLOW, TECHNICAL, UNREVIEWED]

# -- statuses of a Gen2 column ------------------------------------------------------------
FILLED = "Filled from farmer profile"
DERIVED = "Derived during migration"
AFTER = "Generated after the load"
REGISTRY = "Set by the registry"
T_NOT_YET = "Not migrated yet"
ABSENT = "Not in farmer profile"

TARGET_STATUSES = [FILLED, DERIVED, AFTER, REGISTRY, T_NOT_YET, ABSENT]

# The Gen2 registers in the migration's scope, parents first
REGISTERS = ["Household", "Farmer", "HouseholdMember", "FarmerPhone", "Land", "Crop",
             "Livestock", "FarmInputs", "MembershipDetails"]
WRITTEN = {"Household", "Farmer", "HouseholdMember", "FarmerPhone", "Land", "Crop", "Livestock", "FarmInputs",
           "MembershipDetails"}
# The farmer profile (Odoo) models read, with the rows that count as in scope
SOURCE_MODELS = {
    "res.partner": "farmers in scope",
    "g2p.group.membership": "memberships of those farmers",
    "g2p.reg.id": "ids of those farmers",
    "g2p.phone.number": "phone numbers of those farmers",
    "g2p.land.information": "lands of those farmers",
    "g2p.crop.information": "crops of those farmers",
    "g2p.livestock.information": "livestock of those farmers",
    "g2p.enumerator": "enumerators of those farmers",
}

# Modules whose fields are Odoo's own, unless named below
ODOO_MODULES = {"base", "mail", "account", "website", "auth_signup", "contacts", "portal", "sms", "bus",
                "phone_validation", "base_setup", "web", "snailmail", "partner_autocomplete", "product",
                "base_geolocalize", "utm", "payment", "digest", "resource", "hr", "calendar"}

# model | field | status | Gen2 columns (Register.column, comma separated) | how
_SOURCE = """
res.partner | given_name | M | Farmer.first_name, HouseholdMember.first_name |
res.partner | family_name | M | Farmer.middle_name, HouseholdMember.middle_name | the father's name
res.partner | gf_name_eng | M | Farmer.last_name, HouseholdMember.last_name | the grandfather's name
res.partner | first_name_amh | M | Farmer.first_name_amharic, HouseholdMember.first_name_amharic | the name in Amharic
res.partner | family_name_amh | M | Farmer.father_name_amharic, HouseholdMember.father_name_amharic |
res.partner | gf_name_amh | M | Farmer.grandfather_name_amharic, HouseholdMember.grandfather_name_amharic |
res.partner | first_name_other | M | Farmer.first_name_local, HouseholdMember.first_name_local | the name in the farmer's language; one Gen2's form would refuse for that language is reported
res.partner | family_name_other | M | Farmer.middle_name_local, HouseholdMember.middle_name_local |
res.partner | gf_name_other | M | Farmer.last_name_local, HouseholdMember.last_name_local |
res.partner | primary_Language | M | Farmer.mother_tongue, Farmer.language_spoken | through the LANGUAGE code list; local_language is left empty; empty, with an ODK answer on the list kept as a typed one (Gen1's ODK import missed "other"): that answer
res.partner | gender | M | Farmer.gender, HouseholdMember.gender | GENDER code list
res.partner | birthdate | M | Farmer.birth_date, HouseholdMember.birth_date |
res.partner | birthdate_ec | R | Farmer.birth_date_ec, HouseholdMember.birth_date_ec | computed again from birthdate
res.partner | age | R | | computed by Odoo, not stored
res.partner | age_int | M | Farmer.estimated_age |
res.partner | martial_status | M | Farmer.marital_status, HouseholdMember.marital_status | MARITAL_STATUS code list
res.partner | education | M | Farmer.education_level, HouseholdMember.education_level | EDUCATION_LEVEL code list
res.partner | is_disabled | M | Farmer.disabled, HouseholdMember.is_disabled | yes/no
res.partner | farming_type | M | Farmer.farming_type | FARMING_TYPE code list
res.partner | has_personal_phone | M | Farmer.has_personal_phone | yes/no
res.partner | has_national_id | M | Farmer.has_national_id | yes when a FAN or FIN is there, whatever the answer (20 Dec 2026: Gen2 shows the Fayda ID only on a yes); else the answer, and no when it is empty
res.partner | hh_is_household_head | M | Farmer.is_household_head | yes/no; also picks the head when the membership does not say; a farmer in no household gets one of their own only when yes (decided 9 Dec 2026)
res.partner | is_psnp_user | M | Farmer.is_psnp_user |
res.partner | is_farmer | M | Farmer.is_farmer | yes/no; only yes is a farmer (decided 8 Dec 2026). No, or no answer: no Farmer record, a household member only (their lands and crops reported, skipped)
res.partner | occupation | M | Farmer.occupation |
res.partner | address | M | Farmer.address_line_1, Household.address_line_1 | a household's is the group's own address
res.partner | email | M | Farmer.email |
res.partner | registration_date | M | Farmer.registration_date, HouseholdMember.registration_date |
res.partner | partner_latitude | M | Farmer.latitude |
res.partner | partner_longitude | M | Farmer.longitude |
res.partner | id | M | Farmer.legacy_id, Household.legacy_id | the Gen1 row id as text (a household's is the Gen1 household's); a household made for a farmer in no household has none; members have no such field
res.partner | farmer_id | M | Farmer.legacy_farmer_id | in legacy_farmer_id only, as it is (a draft's as well), spaces around it left out; the Gen2 Farmer ID (functional_record_id) is Gen2's: the migration queues every farmer, and Gen2's ID worker gives it
res.partner | state | M | Farmer.legacy_state, Farmer.record_status | kept in legacy_state; approved or update_requested: ACTIVE; rejected: in Gen2's farmer intake form as a submission it rejected (FINAL, REJECTED, by whom and when farmer profile rejected it; decided 10 Dec 2026); draft (or empty): the farmer is not in the register but in Gen2's farmer intake form (a submission kept as a draft, record_status ACTIVE there); a household takes no state of its own from Gen1: ACTIVE when any of its farmers is live or draft; a household of drafts only is in its head's submission (held back when Gen1 does not say who the head is)
res.partner | rejection_reason | M | | for a rejected farmer: in the remarks of its farmer intake form submission (decided 10 Dec 2026)
res.partner | disabled | M | Farmer.record_status, Household.record_status | a disabled farmer or household is INACTIVE
res.partner | disabled_reason | M | Farmer.record_status_reason, Household.record_status_reason | for a disabled farmer or household
res.partner | disabled_by | N | | who disabled the farmer
res.partner | odk_instance_id | M | Farmer.odk_instance_id |
res.partner | is_duplicated | M | Farmer.is_duplicated | true, false or empty, as in Gen 1 (a Gen 1 database without the column gives empty); an approved farmer flagged as a duplicate is reported
res.partner | rec_import_source | M | Farmer.import_source | the source's name
res.partner | region | M | Farmer.region_name, Farmer.geo_code_hierarchy_json, Household.geo_code_hierarchy_json, HouseholdMember.geo_code_hierarchy_json | the Gen 1 code is the Master Data unit ID (one to one)
res.partner | zone | M | Farmer.zone_name, Farmer.geo_code_hierarchy_json, Household.geo_code_hierarchy_json, HouseholdMember.geo_code_hierarchy_json |
res.partner | woreda | M | Farmer.woreda_name, Farmer.geo_code_hierarchy_json, Household.geo_code_hierarchy_json, HouseholdMember.geo_code_hierarchy_json |
res.partner | kebele | M | Farmer.kebele_name, Farmer.geo_lowest_level_value_id, Household.geo_lowest_level_value_id, HouseholdMember.geo_lowest_level_value_id | an unmapped kebele falls back to its woreda (reported)
res.partner | hh_income_type | M | Farmer.income_sources, Farmer.source_of_income, Farmer.source_of_income_other | SOURCE_OF_INCOME code list; unmapped names go to source_of_income_other. source_of_income is the main one: of several, the first by crop > livestock > government/NGO support > others
res.partner | additional_g2p_info | M | Farmer.source_of_income_other, Farmer.other_woreda, Farmer.other_kebele, Farmer.other_language, Farmer.region_name, Farmer.zone_name, Land.other_land_kebele, MembershipDetails.other_primary_cooperative, MembershipDetails.other_coop_union | the free-text 'Other' answers, by question (case, spaces and punctuation ignored): income to source_of_income_other, woreda, kebele and primary language to other_*, region and zone to the names Gen1 left empty; the typed cooperative and union names go to MembershipDetails.other_primary_cooperative and other_coop_union when the list answer is 'Other' (a registry without those columns: to primary_cooperative_name and cooperative_union_name; see primary_cooperatives); beside any other list answer they are reported, dropped; the land kebele to Land.other_land_kebele on each of the farmer's lands that has no kebele (none without one, or a registry without the column: reported, dropped); a value that is not a JSON object reported, dropped
res.partner | enumerator_id | M | Farmer.enumerator_name, Farmer.enumerator_user_id, Farmer.data_collection_date | see g2p.enumerator
res.partner | eid | N | | enumerator_user_id comes from the enumerator record
res.partner | size_of_family | M | Household.size_of_group | the head's answer, as it is; empty stays empty (nothing counted)
res.partner | number_of_children_in_family | M | Household.number_of_children | the head's answer
res.partner | number_of_males_in_family | M | Household.number_of_male_members | the head's answer
res.partner | number_of_females_in_family | M | Household.number_of_female_members | the head's answer
res.partner | other_family_member_own_land | M | Household.other_land_owner | the head's answer, yes/no
res.partner | other_farmer_in_hh | M | Household.other_farmer_in_household | the head's answer, yes/no
res.partner | father_included | M | Household.father_included | the head's answer
res.partner | mother_included | M | Household.mother_included | the head's answer
res.partner | total_land_area | R | Farmer.total_land_area | summed again from the migrated lands
res.partner | total_land_owned_area | R | Farmer.total_land_owned_area | summed again from the migrated lands
res.partner | total_land_rent_area | R | Farmer.total_land_rent_area | summed again from the migrated lands
res.partner | total_land_crop_sharing_area | R | Farmer.total_land_crop_sharing_area | summed again from the migrated lands
res.partner | land_ownership | R | Farmer.land_ownership | from the migrated lands
res.partner | name | R | Farmer.record_name, Household.household_head | the registry names the record
res.partner | create_date | M | Farmer.created_at |
res.partner | create_uid | M | Farmer.created_by, Household.created_by, HouseholdMember.created_by | the user's login
res.partner | write_date | M | Farmer.last_approved_at | for a farmer never approved
res.partner | land_information_ids | M | Land.link_internal_record_id | the farmer's lands, see g2p.land.information
res.partner | crop_information_ids | M | Crop.link_internal_record_id | the farmer's crops, see g2p.crop.information
res.partner | phone_number_ids | M | FarmerPhone.link_internal_record_id | see g2p.phone.number
res.partner | reg_ids | M | Farmer.foundational_id | see g2p.reg.id
res.partner | individual_membership_ids | M | HouseholdMember.link_internal_record_id, Farmer.link_internal_record_id | see g2p.group.membership
res.partner | livestock_information_ids | M | Livestock.link_internal_record_id | the farmer's livestock, see g2p.livestock.information
res.partner | do_you_use_fertilizer | M | FarmInputs.fertilizer_use | yes/no; one FarmInputs record per farmer who answered any of these, linked to the farmer
res.partner | do_you_use_pesticide | M | FarmInputs.pesticide_use | yes/no
res.partner | do_you_use_insecticide | M | FarmInputs.insecticide_use | yes/no
res.partner | do_you_use_improved_seed | M | FarmInputs.improved_seed_use | yes/no
res.partner | amount_fertilizer_utilized | M | FarmInputs.amount_fertilizer_utilized |
res.partner | amount_pesticide_utilized | M | FarmInputs.amount_pesticide_utilized |
res.partner | amount_insecticide_utilized | M | FarmInputs.amount_insecticide_utilized |
res.partner | amount_improved_seed_utilized | M | FarmInputs.amount_improved_seed_utilized |
res.partner | crop_water_sources | M | FarmInputs.water_sources, FarmInputs.water_source | WATER_SOURCE; water_source is the first
res.partner | livestock_water_sources | M | FarmInputs.livestock_water_sources, FarmInputs.livestock_water_source | WATER_SOURCE; the single column is the first
res.partner | access_to_machinery | M | FarmInputs.access_to_machinery | yes/no
res.partner | type_of_machinery | M | FarmInputs.machinery_types, FarmInputs.machinery_type | FARM_MACHINERY; the single column is the first
res.partner | irrigation_types | M | FarmInputs.irrigation_type | IRRIGATION_METHOD
res.partner | has_finance_access | M | FarmInputs.access_to_finance | yes/no
res.partner | finance_accesses | M | FarmInputs.finance_access_types, FarmInputs.finance_access_type | FINANCE_ACCESS_TYPE; the single column is the first
res.partner | is_member_of_primary_cooperative | M | MembershipDetails.is_primary_cooperative_member | yes/no; one MembershipDetails record per farmer who answered any of the seven membership questions, linked to the farmer
res.partner | primary_cooperatives | M | MembershipDetails.primary_cooperative_name, MembershipDetails.other_primary_cooperative | Gen1's code, which is the cooperative's name and Master Data's PRIMARY_COOPERATIVE code; Gen2 keeps it as text. When the pick is 'Other PC', it is kept as the pick and the name the farmer typed (additional_g2p_info, 'Primary Cooperative') goes to other_primary_cooperative (a registry without that column: the typed name is the name); none typed: reported. No pick and a typed name (Gen1's ODK import keeps 'other' so): 'Other PC' and the typed name in other_primary_cooperative; a registry without that column: the typed name is reported, dropped
res.partner | is_member_of_cooperative_union | M | MembershipDetails.is_cooperative_union_member | yes/no
res.partner | cooperative_unions | M | MembershipDetails.cooperative_union_name, MembershipDetails.other_coop_union | Gen1's code, which is the union's name and Master Data's COOPERATIVE_UNION code; Gen2 keeps it as text. When the pick is 'Other CU', it is kept as the pick and the name the farmer typed (additional_g2p_info, 'Cooperative Union') goes to other_coop_union (a registry without that column: the typed name is the name); none typed: reported. No pick and a typed name (Gen1's ODK import keeps 'other' so): 'Other CU' and the typed name in other_coop_union; a registry without that column: the typed name is reported, dropped
res.partner | is_member_in_farmer_cluster | M | MembershipDetails.is_farmer_cluster_member | yes/no
res.partner | role_in_farmer_cluster | M | MembershipDetails.farmer_cluster_role | FARMER_CLUSTER_ROLE: Gen1's choices (lead, deputy, secretary, accountant, member) are the codes
res.partner | primary_commodity | M | MembershipDetails.primary_commodity | CROP_COMMODITY: Gen1's code, except malt, which is malt_barley
res.partner | supporting_documents_ids | Y | Farmer.record_image_document_id | documents and the photo are files: a separate step
res.partner | image_1920 | Y | Farmer.record_image_document_id | the photo: not by this migration; gen1-photos-to-garage copies it to Garage, and its link step sets record_image_document_id
res.partner | phone | Y | FarmerPhone.phone_number | farmer profile keeps numbers in g2p.phone.number
res.partner | mobile | Y | FarmerPhone.phone_number | farmer profile keeps numbers in g2p.phone.number
res.partner | civil_status | N | |
res.partner | income | N | |
res.partner | district | N | |
res.partner | addl_name | N | |
res.partner | birth_place | N | |
res.partner | birthdate_not_exact | M | Farmer.knows_exact_birth_date | the other way round (approximate: no); no birth date: empty; where the registry has the column
res.partner | tags_ids | N | |
res.partner | unique_id | N | |
res.partner | related_1_ids | N | | relationships between registrants
res.partner | related_2_ids | N | | relationships between registrants
res.partner | language_skills | N | |
res.partner | service_ids | N | | API service records
res.partner | message_ids | M | Farmer.last_approved_at, Farmer.last_approved_by | Odoo chatter: only the state's tracking is read, the latest change to Approved; Gen2 history starts at the migration
res.partner | is_registrant | T | | selects the farmers
res.partner | is_group | T | | selects the farmers
res.partner | active | M | Farmer.record_status, Household.record_status, HouseholdMember.record_status | archived: ARCHIVED, Gen2's own status for it (decided 8 Dec 2026); an archived household that still has someone who is not is loaded ARCHIVED (reported)
res.partner | kind | T | | household groups: no kind, or Household. A group of another kind (e.g. Family) is loaded INACTIVE (reported)
res.partner | is_partial_group | T | |
res.partner | z_ind_grp_num_individuals | T | |
res.partner | force_recompute_canary | T | |
res.partner | company_id | T | |
res.partner | group_membership_ids | T | | a group's side of the membership
res.partner | odk_app_user | T | |
res.partner | odk_config_id | T | |
res.partner | db_import | T | |
res.partner | imported_record_state | T | |
res.partner | source | T | | import bookkeeping
res.partner | source_db_ids | M | Farmer.import_sources | the source databases' names, where the registry has the column
res.partner | is_orphan | M | Farmer.is_orphan | where the registry has the column
res.partner | asigned_region | T | | portal users
res.partner | websub_last_shared_at | W | | data sharing
res.partner | websub_sent_at | W | | data sharing
res.partner | websub_share_status_ids | W | | data sharing
res.partner | approval_status | W | | change requests
res.partner | edit_count | W | | change requests
res.partner | edit_state | W | | change requests
res.partner | edit_suggestion_ids | W | | change requests
res.partner | update_request_ids | W | | change requests
res.partner | validation_status | W | | farmer review
res.partner | review_note | W | | farmer review
res.partner | review_comments | W | | farmer review
res.partner | review_identity_ids | W | | farmer review
res.partner | review_location_ids | W | | farmer review
res.partner | review_national_id_ids | W | | farmer review
res.partner | review_coordinates_ids | W | | farmer review
res.partner | review_socio_economic_ids | W | | farmer review
res.partner | review_farming_ids | W | | farmer review
res.partner | review_enumerator_ids | W | | farmer review
res.partner | review_household_ids | W | | farmer review
res.partner | review_phone_ids | W | | farmer review
res.partner | is_consent_parent | W | | consent management
res.partner | consent_websub_config_id | W | | consent management
res.partner | allowed_data_field_ids | W | | consent management
res.partner | consent_portal_role_ids | W | | consent management
res.partner | consent_portal_user_ids | W | | consent management
res.partner | consent_receipt_ids | W | | consent management
res.partner | consent_request_ids | W | | consent management

g2p.group.membership | group | M | HouseholdMember.link_internal_record_id, Farmer.link_internal_record_id | the household
g2p.group.membership | individual | M | HouseholdMember.first_name | the member's names and details come from the farmer
g2p.group.membership | kind | M | HouseholdMember.relationship_to_the_head, HouseholdMember.is_head, Farmer.relationship_to_head | Gen1's kind as it is (Head, Wife - Head, Husband - Head, Son, Daughter, Other): the ETH-OAN codes since openg2p-data PR 94
g2p.group.membership | is_ended | M | | ended memberships are not migrated
g2p.group.membership | status | N | |
g2p.group.membership | start_date | N | |
g2p.group.membership | ended_date | N | | ended memberships are not migrated
g2p.group.membership | create_date | M | HouseholdMember.created_at | the farmer's dates
g2p.group.membership | write_date | M | HouseholdMember.last_approved_at | the farmer's dates

g2p.reg.id | partner_id | M | Farmer.foundational_id, HouseholdMember.foundational_id, HouseholdMember.fin |
g2p.reg.id | id_type | M | Farmer.foundational_id, Farmer.fin, Farmer.national_id_masked, Farmer.rid, Farmer.odk_farmer_id, Farmer.odk_member_id, Farmer.pula_id, Farmer.psut, HouseholdMember.foundational_id, HouseholdMember.fin, HouseholdMember.odk_member_id | FAN: foundational_id, 16 digits; UID (FIN): fin, 12 digits; both without spaces and dashes (else reported, left out); RID: rid; ODK ack ids; Mavuno Farmer ID: pula_id. PSUT: psut, up to 100 characters. Other types without a column are reported. A second, different ID of one type: the first kept, reported
g2p.reg.id | value | M | Farmer.foundational_id, Farmer.fin, Farmer.rid, Farmer.odk_farmer_id, Farmer.odk_member_id, Farmer.pula_id, Farmer.psut, HouseholdMember.foundational_id, HouseholdMember.fin, HouseholdMember.odk_member_id |
g2p.reg.id | status | M | Farmer.foundational_id_status, Farmer.fin_status, Farmer.rid_status | of the FAN, the FIN and the RID, as it is, where the registry has the columns
g2p.reg.id | expiry_date | M | Farmer.foundational_id_expiry_date, Farmer.fin_expiry_date, Farmer.rid_expiry_date | as the status
g2p.reg.id | description | M | Farmer.foundational_id_description, Farmer.fin_description, Farmer.rid_description | as the status
g2p.reg.id | fayda_processed | M | Farmer.fayda_validated, Farmer.fin_validated, Farmer.rid_validated | of the FAN, else the FIN; the FIN's and the RID's in fin_validated and rid_validated too (farmer-registry #525, #516); where the registry has the columns
g2p.reg.id | fayda_response_status | M | Farmer.fayda_response, Farmer.fin_response, Farmer.rid_response | as fayda_processed

g2p.phone.number | partner_id | M | FarmerPhone.link_internal_record_id |
g2p.phone.number | phone_no | M | FarmerPhone.phone_number | normalized; duplicates of a farmer dropped
g2p.phone.number | phone_type | M | FarmerPhone.phone_type, FarmerPhone.is_primary | PHONE_NUMBER_TYPE; one primary per farmer
g2p.phone.number | phone_sanitized | R | FarmerPhone.phone_e164 | from phone_no
g2p.phone.number | country_id | M | FarmerPhone.country_code | ET
g2p.phone.number | disabled | M | | disabled numbers are not migrated
g2p.phone.number | disabled_by | N | |
g2p.phone.number | date_collected | M | FarmerPhone.date_collected | where the registry has the column
g2p.phone.number | create_date | M | FarmerPhone.created_at |
g2p.phone.number | create_uid | M | FarmerPhone.created_by | the user's login
g2p.phone.number | write_date | M | FarmerPhone.last_approved_at |

g2p.land.information | partner_id | M | Land.link_internal_record_id |
g2p.land.information | land_id | M | Land.land_id |
g2p.land.information | ownership_type | M | Land.land_ownership_type | LAND_OWNERSHIP_TYPE
g2p.land.information | total_land_area | M | Land.land_size, Land.area_in_hectare | unit HECTARE
g2p.land.information | certficate_provided | R | Land.certificate_provided | whether the land has a certificate file (land_certificate), as Gen2 sets it
g2p.land.information | year_of_acquisition | M | Land.year_of_acquisition | the date as it is where the registry keeps a date (1.0.7-develop.144 on); the year before
g2p.land.information | polygon_data | M | Land.shape_coordinates_json, Land.shape_type | GeoJSON Polygon, [lon, lat], closed; from [[lat, lon], ...] or from 'lon,lat; lon,lat' text (decided 10 Dec 2026)
g2p.land.information | current_land_use | M | Land.current_land_use | open text, kept as it is (codes.OPEN_TEXT)
g2p.land.information | soil_fertility | M | Land.soil_fertility | open text, kept as it is (codes.OPEN_TEXT)
g2p.land.information | means_of_acquisition | M | Land.means_of_acquisition | open text, kept as it is (codes.OPEN_TEXT)
g2p.land.information | remark | M | Land.remark |
g2p.land.information | land_kebele | M | Land.land_kebele, Land.geo_lowest_level_value_id, Land.geo_code_hierarchy_json | land_kebele: the kebele's name in Master Data, as the registry keeps it; its P-code is the land's location (geo_lowest_level_value_id), else (no kebele, or none in Master Data) its farmer's location
g2p.land.information | land_certificate | Y | Land.certificate_storage_id | a file: a separate step with the documents
g2p.land.information | create_date | M | Land.created_at |
g2p.land.information | create_uid | M | Land.created_by | the user's login
g2p.land.information | write_date | M | Land.last_approved_at |
g2p.land.information | integration_status | M | Land.nrlais_status | Gen1's valid / invalid, only where NRLAIS answered found or not_found; otherwise empty, for Gen2's Land API service to check again
g2p.land.information | api_response_status | M | Land.nrlais_response | NRLAIS's answer as open text, as it is; reported while the registry has no column for it
g2p.land.information | api_last_attempted_at | M | Land.nrlais_checked_at | with nrlais_status
g2p.land.information | reviewed_by | W | | farmer review
g2p.land.information | is_reviewed | W | | farmer review
g2p.land.information | reviewed_on | W | | farmer review
g2p.land.information | review_tag_ids | W | | farmer review
g2p.land.information | review_remark_ids | W | | farmer review

g2p.crop.information | partner_id | M | Crop.link_internal_record_id | the farmer: a crop belongs to the farmer, in Gen2 as in farmer profile
g2p.crop.information | crop | M | Crop.commodity | CROP_COMMODITY
g2p.crop.information | season | M | Crop.season | CROP_SEASON
g2p.crop.information | collected_gc | M | Crop.planted_date |
g2p.crop.information | collected_ec | M | Crop.planted_date_ec | computed from collected_gc when empty
g2p.crop.information | is_diseased | M | Crop.is_diseased | yes/no
g2p.crop.information | illness_type | M | Crop.disease_type | distinct INFESTATION_AGENT codes, unknown diseases reported as AGENT_OTHER
g2p.crop.information | create_date | M | Crop.created_at |
g2p.crop.information | create_uid | M | Crop.created_by | the user's login
g2p.crop.information | write_date | M | Crop.last_approved_at |

g2p.livestock.information | partner_id | M | Livestock.link_internal_record_id | the farmer
g2p.livestock.information | livestock_type | M | Livestock.livestock_type | LIVESTOCK_TYPE
g2p.livestock.information | number_of_livestock | M | Livestock.head_count | as it is, 0 included
g2p.livestock.information | season | M | Livestock.season | CROP_SEASON
g2p.livestock.information | collected_gc | M | Livestock.collected_date |
g2p.livestock.information | collected_ec | M | Livestock.collected_date_ec | computed from collected_gc when empty
g2p.livestock.information | is_diseased | M | Livestock.is_diseased | yes/no
g2p.livestock.information | illness_type | M | Livestock.disease_type | distinct LIVESTOCK_DISEASE codes, unknown diseases reported as LIVESTOCK_DISEASE_OTHER_DISEASE
g2p.livestock.information | create_date | M | Livestock.created_at |
g2p.livestock.information | create_uid | M | Livestock.created_by | the user's login
g2p.livestock.information | write_date | M | Livestock.last_approved_at |

g2p.enumerator | name | M | Farmer.enumerator_name |
g2p.enumerator | enumerator_user_id | M | Farmer.enumerator_user_id |
g2p.enumerator | data_collection_date | M | Farmer.data_collection_date |
g2p.enumerator | enum_latitude | M | Farmer.enumerator_latitude |
g2p.enumerator | enum_longitude | M | Farmer.enumerator_longitude |
g2p.enumerator | enum_altitude | M | Farmer.enumerator_altitude |
g2p.enumerator | enum_accuracy | M | Farmer.enumerator_accuracy |
"""

_CODES = {"M": MIGRATED, "R": RECOMPUTED, "Y": NOT_YET, "N": NO_COLUMN, "W": WORKFLOW, "T": TECHNICAL}

# Odoo's bookkeeping columns on every model
COMMON_TECHNICAL = {"id", "create_uid", "write_uid", "create_date", "write_date", "__last_update", "display_name"}


def _parse():
    out = {}
    for line in _SOURCE.strip().splitlines():
        if not line.strip():
            continue
        model, name, code, targets, how = (part.strip() for part in line.split("|"))
        out[(model, name)] = {"status": _CODES[code],
                              "targets": [t.strip() for t in targets.split(",") if t.strip()],
                              "how": how}
    return out


SOURCE = _parse()


def source_status(model, name, modules) -> dict:
    """The map's entry for an Odoo field, or a default from where it comes from."""
    if (model, name) in SOURCE:
        return SOURCE[(model, name)]
    if name in COMMON_TECHNICAL:
        return {"status": TECHNICAL, "targets": [], "how": "Odoo bookkeeping"}
    if modules and set(modules) <= ODOO_MODULES:
        return {"status": TECHNICAL, "targets": [], "how": "an Odoo field (" + ", ".join(sorted(modules)) + ")"}
    return {"status": UNREVIEWED, "targets": [], "how": ""}


# -- the Gen2 side: columns not filled straight from a farmer profile field ------------------
_EVERY_REGISTER = {
    "internal_record_id": (DERIVED, "uuid5 of the Odoo record id: the same record always gets the same id"),
    "link_internal_record_id": (DERIVED, "the parent record: household, farmer or land"),
    "created_by": (DERIVED, "farmer profile's user who created the record (its login); "
                            "farmer-profile-migration when it has none"),
    "last_approved_by": (DERIVED, "farmer profile's user who last approved the farmer (the state's tracking); a "
                                  "household, member, phone, land or crop takes its farmer's; "
                                  "farmer-profile-migration when never approved"),
    "last_approved_at": (DERIVED, "when farmer profile last approved the farmer (the state's tracking), taken by its "
                                  "household, members, phones, lands and crops; never approved: the last change"),
    "record_status": (DERIVED, "the farmer's state: approved or update requested ACTIVE; draft, rejected or disabled "
                               "INACTIVE; archived ARCHIVED (decided 8 Dec 2026). Phones, lands and crops follow their "
                               "farmer; a household and its members are INACTIVE when the household is disabled or is a "
                               "group of another kind than Household, ARCHIVED when it is archived; otherwise ACTIVE "
                               "when one of its farmers is (a member archived in Gen1 is ARCHIVED)"),
    "record_name": (REGISTRY, "the registry's insert hook"),
    "search_text": (REGISTRY, "the registry's insert hook"),
    "country_code": (DERIVED, "ET"),
    "geo_code_hierarchy_json": (DERIVED, "built from the P-code with the pack's levels and values"),
}

# Columns farmer-registry added on 2 Dec 2026 (PR 374) and in Dec 2026 (PR 402, its "Data migration related fields"): a
# registry from before has not got them. The migration writes them where the registry has them. Where it has not, the
# typed answers of PR 374 are reported as dropped; those of PR 402 stay in farmer profile.
NEWER = {("Farmer", "other_woreda"), ("Farmer", "other_kebele"), ("Farmer", "other_language"),
         ("Farmer", "fin"), ("Farmer", "fayda_validated"), ("Farmer", "fayda_response"),
         ("Farmer", "foundational_id_status"), ("Farmer", "foundational_id_expiry_date"),
         # the fields the registry is adding for each ID (11 Dec 2026), and PR 408's FIN of a household member
         ("Farmer", "foundational_id_description"), ("Farmer", "fin_status"), ("Farmer", "fin_description"),
         ("Farmer", "fin_expiry_date"), ("Farmer", "rid_status"), ("Farmer", "rid_description"),
         ("Farmer", "rid_expiry_date"), ("Farmer", "legacy_farmer_id"), ("HouseholdMember", "fin"),
         # farmer-registry 1.0.6 (15 Dec 2026): a farmer who is not the head, how they are related to them
         ("Farmer", "relationship_to_head"), ("Farmer", "knows_exact_birth_date"),
         # NRLAIS on a land (1.0.6: nrlais_status, nrlais_checked_at); nrlais_response: no registry has it yet
         ("Land", "nrlais_status"), ("Land", "nrlais_checked_at"), ("Land", "nrlais_response"),
         ("Farmer", "import_sources"), ("Farmer", "is_orphan"), ("FarmerPhone", "date_collected"),
         # farmer-registry 1.0.7 (17 Dec 2026): the ODK member ID on the farmer as well
         ("Farmer", "odk_member_id"),
         # farmer-registry #516 (1.0.8, 18 Dec 2026): Fayda's answer for the RID
         ("Farmer", "rid_validated"), ("Farmer", "rid_response"),
         # farmer-registry #525 (1.0.10, 20 Dec 2026): and for the FIN
         ("Farmer", "fin_validated"), ("Farmer", "fin_response"),
         # farmer-registry #543 (Dec 2026): what is typed beside "Other" for a land's kebele, a cooperative and a union
         ("Land", "other_land_kebele"), ("MembershipDetails", "other_primary_cooperative"),
         ("MembershipDetails", "other_coop_union")}

TARGET = {
    ("Farmer", "functional_record_id"): (AFTER, "the registry's ID worker allocates it (FR- and 10 digits) from the queue the "
                                                "migration fills at the end; farmer profile's farmer_id is in legacy_farmer_id"),
    ("Household", "functional_record_id"): (AFTER, "the registry's ID worker allocates it from the queue the "
                                                   "migration fills at the end"),
    # Set by gen1-photos-to-garage's link step, after the load. AFTER keeps a later run of this
    # migration from writing over it (delta.plan leaves AFTER columns as the registry has them).
    ("Farmer", "record_image_document_id"): (AFTER, "the photo's Gen2 document, set by gen1-photos-to-garage "
                                                    "(link) after the load; empty for a farmer with no Gen2 photo"),
    ("Farmer", "consent_form"): (DERIVED, "yes for every migrated farmer (decided 14 Dec 2026): they consented when farmer "
                                         "profile registered them"),
    ("Farmer", "birth_date_ec"): (DERIVED, "birth_date in the Ethiopian calendar"),
    ("Farmer", "national_id_masked"): (DERIVED, "twelve * and the last four digits of foundational_id"),
    ("HouseholdMember", "birth_date_ec"): (DERIVED, "birth_date in the Ethiopian calendar"),
    ("Farmer", "phone_numbers"): (DERIVED, "the farmer's migrated phone numbers"),
    ("HouseholdMember", "phone_numbers"): (DERIVED, "the person's phone numbers, as on their Farmer record"),
    ("Farmer", "total_land_area"): (DERIVED, "the sum of the farmer's migrated lands"),
    ("Farmer", "total_land_owned_area"): (DERIVED, "the sum of the farmer's migrated lands"),
    ("Farmer", "total_land_rent_area"): (DERIVED, "the sum of the farmer's migrated lands"),
    ("Farmer", "total_land_crop_sharing_area"): (DERIVED, "the sum of the farmer's migrated lands"),
    ("Farmer", "land_ownership"): (DERIVED, "from the farmer's migrated lands"),
    ("Household", "household_head"): (DERIVED, "the head member's name"),
    ("HouseholdMember", "is_head"): (DERIVED, "from the membership kind"),
    ("Land", "unit"): (DERIVED, "HECTARE: farmer profile keeps hectares"),
    ("Land", "area_in_hectare"): (DERIVED, "land_size in hectares"),
    ("FarmerPhone", "phone_e164"): (DERIVED, "from the number"),
    ("FarmerPhone", "is_primary"): (DERIVED, "one primary number per farmer"),
    ("Crop", "planted_date_ec"): (DERIVED, "collected_ec, else planted_date in the Ethiopian calendar"),
}

# Produced after the rows are written: what the registry does for an approved record
AFTER_LOAD = [
    ("Functional ids (Household)", "g2p_functional_id_generation_queue",
     "queued at the end of the migration for records without one; the registry's ID worker allocates them. Not for "
     "farmers: their Farmer ID is Gen2's to give, later"),
    ("Completion scores (Farmer)", "g2p_completion_score_computation_queue",
     "queued at the end of the migration, one row per section; the registry's score worker computes them"),
    ("Record history", "g2p_register_history_*",
     "written by history.py: an approved farmer's changes from its approval on, from farmer profile's change log"),
]


def target_status(register, column, filled_from: list) -> tuple[str, str]:
    if register not in WRITTEN:
        return T_NOT_YET, "this register is not migrated yet"
    if (register, column) in TARGET:
        return TARGET[(register, column)]
    if column in _EVERY_REGISTER:
        return _EVERY_REGISTER[column]
    if filled_from:
        status = FILLED if any(SOURCE[s]["status"] == MIGRATED for s in filled_from) else (
            T_NOT_YET if any(SOURCE[s]["status"] == NOT_YET for s in filled_from) else DERIVED)
        return status, ""
    return ABSENT, "stays empty"


def sources_of(register, column) -> list:
    return [key for key, entry in SOURCE.items() if f"{register}.{column}" in entry["targets"]]
