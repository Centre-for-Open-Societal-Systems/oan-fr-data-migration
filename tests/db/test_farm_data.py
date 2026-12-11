"""Livestock, farm inputs and the IDs of a household member: what the health report counts and verify compares."""
import json

from farmer_profile.transform import record_id

ID_MEMBER_METRIC = "Gen1 IDs not carried: the person is not a farmer, and their member record has no column for the type"


def fill(world, not_a_farmer=False):
    """A household of two farmers, one alone; livestock and farm inputs for the first.
    not_a_farmer: the one in the household with them is not a farmer (verify does not compare such a household:
    it is always 'changed since the last run')."""
    world.farmers(3)
    world.household(900, 1, 2, *((3,) if not_a_farmer else ()))
    world.source("UPDATE res_partner SET first_name_amh = 'አበበ', first_name_other = 'Caalaa' WHERE id = 2")
    if not_a_farmer:
        world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 3")
    world.source("INSERT INTO g2p_livestock_information (id, partner_id, livestock_type, number_of_livestock, is_diseased) "
                 "VALUES (70, 1, 1, 4, 'yes'), (71, 1, 2, 0, 'no')")
    world.source("UPDATE res_partner SET do_you_use_fertilizer = 'yes', amount_fertilizer_utilized = 2.5 WHERE id = 1")
    world.source("INSERT INTO crop_water VALUES (1, 1)")


def test_verify_compares_livestock_farm_inputs_and_member_names(world):
    fill(world)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    code, out = world.verify()
    assert code == 0, out[-4000:]
    # a wrong head count, a wrong answer, a missing farm inputs record and a wrong member name are differences
    world.rows("UPDATE g2p_register_livestocks SET head_count = head_count + 1 WHERE internal_record_id = %s",
               record_id("livestock", 70))
    world.rows("UPDATE g2p_register_farm_inputs SET fertilizer_use = false WHERE internal_record_id = %s",
               record_id("farm_inputs", 1))
    world.rows("UPDATE g2p_register_household_members SET first_name_amharic = 'x' WHERE internal_record_id = %s",
               record_id("member", 900002))
    code, out = world.verify()
    assert code == 1, out[-4000:]
    text = (world.folder() / "summary.txt").read_text() + out
    for check in ("livestock head count = number_of_livestock", "farm inputs: fertilizer use",
                  "household member: Amharic first name"):
        assert check in text, (check, text[-4000:])
    world.rows("DELETE FROM g2p_register_farm_inputs")
    code, out = world.verify()
    assert code == 1 and "farm inputs: a record for a farmer who answered" in (world.folder() / "summary.txt").read_text() + out


def test_farm_input_values_are_counted_and_a_lost_one_is_reported(world):
    fill(world)
    world.migrate()
    world.health()
    assert world.measured("Values lost without a reason", "farm_inputs")[0] == 0
    world.rows("UPDATE g2p_register_farm_inputs SET amount_fertilizer_utilized = NULL")
    world.health()
    assert world.measured("Values lost without a reason", "farm_inputs")[0] == 1


def test_the_ids_a_household_member_has_no_column_for_are_counted(world):
    fill(world, not_a_farmer=True)
    world.source("INSERT INTO g2p_id_type VALUES (4, 'Mavuno Farmer ID')")
    # a farmer keeps hers; the person who is not a farmer has only a member record, with no column for either
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 3, 'RID-1'), (2, 3, 3, 'RID-3'), "
                 "(3, 3, 4, 'MV-3'), (4, 3, 2, '1111 2222 3333 4444')")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT rid FROM g2p_register_farmers WHERE internal_record_id = %s", record_id("farmer", 1)) == "RID-1"
    assert world.one("SELECT foundational_id FROM g2p_register_household_members WHERE internal_record_id = %s",
                     record_id("member", 900003)) == "1111222233334444"
    issues = world.rows("SELECT entity, odoo_id, value FROM migration.issue WHERE field = 'reg_ids' ORDER BY value")
    assert issues == [("household_member", "3", "Mavuno Farmer ID"), ("household_member", "3", "RID")]
    world.health()
    assert world.measured(ID_MEMBER_METRIC, "member")[0] == 2
    assert world.measured("Gen1 IDs not carried: their type has no Gen2 column", "farmer")[0] == 0


def test_migration_loads_psut_and_every_disease_code(world):
    world.farmers(1)
    world.source("INSERT INTO g2p_id_type VALUES (621, 'PSUT')")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 621, '00-AB 123')")
    world.source("INSERT INTO g2p_crop VALUES (621, 'Maize')")
    world.source("INSERT INTO g2p_crop_information (id, partner_id, crop, is_diseased) VALUES (621, 1, 621, 'yes')")
    world.source("INSERT INTO g2p_livestock_information (id, partner_id, livestock_type, is_diseased) "
                 "VALUES (622, 1, 1, 'yes')")
    world.source("INSERT INTO g2p_illness_type VALUES (621, 'Grey Leaf spot'), (622, 'MLND'), (623, 'Anthrax'), (624, 'Blackleg')")
    world.source("INSERT INTO g2p_crop_information_g2p_illness_type_rel VALUES (621, 621), (621, 622)")
    world.source("INSERT INTO g2p_illness_type_g2p_livestock_information_rel VALUES (622, 623), (622, 624)")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT psut FROM g2p_register_farmers") == "00-AB 123"
    assert set(world.one("SELECT disease_type FROM g2p_register_crops")) == {"grey_leaf_spot", "mlnd"}
    assert set(world.one("SELECT disease_type FROM g2p_register_livestocks")) == {"anthrax", "blackleg"}
    world.health()
    assert world.measured("PSUT IDs that arrived", "farmer")[0] == 1


def test_open_text_of_a_land_is_kept_whatever_list_the_form_offers(world):
    """Gen2's form offers Master Data lists for these three, and farmer profile has its own words: they are loaded as
    they are with nothing reported, and verify does not check them against the lists."""
    widgets = [{"widget-data-path": column, "widget-data-source": {"params": {"attribute_id": attribute}}}
               for column, attribute in (("current_land_use", "CURRENT_LAND_USE"), ("soil_fertility", "SOIL_FERTILITY"),
                                         ("means_of_acquisition", "MEANS_OF_ACQUISITION"),
                                         ("land_ownership_type", "LAND_OWNERSHIP_TYPE"))]
    world.rows("""INSERT INTO g2p_register_definitions (register_id, register_mnemonic, register_subject, register_description,
                    register_rank, functional_id_generation_required, register_purpose, has_image, dedup_is_enabled,
                    dedup_threshold_score, completion_score_required, outgest_applicable, requires_registrant_authentication)
                  VALUES ('r-land', 'Land', 'Lands', '', 3, false, 'REGISTER', false, false, 0, false, false, false)""")
    world.rows("""INSERT INTO g2p_register_sections (section_id, register_id, section_register_id, section_mnemonic,
                    is_core_section, documents_required, no_of_verifications_required, is_list, section_weightage,
                    cr_auto_approve_for_bene_portal, cr_auto_approve_for_agent_portal, cr_auto_approve_for_staff_portal,
                    cr_auto_approve_for_partner, section_ui_schema)
                  VALUES ('s1', 'r-land', 'r-land', 's', true, false, 0, false, 1, false, false, false, false, %s)""",
               json.dumps({"widgets": widgets}))
    try:
        world.farmers(1)
        world.source("UPDATE g2p_land_information SET current_land_use = 'Rain fed annual crops', soil_fertility = ' Average ', "
                     "means_of_acquisition = 'Gift'")
        code, out = world.migrate()
        assert code == 0, out[-3000:]
        assert world.rows("SELECT DISTINCT current_land_use, soil_fertility, means_of_acquisition FROM g2p_register_lands") == [
            ("Rain fed annual crops", " Average ", "Gift")]
        assert world.rows("SELECT field, value FROM migration.issue WHERE entity = 'land'") == []
        code, out = world.verify()
        assert code == 0, out[-3000:]
    finally:  # the world keeps the register definitions from one test to the next
        world.rows("DELETE FROM g2p_register_sections")
        world.rows("DELETE FROM g2p_register_definitions WHERE register_id = 'r-land'")


def test_what_gen1_has_for_the_registrys_data_migration_fields_is_read(world):
    """farmer-registry PR 402's fields: read from farmer profile, and a farmer with none of them is no change."""
    from farmer_profile import source
    world.farmers(2)
    bare = source.fingerprint(source.read(world.gen1, [1]))
    world.source("UPDATE res_partner SET is_orphan = 'no', registration_date = '2024-05-01' WHERE id = 2")
    world.source("INSERT INTO g2p_imported_record_source VALUES (1, '{\"en_US\": \"NMIS\"}'), (2, '{\"en_US\": \"8028\"}')")
    world.source("INSERT INTO g2p_res_partner_source_rel VALUES (2, 1), (2, 2)")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value, status, expiry_date, fayda_processed, "
                 "fayda_response_status, description) VALUES (9, 2, 1, '123456789012', 'valid', '2030-01-02', 'true', 'PROCESSED', 'ok')")
    world.source("UPDATE g2p_phone_number SET date_collected = '2025-03-04' WHERE partner_id = 2")
    got = source.read(world.gen1, [1, 2])
    one, two = got["farmers"]
    assert (one["is_orphan"], one["source_dbs"]) == (None, None) and (two["is_orphan"], two["source_dbs"]) == ("no", ["8028", "NMIS"])
    assert [(r["status"], str(r["expiry_date"]), r["fayda_processed"], r["fayda_response_status"], r["description"])
            for r in got["ids"]] == [("valid", "2030-01-02", "true", "PROCESSED", "ok")]
    assert [str(p["date_collected"]) for p in got["phones"]] == ["None", "2025-03-04"]
    # a record loaded before these were read has no fingerprint of them
    rows = source.read(world.gen1, [1])
    for part in rows.values():
        for row in part:
            for field in ("is_orphan", "source_dbs", "date_collected"):
                row.pop(field, None)
    assert source.fingerprint(rows) == bare
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert str(world.one("SELECT registration_date FROM g2p_register_household_members WHERE internal_record_id = %s",
                         record_id("member", "solo-2"))) == "2024-05-01"
    code, out = world.verify()
    assert code == 0, out[-3000:]


def test_a_fayda_ids_new_status_is_a_change(world):
    """Only the status of a Fayda ID changes in farmer profile: the next run loads that household again. Setting none,
    and the status of a membership, are no change."""
    from farmer_profile import source
    world.farmers(3)
    world.household(900, 1, 2)
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (9, 1, 2, '1111222233334444'), (10, 3, 2, '5555666677778888')")
    parts = lambda: source.fingerprint(source.read(world.gen1, [1, 2, 3]))  # noqa: E731
    before = parts()
    world.source("UPDATE g2p_reg_id SET status = '' WHERE id = 9")
    world.source("UPDATE g2p_group_membership SET status = 'inactive'")
    assert parts() == before
    world.source("UPDATE g2p_reg_id SET status = 'valid' WHERE id = 9")
    valid = parts()
    assert source.changed_parts(before, valid) == ["ids"]
    assert world.migrate()[0] == 0
    kept = "SELECT household_key, fingerprint::text FROM migration.household_progress ORDER BY 1"
    loaded = dict(world.rows(kept))
    world.source("UPDATE g2p_reg_id SET status = 'invalid' WHERE id = 9")
    assert source.changed_parts(valid, parts()) == ["ids"]
    assert world.migrate()[0] == 0
    again = dict(world.rows(kept))
    assert [key for key in loaded if loaded[key] != again[key]] == ["household-900"]
    if world.one("SELECT count(*) FROM information_schema.columns WHERE table_name = 'g2p_register_farmers' "
                 "AND column_name = 'foundational_id_status'"):
        assert world.one("SELECT foundational_id_status FROM g2p_register_farmers WHERE internal_record_id = %s",
                         record_id("farmer", 1)) == "invalid"
