"""health.py: where every record went, what is wrong, and that it says so without personal data."""
import openpyxl
import pytest


def groups(world, kind):
    from farmer_profile.health import GROUPS
    return {k: world.measured(label, kind)[0] for k, label in GROUPS.items() if world.measured(label, kind)[0]}


def workbook(world):
    folder = sorted((world.tmp / "out").glob("*-health*"))[-1]
    return openpyxl.load_workbook(folder / "health-report.xlsx")


def test_every_record_is_in_one_group(world):
    world.farmers(8)
    world.household(9001, 1, 2, 3)
    world.source("INSERT INTO g2p_group_membership (id, \"group\", individual, is_ended) VALUES (77, 9001, 4, true)")
    world.source("UPDATE res_partner SET active = false WHERE id = 6")  # archived: loaded ARCHIVED, with its records
    world.source("UPDATE res_partner SET birthdate = '20023-01-01' WHERE id = 7")
    world.source("UPDATE g2p_phone_number SET disabled = now() WHERE id = 8")
    world.source("INSERT INTO g2p_phone_number (id, partner_id, phone_no) VALUES (900, 1, '12')")
    world.farmers(1, 500)
    world.source("DELETE FROM g2p_land_information WHERE partner_id = 500")
    world.source("INSERT INTO g2p_crop_information (id, partner_id) VALUES (64, 1), (66, 500)")
    world.source("INSERT INTO g2p_livestock_information (id, partner_id, livestock_type, number_of_livestock) VALUES (70, 500, 1, 2)")
    world.source("UPDATE res_partner SET has_finance_access = 'no' WHERE id = 500")
    assert world.migrate()[0] == 3
    # in Gen1 since: a land of a migrated farmer, and a farmer
    world.source("INSERT INTO g2p_land_information (id, partner_id, total_land_area) VALUES (9999, 4, 2)")
    world.farmers(1, 600)
    code, out = world.health()
    assert code == 3, out[-3000:]  # a household failed
    assert groups(world, "farmer") == {"loaded": 8, "failed": 1, "not_reached": 1}
    assert groups(world, "household") == {"loaded": 1}
    assert groups(world, "member") == {"loaded": 3, "out_of_scope": 1}
    assert groups(world, "phone") == {"loaded": 7, "failed": 1, "left_out": 1, "out_of_scope": 1, "not_reached": 1}
    assert groups(world, "land") == {"loaded": 14, "failed": 2, "not_added": 1, "not_reached": 2}
    assert groups(world, "crop") == {"loaded": 2}  # a crop of a farmer with no land too
    assert groups(world, "livestock") == {"loaded": 1} and groups(world, "farm_inputs") == {"loaded": 1}
    for kind in ("farmer", "household", "member", "phone", "land", "crop", "livestock", "farm_inputs", "membership"):
        assert sum(groups(world, kind).values()) == world.measured("In Gen1", kind)[0]
    assert world.measured("Households that failed to load", "household") == (1, None, "RED")
    from farmer_profile.health import MADE
    assert world.measured(MADE, "household")[0] == 5 and world.measured(MADE, "land")[0] == 0
    sheet = workbook(world)["Reconciliation"]
    adds_up = [c.value for c in sheet[1]].index("Adds up")
    assert [r[adds_up].value for r in sheet.iter_rows(min_row=2, max_row=7)] == ["yes"] * 6
    assert sorted(world.rows("SELECT record_type, split_value, count FROM migration_report.measure WHERE metric = "
                             "'Out of scope, by reason' AND snapshot_id = (SELECT max(snapshot_id) FROM "
                             "migration_report.snapshot)")) == [
        ("member", "The membership has ended in Gen1", 1), ("phone", "The number is disabled in Gen1", 1)]


def test_a_record_that_disappeared_is_unexplained(world):
    world.farmers(3)
    world.migrate()
    world.rows("DELETE FROM g2p_register_lands WHERE land_id = 'L2-1'")
    code, out = world.health()
    assert code == 3 and "HEALTH: RED" in out
    assert world.measured("Unexplained", "land") == (1, 6, "RED")


def test_a_record_never_loaded_is_unexplained(world):
    """Its household is in and unchanged, and nothing says why it is not."""
    world.farmers(3)
    world.migrate()
    world.rows("DELETE FROM g2p_register_lands WHERE land_id = 'L2-1'")
    world.rows("DELETE FROM migration.migrated_record WHERE kind = 'land' AND odoo_id = 21")
    assert world.health()[0] == 3
    assert world.measured("Unexplained", "land")[0] == 1


BREAKS = {
    "head": ("UPDATE g2p_register_household_members SET is_head = false WHERE first_name = 'Abebe1'",
             "Households without exactly one head", ""),
    "phone": ("UPDATE g2p_register_farmer_phones SET is_primary = false WHERE phone_number = '911000001'",
              "Farmers with phones, and not exactly one primary", ""),
    "link": ("UPDATE g2p_register_crops SET link_internal_record_id = 'nowhere'", "Crops without their farmer", ""),
    "both ids": ("DELETE FROM migration.migrated_record WHERE kind = 'phone' AND odoo_id = 2",
                 "Migrated records with both IDs saved", "phone"),
    "farmer id": ("UPDATE g2p_register_farmers SET legacy_farmer_id = 'FR-X' WHERE first_name = 'Abebe2'",
                  "Gen1 Farmer IDs kept in legacy_farmer_id", "farmer"),
    "last run": ("UPDATE migration.run SET status = 'STOPPED'", "Last run completed", ""),
}


@pytest.mark.parametrize("what", BREAKS)
def test_each_blocking_check_turns_red(world, what):
    world.farmers(3)
    world.source("INSERT INTO g2p_crop_information (id, partner_id) VALUES (64, 1)")
    world.source("UPDATE res_partner SET farmer_id = 'FR-0000000002' WHERE id = 2")
    world.migrate()
    sql, metric, kind = BREAKS[what]
    assert world.measured(metric, kind)[2] == "GREEN"  # as measured after the load
    world.rows(sql)
    code, out = world.health()
    assert code == 3, out[-2000:]
    assert world.measured(metric, kind)[2] == "RED"


def test_it_is_not_green_before_verify(world):
    world.farmers(3)
    assert world.migrate()[0] == 0
    values = "Values matching Gen1 (verify)"
    assert world.measured(values)[2] == "NOT CHECKED"
    assert world.one("SELECT overall FROM migration_report.snapshot") == "AMBER"
    assert world.verify("--limit", "1")[0] == 0   # not everything: does not count
    assert world.health()[0] == 0 and world.measured(values)[2] == "NOT CHECKED"
    assert world.verify()[0] == 0
    assert world.health()[0] == 0
    count, total, result = world.measured(values)
    assert result == "GREEN" and count == total > 0
    # what is wrong now is red
    world.rows("UPDATE g2p_register_farmers SET first_name = 'X' WHERE first_name = 'Abebe2'")
    assert world.verify()[0] == 1
    assert world.health()[0] == 3 and world.measured(values)[2] == "RED"
    # a later load: what verify said is of before it
    world.farmers(1, 600)
    world.migrate()
    assert world.health()[0] == 0 and world.measured(values)[2] == "NOT CHECKED"


def test_numbers(world):
    world.farmers(6)
    world.source("UPDATE res_partner SET farmer_id = 'FR-0000000001' WHERE id = 1")
    world.migrate()
    farmer = "(SELECT internal_record_id FROM g2p_register_farmers WHERE first_name = '{}')"
    # every farmer is queued for a Gen2 Farmer ID (a farmer with a Gen1 one too) and shows TEMP- until it has one
    assert world.one("SELECT count(*) FROM g2p_functional_id_generation_queue WHERE register_id = 'r-f'") == 6
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE functional_record_id NOT LIKE 'TEMP-%'") == 0
    # Gen2's worker gives Abebe2 its number; Abebe3's request failed; the others wait
    world.rows(f"UPDATE g2p_register_farmers SET functional_record_id = 'FR-9' WHERE internal_record_id = {farmer.format('Abebe2')}")
    for name, state in (("Abebe2", "COMPLETED"), ("Abebe3", "FAILED")):
        world.rows(f"UPDATE g2p_functional_id_generation_queue SET id_allocation_status = '{state}' "
                   f"WHERE internal_record_id = {farmer.format(name)}")
    world.health()
    got = {w: world.measured(f"Farmer numbers{w}", "farmer")[0]
           for w in (" not queued", " generated by Gen2", " waiting", " failed")}
    assert got == {" not queued": 0, " generated by Gen2": 1, " waiting": 4, " failed": 1}
    assert world.measured("Farmer numbers failed", "farmer")[2] == "AMBER"
    assert world.measured("Household numbers waiting", "household")[0] == 6


def test_a_farmer_id_two_farmers_have_holds_nothing_back(world):
    """The Gen2 Farmer ID is Gen2's to give: a Gen1 Farmer ID two people have is kept for both, in legacy_farmer_id."""
    world.farmers(3)
    world.source("UPDATE res_partner SET farmer_id = 'FR-0000000002' WHERE id IN (2, 3)")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE legacy_farmer_id = 'FR-0000000002'") == 2


def test_lost_values_and_shared_ids(world):
    world.farmers(6)
    world.source("UPDATE res_partner SET martial_status = 'married', state = CASE WHEN id = 1 THEN 'rejected' ELSE 'approved' END")
    world.source("UPDATE res_partner SET martial_status = 'unheard of' WHERE id = 3")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 2, '1111 2222 3333 4444'), "
                 "(2, 2, 2, '1111222233334444'), (3, 3, 1, '2222 2222 2222'), (4, 3, 2, '3333333333333333')")
    world.migrate()
    married = ("Values that arrived", "farmer", "martial_status -> marital_status")
    assert world.measured(*married) == (5, 6, "INFO")          # one left empty, with a reason
    assert world.measured("Values lost without a reason", "farmer")[0] == 0
    assert world.measured("Farmers sharing a Fayda ID with another migrated farmer", "farmer") == (2, None, "AMBER")
    # none on a registry with a FIN field
    fin = world.one("SELECT count(*) FROM information_schema.columns WHERE table_name = 'g2p_register_farmers' AND column_name = 'fin'")
    assert world.measured("FINs (UID) not carried: Gen2 has no field for them", "farmer")[0] == 1 - fin
    # a rejected farmer is not approved: INACTIVE in Gen2 (issue #10)
    # rejected is no inactive record (10 Dec 2026): a rejected submission of the farmer intake form
    assert world.measured("Gen1 status to Gen2 status", "farmer", "rejected -> REJECTED (farmer intake form)")[0] == 1
    assert world.measured("Gen1 status to Gen2 status", "farmer", "approved -> ACTIVE")[0] == 5
    world.rows("UPDATE g2p_register_farmers SET marital_status = NULL WHERE first_name = 'Abebe2'")
    # a farmer registered in Gen2 itself with farmer 3's FAN (the Fayda ID farmer 3 carries), and one edited there
    world.rows("INSERT INTO g2p_register_farmers SELECT (jsonb_populate_record(NULL::g2p_register_farmers, to_jsonb(f) || "
               "'{\"internal_record_id\": \"new\", \"created_by\": \"staff\", \"functional_record_id\": null, "
               "\"foundational_id\": \"3333333333333333\"}')).* FROM g2p_register_farmers f WHERE first_name = 'Abebe6'")
    world.rows("UPDATE g2p_register_farmers SET marital_status = NULL WHERE first_name = 'Abebe5'")
    world.edited("farmers", "first_name = 'Abebe5'")
    world.health()
    assert world.measured("Values lost without a reason", "farmer") == (1, None, "AMBER")
    assert world.measured("Farmers sharing a Fayda ID with a farmer already in Gen2", "farmer")[0] == 1
    assert world.measured("Edited in Gen2 since (not compared)", "farmer")[0] == 1


def test_a_reason_counts_only_for_a_record_that_is_compared(world):
    """Farmer 1's value was left out with a reason, and the farmer was edited in Gen2 since, so it is not
    compared. Farmer 2's value is lost without a reason. Farmer 1's reason must not cancel that loss."""
    world.farmers(3)
    world.source("UPDATE res_partner SET martial_status = 'married'")
    world.source("UPDATE res_partner SET martial_status = 'unheard of' WHERE id = 1")
    world.migrate()
    world.edited("farmers", "first_name = 'Abebe1'")
    world.rows("UPDATE g2p_register_farmers SET marital_status = NULL WHERE first_name = 'Abebe2'")
    world.health()
    assert world.measured("Values lost without a reason", "farmer") == (1, None, "AMBER")


def test_required_fields(world):
    world.rows("""INSERT INTO g2p_register_sections (section_id, register_id, section_register_id, section_mnemonic,
                    is_core_section, documents_required, no_of_verifications_required, is_list, section_weightage,
                    cr_auto_approve_for_bene_portal, cr_auto_approve_for_agent_portal, cr_auto_approve_for_staff_portal,
                    cr_auto_approve_for_partner, section_ui_schema)
                  VALUES ('s1', 'r-f', 'r-f', 's', true, false, 0, false, 1, false, false, false, false, %s)""",
               '{"widgets": [{"widget-required": true, "widget-data-path": "marital_status"}, '
               '{"widget-required": true, "widget-data-path": "first_name"}, {"widget-data-path": "gender"}]}')
    world.farmers(3)
    world.migrate()
    assert world.measured("Required by Gen2's forms, and empty", "farmer", "marital_status")[:2] == (3, 3)
    assert world.measured("Required by Gen2's forms, and empty", "farmer", "first_name")[:2] == (0, 3)
    assert world.rows("SELECT 1 FROM migration_report.measure WHERE split_value = 'gender' AND metric LIKE 'Required%'") == []


def test_values_added_as_other(world):
    world.farmers(2)
    world.source("INSERT INTO g2p_hh_income VALUES (1, 'Crop Production'), (2, 'Bee keeping')")
    world.source("INSERT INTO g2p_hh_income_res_partner_rel VALUES (1, 1), (1, 2)")
    world.source("INSERT INTO g2p_crop VALUES (1, 'Teff')")
    world.source("INSERT INTO g2p_illness_type VALUES (1, 'Something new')")
    world.source("INSERT INTO g2p_crop_information (id, partner_id, crop, is_diseased) VALUES (1, 2, 1, 'yes')")
    world.source("INSERT INTO g2p_crop_information_g2p_illness_type_rel VALUES (1, 1)")
    world.migrate()
    world.health()
    metric = "Added as Other: Gen2 has no code for the value"
    assert world.measured(metric, "", None)[0] == 2 and world.measured(metric, "", None)[2] == "INFO"
    assert world.measured(metric, "farmer", "hh_income")[0] == 1
    assert world.measured(metric, "crop", "illness_type")[0] == 1
    assert world.rows("SELECT 1 FROM migration_report.measure WHERE metric LIKE 'Left empty: no Gen2 code%%' "
                      "AND split_value = 'hh_income'") == []


def test_people_who_are_not_farmers_are_household_members_only(world):
    """#28 and #32: someone who answered no to "Are you a farmer?", or did not answer (only a yes is a farmer), has a
    member record with their details, and no Farmer record; every person is counted once."""
    from farmer_profile.transform import record_id
    world.farmers(4)
    world.household(900, 1, 2)
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 2")  # in a household
    world.source("UPDATE res_partner SET is_farmer = NULL WHERE id = 4")  # alone, not answered: not migrated
    world.source("UPDATE res_partner SET is_farmer = 'yes', martial_status = 'married' WHERE id = 1")
    world.source("UPDATE res_partner SET martial_status = 'married' WHERE id = 2")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 2, 2, '1111 2222 3333 4444')")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert {o for (o,) in world.rows("SELECT odoo_id FROM migration.migrated_record WHERE kind = 'farmer'")} == {1, 3}
    member = world.rows("SELECT foundational_id, marital_status, phone_numbers::text FROM g2p_register_household_members "
                        "WHERE internal_record_id = %s", record_id("member", 900002))[0]
    assert member[:2] == ("1111222233334444", "married") and "0911000002" in member[2].replace("+251", "0")
    # the head's member record has the same details as their Farmer record
    assert world.rows("SELECT m.marital_status, m.phone_numbers::text = f.phone_numbers::text FROM "
                      "g2p_register_household_members m, g2p_register_farmers f WHERE m.internal_record_id = %s "
                      "AND f.internal_record_id = %s", record_id("member", 900001), record_id("farmer", 1)) == [("married", True)]
    assert world.one("SELECT count(*) FROM g2p_register_lands") == 4  # farmers 1 and 3: the others' are left out
    code, out = world.verify()
    assert code == 0, out[-4000:]
    world.health()
    # 4 is not a farmer and in no household: nothing to be a member of, so not migrated and not counted
    assert world.measured("People: in Gen2 once, as a Farmer or a household member", "person") == (3, 3, "GREEN")
    assert world.measured("Farmers (a farmer: yes): Farmer records", "person") == (2, 2, "GREEN")
    assert world.measured("Not farmers (a farmer: no or not answered): household members only", "person") == (1, 1, "GREEN")
    assert world.measured("Farmer records of people who are not farmers", "farmer")[::2] == (0, "GREEN")
    assert groups(world, "farmer") == {"loaded": 2, "out_of_scope": 2}
    assert groups(world, "phone") == {"loaded": 2, "out_of_scope": 2}
    # what Gen2 keeps on a Farmer record is not expected for someone who is not a farmer (#69): the load skips it
    # and says so, and the health report does not count it as left out
    assert groups(world, "land") == {"loaded": 4, "out_of_scope": 4}
    assert world.measured("Lands and crops left out: not a farmer")[0] == 4
    assert world.measured("Values lost without a reason", "member")[::2] == (0, "GREEN")
    # a Farmer record of someone who is not a farmer blocks sign-off
    world.rows("UPDATE g2p_register_farmers SET is_farmer = false WHERE internal_record_id = %s", record_id("farmer", 3))
    world.health()
    assert world.measured("Farmer records of people who are not farmers", "farmer")[::2] == (1, "RED")


def test_what_gen2_keeps_on_a_farmer_is_not_expected_for_someone_who_is_not_one(world):
    """#69: the load skips the lands, crops, livestock, farm inputs and membership answers of a person who is not a
    farmer, and says so. The health report does not count those as left out: they are out of scope, with the reason."""
    world.farmers(3)
    world.household(900, 1, 2, 3)
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 3")
    world.source("INSERT INTO g2p_crop VALUES (621, 'Maize') ON CONFLICT DO NOTHING")  # another test may have it
    for person in (1, 3):  # a farmer and someone who is not one, each with one of everything
        world.source("INSERT INTO g2p_crop_information (id, partner_id, crop) VALUES (%s, %s, 621)" % (700 + person, person))
        world.source("INSERT INTO g2p_livestock_information (id, partner_id, livestock_type) VALUES (%s, %s, 1)" % (700 + person, person))
        world.source("UPDATE res_partner SET do_you_use_fertilizer = 'yes', amount_fertilizer_utilized = 2.5, "
                     "is_member_of_primary_cooperative = 'yes', primary_cooperatives = 1 WHERE id = %s" % person)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    # the load skipped the person's records and reported each skip
    skipped = {e for (e,) in world.rows("SELECT DISTINCT entity FROM migration.issue WHERE severity = 'skipped'")}
    assert {"crop", "livestock", "membership"} <= skipped, skipped
    world.health()
    for kind in ("land", "crop", "livestock", "farm_inputs", "membership"):
        found = groups(world, kind)
        assert found.get("out_of_scope") and found.get("loaded") and "left_out" not in found, (kind, found)
    reasons = {(k, r) for k, r in world.rows("SELECT record_type, split_value FROM migration_report.measure WHERE "
                                             "metric = 'Out of scope, by reason' AND split_by = 'Why'")}
    for kind in ("land", "crop", "livestock", "farm_inputs", "membership"):
        assert any(k == kind and "Not a farmer in Gen1" in r for k, r in reasons), (kind, reasons)


def test_no_personal_data(world):
    world.farmers(6)
    world.source("UPDATE res_partner SET farmer_id = 'FR-0000000002' WHERE id IN (2, 3)")
    world.source("INSERT INTO g2p_phone_number (id, partner_id, phone_no) VALUES (900, 1, '0911-bad-55')")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 1, '1234 5678 9012'), (2, 4, 1, '1234 5678 9012')")
    world.source("UPDATE res_partner SET martial_status = 'secret value' WHERE id = 5")
    world.migrate()
    world.verify()
    world.health()
    stored = " ".join(str(v) for row in world.rows("SELECT area, metric, record_type, split_by, split_value, target FROM "
                                                   "migration_report.measure") for v in row)
    shown = " ".join(str(c.value) for ws in workbook(world) for row in ws.iter_rows() for c in row)
    for secret in ("Abebe", "Kebede", "0911", "911000", "bad-55", "1234", "FR-0", "secret", "solo-", "already exists"):
        assert secret not in stored, secret
        assert secret not in shown, secret


def test_the_workbooks(world):
    world.farmers(3)
    world.migrate()
    wb = openpyxl.load_workbook(world.folder() / "migration-report.xlsx")
    assert wb.sheetnames[0] == "Health" and wb["Health"]["B2"].value == "AMBER"
    assert any(r[2].value == "Values matching Gen1 (verify)" and r[1].value == "NOT CHECKED" for r in wb["Health"].iter_rows())
    assert "HEALTH: AMBER" in (world.folder() / "summary.txt").read_text()
    world.health()
    wb = workbook(world)
    assert wb.sheetnames == ["Summary", "Overview", "Reconciliation", "Run health", "Quality", "IDs", "By region, source and status", "Trend", "Guide"]
    assert wb["Trend"].max_column == 3 + 2  # the load's own, and this one
    # a dry run measures nothing
    world.migrate("--all", "--dry-run")
    wb = openpyxl.load_workbook(world.folder() / "migration-report.xlsx")
    assert wb.sheetnames[0] == "Health" and wb["Health"]["A2"].value.startswith("Measured after a load")
    assert world.one("SELECT count(*) FROM migration_report.snapshot") == 2


def test_a_report_that_fails_does_not_fail_the_load(world):
    world.rows("CREATE SCHEMA migration_report; CREATE TABLE migration_report.snapshot (something_else int)")
    world.farmers(3)
    code, out = world.migrate()
    assert code == 0 and "the load is not affected" in out, out[-2000:]
    assert world.counts()["farmers"] == 3 and world.statuses() == ["COMPLETED"]
    wb = openpyxl.load_workbook(world.folder() / "migration-report.xlsx")
    assert wb["Health"]["A2"].value.startswith("The health could not be measured")


def test_only_a_run_over_every_farmer_measures(world):
    """The health is the whole migration's: a run over some farmers does not take the time to measure it."""
    world.farmers(3)
    world.migrate("--ids", "1")
    assert world.one("SELECT to_regclass('migration_report.snapshot')") is None
    wb = openpyxl.load_workbook(world.folder() / "migration-report.xlsx")
    assert wb["Health"]["A2"].value.startswith("Not measured: this run covered only some farmers")
    world.migrate()
    assert world.one("SELECT count(*) FROM migration_report.snapshot WHERE taken_by = 'migrate'") == 1


def test_nothing_migrated_yet(world):
    code, out = world.health()
    assert code == 1 and "nothing has been migrated yet" in out


def test_it_does_not_depend_on_who_created_or_approved(world):
    """Issues 4, 6 and 7: created_by and last_approved_by become Gen1's, and the Fayda ID loses its spaces."""
    from farmer_profile.health import HISTORY_REQUESTS, HISTORY_VERSIONS, HISTORY_ZERO, IDS, QUALITY, RECONCILIATION, RUNS
    world.farmers(6)
    world.household(9001, 1, 2)
    world.source("UPDATE res_partner SET martial_status = 'married', farmer_id = CASE WHEN id = 1 THEN 'FR-0000000001' END")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 1, '1234 5678 9012'), "
                 "(2, 2, 1, '1234 5678 9012'), (3, 3, 2, '3333333333333333'), (4, 4, 1, '1111 1111 1111'), "
                 "(5, 4, 2, '4444444444444444')")
    world.migrate()
    world.edited("farmers", "first_name = 'Abebe6'")

    def measures():
        assert world.health()[0] == 0
        return sorted(world.rows(
            "SELECT area, metric, record_type, split_by, split_value, count, total, result FROM migration_report.measure "
            "WHERE area = ANY(%s) AND snapshot_id = (SELECT max(snapshot_id) FROM migration_report.snapshot) "
            "AND metric NOT LIKE 'Last run: %%' AND metric <> ALL(%s)", [RECONCILIATION, RUNS, QUALITY, IDS],
            # a history row put in below makes history.py "have run": its own checks are not what this is about
            ["Gen1 changes archived", "Gen1 change lines archived", HISTORY_REQUESTS, HISTORY_VERSIONS, *HISTORY_ZERO]))
    before = measures()
    assert world.measured("Edited in Gen2 since (not compared)", "farmer")[0] == 1
    assert world.measured("Fayda IDs (FAN) that arrived", "farmer") == (2, 2, "GREEN")
    for t in ("farmers", "households", "household_members", "farmer_phones", "lands", "crops", "livestocks", "farm_inputs",
              "membership_details"):
        world.rows(f"UPDATE g2p_register_{t} SET created_by = 'Gen1 clerk', last_approved_by = 'Gen1 approver'")
    world.rows("UPDATE g2p_register_farmers SET foundational_id = replace(foundational_id, ' ', '')")
    # Gen1's history, brought by the migration and recorded as its own, is not an edit
    world.edited("farmers", "first_name = 'Abebe2'")
    world.rows("INSERT INTO migration.history_version (history_record_id, register, internal_record_id, household_key, "
               "version, run_id) SELECT h.history_record_id, 'Farmer', h.internal_record_id, 'household-9001', 'change', "
               "'test' FROM g2p_register_history_farmers h JOIN g2p_register_farmers f USING (internal_record_id) "
               "WHERE f.first_name = 'Abebe2'")
    assert measures() == before
    # and it still sees what is wrong
    world.rows("UPDATE g2p_register_household_members SET is_head = false WHERE first_name = 'Abebe1'")
    world.rows("DELETE FROM migration.migrated_record WHERE kind = 'phone' AND odoo_id = 2")
    assert world.health()[0] == 3
    assert world.measured("Households without exactly one head")[2] == "RED"
    assert world.measured("Migrated records with both IDs saved", "phone")[2] == "RED"


def test_the_overview_says_what_to_do_and_where(world):
    """Every problem on the Overview has its meaning and leads to the cell that holds its number."""
    from farmer_profile.health_guide import GUIDE
    world.farmers(7)
    world.source("UPDATE g2p_phone_number SET disabled = now() WHERE partner_id = 7")  # out of scope: a disabled number
    world.source("UPDATE res_partner SET birthdate = '20023-01-01' WHERE id = 3")
    world.source("INSERT INTO g2p_phone_number (id, partner_id, phone_no) VALUES (900, 1, '12')")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 2, '1111 2222 3333 4444'), (2, 2, 2, '1111222233334444')")
    world.migrate()
    world.rows("DELETE FROM g2p_register_lands WHERE land_id = 'L2-1'")
    assert world.health()[0] == 3
    wb = workbook(world)
    ws = wb["Overview"]
    header = next(r for r in ws.iter_rows() if r[0].value == "Metric")
    at = {c.value: c.column for c in header}
    problems = [r for r in ws.iter_rows(min_row=header[0].row + 1) if r[1].value in ("RED", "AMBER", "NOT CHECKED") and r[6].value]
    assert {"Unexplained", "Households that failed to load", "Farmers sharing a Fayda ID with another migrated farmer"} <= \
        {r[0].value for r in problems}
    assert [r[1].value for r in problems] == sorted((r[1].value for r in problems), key=["RED", "NOT CHECKED", "AMBER"].index)
    for r in problems:
        sheet, cell = r[at["Where"] - 1].value.rsplit(", ", 1)
        count = r[at["Count"] - 1].value
        shown = wb[sheet][cell].value
        if r[0].value == "Loaded, of what should be":
            assert shown == round(100 * count / r[at["Out of"] - 1].value, 1)
        else:
            assert shown == count, (r[0].value, sheet, cell)
        assert r[at["What it means"] - 1].value
    assert any("verify has not run" in str(r[1].value) for r in ws.iter_rows(max_row=6))
    # every metric is explained
    metrics = {m for (m,) in world.rows("SELECT DISTINCT metric FROM migration_report.measure WHERE area <> 'Verify'")}
    assert not metrics - set(GUIDE)
    # ... and every metric explained is measured: Guide, sheets and document have the same ones, by the same names
    from farmer_profile.health_guide import AREA, CHECKS
    assert metrics == set(GUIDE)
    rows = {r[0].value: r for r in wb["Guide"].iter_rows()}
    assert set(GUIDE) <= set(rows)
    for metric in GUIDE:
        sheet = wb[AREA[metric]]
        assert metric in {c.value for row in sheet.iter_rows() for c in row}, (metric, AREA[metric])
    # what has a target, what it is and whether it blocks: as measured
    measured = {}
    for metric, target, blocking, n in world.rows(
            "SELECT metric, target, blocking, count(*) FROM migration_report.measure WHERE result <> 'INFO' AND snapshot_id = "
            "(SELECT max(snapshot_id) FROM migration_report.snapshot) GROUP BY 1, 2, 3"):
        measured[metric] = (target, blocking, n)
    assert measured == CHECKS
    # what needs attention comes first
    results = [r[0].value for r in wb["Quality"].iter_rows(min_row=2)]
    assert results == sorted(results, key=["RED", "NOT CHECKED", "AMBER", "INFO", "GREEN"].index)


def test_the_document_has_every_metric_as_the_guide_has_it():
    from pathlib import Path

    from farmer_profile import health_guide
    text = (Path(__file__).resolve().parents[2] / "docs" / "quality-assessment" / "reading-the-reports.md").read_text()
    for area in health_guide.ABOUT:
        assert health_guide.markdown(area) in text, area
    assert health_guide.areas_markdown() in text


def test_the_overview_counts_checks(world):
    """Every area has a fixed number of checks: its colours add up to it. INFO metrics are not checks."""
    world.farmers(3)
    world.source("INSERT INTO g2p_crop_information (id, partner_id) VALUES (64, 1)")
    world.migrate()
    world.health()
    ws = workbook(world)["Overview"]
    rows = {r[0].value: [c.value for c in r] for r in ws.iter_rows() if r[0].value in (
        "Reconciliation", "Run health", "Quality", "IDs", "Total")}
    assert {k: v[6] for k, v in rows.items()} == {"Reconciliation": 49, "Run health": 9, "Quality": 36, "IDs": 23, "Total": 117}
    for v in rows.values():
        assert sum(v[2:6]) == v[6]


def test_draft_rejected_and_disabled_farmers_are_in_scope(world):
    world.farmers(4)
    world.source("UPDATE res_partner SET state = 'draft' WHERE id = 1")
    world.source("UPDATE res_partner SET state = 'rejected' WHERE id = 2")
    world.source("UPDATE res_partner SET disabled = now() WHERE id = 3")
    world.migrate()
    assert groups(world, "farmer") == {"loaded": 4}


def test_fayda_ids_are_counted_in_gen1_for_farmers_and_members(world):
    """A valid FAN (16 digits) and a valid FIN (12) must arrive, each in its field; one that is not is left out, and both
    block sign-off."""
    world.farmers(5)
    world.household(900, 1, 5)
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 5")  # a member only
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 2, '1111 1111 1111 1111'), "
                 "(2, 2, 2, '12345'), (3, 3, 2, '3333333333333333'), (4, 5, 2, '9999 9999 9999 9999'), "
                 "(5, 4, 1, '1234 5678 9012')")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    arrived, fins = "Fayda IDs (FAN) that arrived", "FINs (UID) that arrived"
    left_out = "Gen1 Fayda IDs left out: not 16 digits (FAN) or 12 (FIN)"
    code, out = world.health()
    assert code == 3, out[-3000:]  # the ID of farmer 2 is not a Fayda ID: red until it is put right in Gen1
    assert world.measured(arrived, "farmer") == (2, 2, "GREEN")
    assert world.measured(arrived, "member") == (3, 3, "GREEN")
    assert world.measured(left_out, "farmer") == (1, 4, "RED")
    assert world.measured(left_out, "member") == (1, 5, "RED")
    for kind, table in (("farmer", "farmers"), ("member", "household_members")):  # farmer 4's, where the registry has the field
        has = world.one("SELECT count(*) FROM information_schema.columns WHERE column_name = 'fin' AND table_name = %s",
                        f"g2p_register_{table}")
        assert world.measured(fins, kind) == (has, has, "GREEN")
        assert world.measured("FINs (UID) not carried: Gen2 has no field for them", kind)[0] == 1 - has
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE length(foundational_id) <> 16") == 0
    # a valid ID that did not arrive is red too, for a farmer and for a member
    world.rows("UPDATE g2p_register_farmers SET foundational_id = NULL WHERE first_name = 'Abebe1'")
    world.rows("UPDATE g2p_register_household_members SET foundational_id = NULL WHERE first_name = 'Abebe5'")
    world.health()
    assert world.measured(arrived, "farmer") == (1, 2, "RED")
    assert world.measured(arrived, "member") == (2, 3, "RED")


def test_yes_no_and_many_valued_answers_are_counted(world):
    """#55: a yes/no answer (a no is an answer) or a many-valued answer that is missing in Gen2 is reported."""
    from farmer_profile.transform import record_id
    world.farmers(3)
    world.source("UPDATE res_partner SET do_you_use_fertilizer = CASE WHEN id = 3 THEN 'yes' ELSE 'no' END, "
                 "access_to_machinery = 'no'")
    world.source("INSERT INTO crop_water VALUES (1, 1), (1, 2), (2, 1), (3, 2)")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    world.health()
    fertilizer = ("Values that arrived", "farm_inputs", "do_you_use_fertilizer -> fertilizer_use")
    water = ("Values that arrived", "farm_inputs", "crop_water_sources -> water_sources")
    assert world.measured(*fertilizer)[:2] == (3, 3) and world.measured(*water)[:2] == (3, 3)
    assert world.measured("Values lost without a reason", "farm_inputs")[::2] == (0, "GREEN")
    # farmer 1's "no" and farmer 2's water sources are gone in Gen2: one value each is lost, and nothing says why
    world.rows("UPDATE g2p_register_farm_inputs SET fertilizer_use = NULL WHERE link_internal_record_id = %s",
               record_id("farmer", 1))
    world.rows("UPDATE g2p_register_farm_inputs SET water_sources = NULL WHERE link_internal_record_id = %s",
               record_id("farmer", 2))
    world.health()
    assert world.measured(*fertilizer)[:2] == (2, 3) and world.measured(*water)[:2] == (2, 3)
    assert world.measured("Values lost without a reason", "farm_inputs")[::2] == (2, "AMBER")


def test_a_number_the_farmer_has_twice_loses_nothing(world):
    """The second row of a number is skipped, not dropped: the number is in Gen2 once, and the row is accounted for."""
    world.farmers(1)
    world.source("INSERT INTO g2p_phone_number (id, partner_id, phone_no, phone_type) VALUES (900, 1, '+251911000001', 'other')")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    world.health()
    assert groups(world, "phone") == {"loaded": 1, "left_out": 1}
    assert world.rows("SELECT severity FROM migration.issue WHERE entity = 'phone' AND odoo_id = '900'") == [("skipped",)]
    assert world.measured("Phone numbers merged: the farmer has it already")[0] == 1
    assert world.measured("Values lost without a reason", "phone")[::2] == (0, "GREEN")


def test_photos_and_documents_are_counted_in_gen1_and_gen2(world):
    """Photos and documents: Gen1's against Gen2's, and nothing is measured until the tools have written their maps."""
    from farmer_profile.health import DOCUMENTS, DOCUMENTS_NOT_IMAGES, PHOTOS, PHOTOS_BY_DECISION
    from farmer_profile.transform import record_id
    world.farmers(3)
    # three photos kept in Odoo's filestore; a land certificate, a farmer's image and a farmer's PDF
    world.source("INSERT INTO ir_attachment (res_model, res_field, res_id, store_fname, file_size) "
                 "SELECT 'res.partner', 'image_1920', i, 'ab/cd' || i, 1000 FROM generate_series(1, 3) i")
    world.source("INSERT INTO storage_file (id, name, mimetype, registrant_id) VALUES (1, 'cert', 'image/jpeg', NULL), "
                 "(2, 'id', 'image/png', 1), (3, 'letter', 'application/pdf', 2)")
    world.source("UPDATE g2p_land_information SET land_certificate = 1 WHERE id = 11")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    world.health()
    assert world.measured(PHOTOS, "farmer")[2] == "NOT CHECKED"
    assert {world.measured(DOCUMENTS, k)[2] for k in ("land", "farmer")} == {"NOT CHECKED"}
    # the tools have run: the maps have rows. Gen2 has two of the three photos, the land's certificate and the farmer's image
    world.rows("CREATE TABLE IF NOT EXISTS g2p_registry_documents (document_id text PRIMARY KEY, document_store_id text, "
               "bucket text, source_filename text, created_by text, created_at timestamp)")
    world.rows("CREATE TABLE IF NOT EXISTS g2p_register_section_documents (internal_record_id text, document_id text, "
               "section_id text, label text)")
    farmer, land = record_id("farmer", 1), record_id("land", 11)
    try:
        for doc in ("t-p1", "t-p2", "t-cert", "t-id"):
            world.rows("INSERT INTO g2p_registry_documents (document_id, document_store_id, bucket, source_filename, "
                       "created_by, created_at) VALUES (%s, %s, 'documents', 'x', 'm', now())", doc, "k-" + doc)
        world.rows("UPDATE g2p_register_farmers SET record_image_document_id = 't-p1' WHERE internal_record_id = %s",
                   record_id("farmer", 1))
        world.rows("UPDATE g2p_register_farmers SET record_image_document_id = 't-p2' WHERE internal_record_id = %s",
                   record_id("farmer", 2))
        world.rows("UPDATE g2p_register_lands SET certificate_storage_id = 't-cert' WHERE internal_record_id = %s", land)
        world.rows("INSERT INTO g2p_register_section_documents VALUES (%s, 't-id', 'farmer_documents', 'other_document_1')",
                   farmer)
        world.rows("INSERT INTO migration.photo_map (partner_id, status) VALUES (1, 'linked'), (2, 'linked'), (3, 'not_exported')")
        world.rows("INSERT INTO migration.document_map (entity, gen1_record_id, gen1_storage_file_id, status) "
                   "VALUES ('land', 11, 1, 'ok'), ('farmer', 1, 2, 'ok')")
        code, out = world.health()
        assert code == 3, out[-3000:]  # farmer 3's photo is not in Gen2, and nothing says it is on purpose
        assert world.measured(PHOTOS, "farmer") == (2, 3, "RED")
        assert world.measured(DOCUMENTS, "land") == (1, 1, "GREEN") and world.measured(DOCUMENTS, "farmer") == (1, 1, "GREEN")
        assert world.measured(DOCUMENTS_NOT_IMAGES, "farmer")[0] == 1  # the PDF stays in Gen1
        # a photo that cannot be shrunk has only its original archived: counted apart, not a loss
        world.rows("UPDATE migration.photo_map SET status = 'no_gen2_photo' WHERE partner_id = 3")
        world.health()
        assert world.measured(PHOTOS, "farmer") == (2, 2, "GREEN") and world.measured(PHOTOS_BY_DECISION, "farmer")[0] == 1
        # a link to a document row that is not there does not count
        world.rows("DELETE FROM g2p_registry_documents WHERE document_id = 't-p1'")
        world.rows("UPDATE g2p_register_lands SET certificate_storage_id = NULL WHERE internal_record_id = %s", land)
        code, out = world.health()
        assert code == 3
        assert world.measured(PHOTOS, "farmer") == (1, 2, "RED")
        assert world.measured(DOCUMENTS, "land") == (0, 1, "RED")
    finally:
        world.rows("DELETE FROM g2p_register_section_documents WHERE document_id LIKE 't-%'")
        world.rows("DELETE FROM g2p_registry_documents WHERE document_id LIKE 't-%'")


def test_typed_answers_with_no_place_in_gen2_are_counted_by_question(world):
    """What an enumerator typed beside Other, with no field in Gen2 for it, is left out and reported: counted by question."""
    world.farmers(4)  # each with lands without a kebele; farmer 2's get one, so its typed land kebele has no land to go on
    world.source("INSERT INTO g2p_kebele VALUES (900, '140101101001', 'K') ON CONFLICT (id) DO NOTHING")
    world.source("UPDATE g2p_land_information SET land_kebele = 900 WHERE partner_id = 2")
    world.source("UPDATE res_partner SET additional_g2p_info = CASE id "
                 "WHEN 1 THEN '{\"Land Kebele\": \"Typed K\"}'::jsonb WHEN 2 THEN '{\"Land Kebele\": \"Other K\", \"Zone\": \"Z\"}'::jsonb "
                 "WHEN 3 THEN to_jsonb('not json'::text) END")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    world.health()
    metric = "Typed answers left out: Gen2 has no place for them"
    # a registry with Land.other_land_kebele (farmer-registry #543) takes farmer 1's typed land kebele onto its lands
    has = world.one("SELECT count(*) FROM information_schema.columns WHERE table_name = 'g2p_register_lands' "
                    "AND column_name = 'other_land_kebele'")
    assert world.measured(metric) == ((2 if has else 3), None, "AMBER")
    assert world.measured(metric, "farmer", "Land Kebele")[0] == (1 if has else 2)
    assert world.measured(metric, "farmer", "(the whole answer: not readable)")[0] == 1
    assert world.measured("Typed cooperative or union names left out on purpose", "membership")[0] == 0


def test_the_summary_says_how_many_farmers_and_households_arrived(world):
    """Fully: nothing left out for the farmer or their records. Partially: a value left out for a recorded reason.
    A second row of a number the farmer has loses nothing."""
    world.farmers(4)
    world.household(900, 1, 2)
    world.source("UPDATE g2p_phone_number SET phone_no = 'abc' WHERE id = 1")  # farmer 1: a number that cannot be read
    world.source("INSERT INTO g2p_phone_number (id, partner_id, phone_no, phone_type) VALUES (900, 3, '+251911000003', 'other')")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    world.health()
    farmers = lambda metric, split="": world.measured(f"Farmers {metric}", "farmer", split)  # noqa: E731
    assert world.measured("Farmers in Gen1", "farmer", "")[0] == 4
    assert (farmers("migrated fully")[0], farmers("migrated partially")[0], farmers("not migrated")[0]) == (3, 1, 0)
    # the household has farmer 1 in it
    assert (world.measured("Households in Gen1", "household", "")[0], world.measured("Households migrated partially", "household", "")[0],
            world.measured("Households migrated fully", "household", "")[0]) == (1, 1, 0)
    reason = "phone.phone_no: not a readable Ethiopian number"
    assert world.measured("Why farmers are migrated partially", "farmer", reason)[0] == 1
    ws = workbook(world)["Summary"]
    assert ws["A5"].value == "Gen1 has 4 farmers: 3 in Gen2 completely, 1 in Gen2 with something left out, 0 not in Gen2."
    assert ws["A6"].value == "Gen1 has 1 households: 0 in Gen2 completely, 1 in Gen2 with something left out, 0 not in Gen2."
    text = [c.value for row in ws.iter_rows() for c in row if c.value is not None]
    assert reason in text and "Values lost without a reason" in text


def test_a_number_that_is_not_ethiopian_is_left_out_and_verify_accepts_it(world):
    """Decided 11 Dec 2026. 07, 09 and 251 numbers are Gen2's +251; a foreign one is left out, and reported."""
    world.farmers(2)  # 1: 0911000001, 2: 0911000002
    world.source("INSERT INTO g2p_phone_number (id, partner_id, phone_no) VALUES (900, 1, '+919876543210'), "
                 "(901, 1, '251922334455'), (902, 2, '07 22 33 44 55'), (903, 2, '+15550001111')")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert [r[0] for r in world.rows("SELECT phone_e164 FROM g2p_register_farmer_phones ORDER BY 1")] == \
        ["+251722334455", "+251911000001", "+251911000002", "+251922334455"]
    assert len([r for _, r in world.issues("dropped") if r == "not a readable Ethiopian number"]) == 2
    code, out = world.verify()
    assert code == 0, out[-3000:]
    # one that should be there and is not is still found
    world.rows("DELETE FROM g2p_register_farmer_phones WHERE phone_number = '922334455'")
    code, out = world.verify()
    assert code != 0 and "every Ethiopian phone number kept" in out, out[-3000:]
