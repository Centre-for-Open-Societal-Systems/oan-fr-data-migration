"""A draft farmer goes to Gen2's farmer intake form, not its register, and without a Farmer ID."""
import re

import pytest

from farmer_profile.delta import MOVED
from farmer_profile.transform import application_reference, submission_id


def intake(world, table, where="true"):
    return world.one(f"SELECT count(*) FROM g2p_intake_form_{table} WHERE {where}")


def register(world, table, where="true"):
    return world.one(f"SELECT count(*) FROM g2p_register_{table} WHERE {where}")


def test_a_registry_without_the_data_migration_form_gets_the_normal_one(world):
    """A registry from before 12 Dec 2026 has only "Farmer registration": the drafts go there, and the log says so."""
    from farmer_profile.transform import FARMER_INTAKE_FORM_ID, MIGRATION_INTAKE_FORM_ID
    saved = world.rows("SELECT form_id, register_id, form_mnemonic, form_description, number_of_verifications, "
                       "used_only_in_ingestion_pipeline FROM g2p_intake_form_definitions WHERE form_id = %s", MIGRATION_INTAKE_FORM_ID)
    world.rows("DELETE FROM g2p_intake_form_definitions WHERE form_id = %s", MIGRATION_INTAKE_FORM_ID)
    try:
        world.farmers(1)
        world.source("UPDATE res_partner SET state = 'draft' WHERE id = 1")
        code, out = world.migrate()
        assert code == 0, out[-3000:]
        assert world.one("SELECT DISTINCT form_id FROM g2p_intake_form_submissions") == FARMER_INTAKE_FORM_ID
        assert "has no intake form 'Farmer registration (Data Migration)'" in out
    finally:
        world.rows("INSERT INTO g2p_intake_form_definitions (form_id, register_id, form_mnemonic, form_description, "
                   "number_of_verifications, used_only_in_ingestion_pipeline) VALUES (%s, %s, %s, %s, %s, %s)", *saved[0])


def start(world, drafts=(1, 4)):
    """Farmer 1 a draft, alone, with a Farmer ID; 2 and 3 approved in household 9001 with farmer 4, a draft.
    drafts: the farmers that are drafts (the others of 1-4 are approved)."""
    world.farmers(4)
    world.household(9001, 2, 3, 4)
    world.source("UPDATE res_partner SET state = 'approved' WHERE id IN (1, 2, 3, 4)")
    world.source("UPDATE res_partner SET state = 'draft' WHERE id = ANY(%s)", list(drafts))
    world.source("UPDATE res_partner SET farmer_id = 'FR-0000000001' WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]


def test_a_draft_farmer_is_a_submission_without_a_farmer_id(world):
    start(world)
    assert intake(world, "submissions") == 2
    assert intake(world, "farmers") == 2 and register(world, "farmers") == 2
    assert intake(world, "farmers", "first_name = 'Abebe1'") == 1 and register(world, "farmers", "first_name = 'Abebe1'") == 0
    assert intake(world, "farmer_phones") == 2 and intake(world, "lands") == 4
    row = world.rows("SELECT s.draft_status, s.approval_status, s.submission_source, s.application_reference FROM "
                     "g2p_intake_form_submissions s JOIN g2p_intake_form_farmers f USING (submission_id) "
                     "WHERE f.first_name = 'Abebe1'")[0]
    assert row == ("DRAFT", "PENDING", "PARTNER", application_reference(1))
    # in the intake form for migrated records, which shows the data migration related fields
    from farmer_profile.transform import MIGRATION_INTAKE_FORM_ID
    assert world.one("SELECT DISTINCT form_id FROM g2p_intake_form_submissions") == MIGRATION_INTAKE_FORM_ID
    # the application reference is the Gen1 id, as the farmer's legacy_id is
    assert world.one("SELECT s.application_reference = f.legacy_id AND f.legacy_id = '1' FROM g2p_intake_form_submissions s "
                     "JOIN g2p_intake_form_farmers f USING (submission_id) WHERE f.first_name = 'Abebe1'") is True
    assert world.one("SELECT submission_id FROM g2p_intake_form_farmers WHERE first_name = 'Abebe1'") == submission_id(1)
    assert world.one("SELECT functional_record_id FROM g2p_intake_form_farmers WHERE first_name = 'Abebe1'") is None
    # the farmer alone brings the household of one into the submission; farmer 4 links to the household in the register
    assert intake(world, "households") == 1
    assert register(world, "households") == 1 and register(world, "households", "record_status = 'ACTIVE'") == 1
    assert world.unlinked() == ([], [])


def test_a_rerun_changes_nothing(world):
    start(world)
    before = (world.counts(), intake(world, "submissions"), intake(world, "farmers"), intake(world, "lands"))
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert (world.counts(), intake(world, "submissions"), intake(world, "farmers"), intake(world, "lands")) == before


def test_an_untouched_draft_is_rewritten_when_gen1_changes_it(world):
    start(world)
    world.source("UPDATE res_partner SET given_name = 'Changed' WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert intake(world, "farmers", "first_name = 'Changed'") == 1 and intake(world, "submissions") == 2
    assert intake(world, "lands") == 4


def test_a_rewritten_draft_keeps_its_photo_and_land_certificates(world):
    """They are linked after the load, by the file steps: a rewrite (Gen1 changed, or --overwrite) must not drop them."""
    start(world)
    farmer = world.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 1")
    land = world.one("SELECT min(internal_record_id::text) FROM g2p_intake_form_lands WHERE link_internal_record_id = %s", farmer)
    world.rows("UPDATE g2p_intake_form_farmers SET record_image_document_id = 'photo-1' WHERE internal_record_id = %s", farmer)
    world.rows("UPDATE g2p_intake_form_lands SET certificate_storage_id = 'certificate-1' WHERE internal_record_id = %s", land)

    def links():
        return (world.one("SELECT first_name FROM g2p_intake_form_farmers WHERE internal_record_id = %s", farmer),
                world.rows("SELECT internal_record_id::text, record_image_document_id FROM g2p_intake_form_farmers "
                           "WHERE record_image_document_id IS NOT NULL"),
                world.rows("SELECT internal_record_id::text, certificate_storage_id FROM g2p_intake_form_lands "
                           "WHERE certificate_storage_id IS NOT NULL"))
    world.source("UPDATE res_partner SET given_name = 'Changed' WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert links() == ("Changed", [(farmer, "photo-1")], [(land, "certificate-1")])
    household = world.one("SELECT household_key FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 1")
    code, out = world.migrate("--overwrite", household)
    assert code == 0, out[-3000:]
    assert links() == ("Changed", [(farmer, "photo-1")], [(land, "certificate-1")])


@pytest.mark.parametrize("farmer", [1, 4])
def test_a_draft_approved_in_gen1_moves_to_the_register(world, farmer):
    """Nobody worked on its submission in Gen2: the submission goes, and the register has the farmer's records as a
    first load writes an approved farmer's, with the same ids, and a number queued (decided 21 Dec 2026). Farmer 1
    is alone (its household was in its submission); farmer 4 is in a household of approved farmers."""
    start(world)
    world.source("UPDATE res_partner SET state = 'approved' WHERE id = %s", farmer)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    name = f"Abebe{farmer}"
    assert intake(world, "submissions") == 1 and intake(world, "farmers", f"first_name = '{name}'") == 0
    assert register(world, "farmers", f"first_name = '{name}'") == 1
    assert world.one(f"SELECT functional_record_id LIKE 'TEMP-%' FROM g2p_register_farmers WHERE first_name = '{name}'")
    assert world.rows("SELECT action, kind, odoo_id, new_value FROM migration.change WHERE field = 'submission'") == \
        [("UPDATED", "farmer", farmer, MOVED)]
    assert world.issues("conflict") == [] and world.unlinked() == ([], [])
    moved = world.contents()
    code, out = world.migrate()
    assert code == 0 and world.contents() == moved, out[-3000:]
    world.reset()
    start(world, drafts=tuple(sorted({1, 4} - {farmer})))
    assert world.contents() == moved


def test_a_draft_approved_in_gen1_is_a_conflict_when_its_submission_was_worked_on(world):
    """Not a second record either: the submission is Gen2's to decide."""
    start(world)
    world.rows("UPDATE g2p_intake_form_submissions SET last_updated_at = now() + interval '1 day' "
               "WHERE submission_id = %s", submission_id(1))
    world.source("UPDATE res_partner SET state = 'approved' WHERE id = 1")
    code, out = world.migrate()
    assert code == 3, "\n".join(l for l in out.split("\n") if "ERROR" in l or "Error" in l or "File " in l or l.startswith(" "))[-6000:]
    assert world.progress()["solo-1"] == "CONFLICT"
    assert register(world, "farmers", "first_name = 'Abebe1'") == 0 and intake(world, "farmers", "first_name = 'Abebe1'") == 1
    assert "approved" in " ".join(r[1] for r in world.issues("conflict")).lower()


def test_a_draft_that_moves_to_the_register_keeps_its_photo_and_land_certificates(world):
    """Linked to its submission's rows after the load, by the file steps: they go with it to the register."""
    start(world)
    farmer = world.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 1")
    land = world.one("SELECT min(internal_record_id::text) FROM g2p_intake_form_lands WHERE link_internal_record_id = %s", farmer)
    world.rows("UPDATE g2p_intake_form_farmers SET record_image_document_id = 'photo-1' WHERE internal_record_id = %s", farmer)
    world.rows("UPDATE g2p_intake_form_lands SET certificate_storage_id = 'certificate-1' WHERE internal_record_id = %s", land)
    world.source("UPDATE res_partner SET state = 'approved' WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.rows("SELECT internal_record_id::text, record_image_document_id FROM g2p_register_farmers "
                      "WHERE record_image_document_id IS NOT NULL") == [(farmer, "photo-1")]
    assert world.rows("SELECT internal_record_id::text, certificate_storage_id FROM g2p_register_lands "
                      "WHERE certificate_storage_id IS NOT NULL") == [(land, "certificate-1")]


def test_a_submission_worked_on_in_gen2_is_a_conflict(world):
    start(world)
    world.rows("UPDATE g2p_intake_form_submissions SET last_updated_at = now() + interval '1 day' "
               "WHERE submission_id = %s", submission_id(1))
    world.source("UPDATE res_partner SET given_name = 'Changed' WHERE id = 1")
    code, out = world.migrate()
    assert code == 3, out[-3000:]
    assert intake(world, "farmers", "first_name = 'Changed'") == 0
    assert world.progress()["solo-1"] == "CONFLICT"


def test_the_health_check_and_verify_see_the_draft_farmers(world):
    start(world)
    code, out = world.verify()
    assert code == 0, out[-3000:]
    assert "missing" not in out.lower() or "0 missing" in out.lower()


def test_a_dry_run_says_what_becomes_of_the_farmer_ids(world):
    world.farmers(4)
    world.source("UPDATE res_partner SET state = 'draft', farmer_id = 'FR-0000000001' WHERE id = 1")
    world.source("UPDATE res_partner SET state = 'approved', farmer_id = 'FR-0000000002' WHERE id = 2")
    world.source("UPDATE res_partner SET state = 'approved' WHERE id IN (3, 4)")
    code, out = world.migrate("--all", "--dry-run")
    assert code == 0, out[-3000:]
    assert "What becomes of the Farmer IDs" in out
    assert "draft farmers whose Gen1 Farmer ID is kept in legacy_farmer_id of their submission" in out
    assert "farmers in the register with no Gen1 Farmer ID" in out
    assert "farmers in the register whose Gen1 Farmer ID is kept in legacy_farmer_id" in out


def test_the_health_check_does_not_count_a_draft_as_a_lost_id_or_a_stranger(world):
    """A draft farmer's Gen1 Farmer ID is in legacy_farmer_id too; a submission staff made in Gen2 is no farmer the
    migration missed."""
    world.farmers(3)
    world.source("UPDATE res_partner SET state = 'approved', farmer_id = 'FR-0000000002' WHERE id = 2")
    world.source("UPDATE res_partner SET state = 'approved' WHERE id = 3")
    world.source("UPDATE res_partner SET state = 'draft', farmer_id = 'FR-0000000001' WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    # a submission of the farmer intake form that Gen2's own staff are working on: not one of the migration's
    world.rows("CREATE TEMP TABLE staff_one AS SELECT * FROM g2p_intake_form_submissions LIMIT 1")
    world.rows("UPDATE staff_one SET submission_id = gen_random_uuid(), application_reference = 'STAFF-1', "
               "created_by = 'staff', submission_source = 'PORTAL'")
    world.rows("INSERT INTO g2p_intake_form_submissions SELECT * FROM staff_one")
    world.rows("CREATE TEMP TABLE staff_farmer AS SELECT * FROM g2p_intake_form_farmers LIMIT 1")
    world.rows("UPDATE staff_farmer SET submission_id = (SELECT submission_id FROM staff_one), "
               "internal_record_id = gen_random_uuid()::text, created_by = 'staff'")
    world.rows("INSERT INTO g2p_intake_form_farmers SELECT * FROM staff_farmer")
    world.health()
    assert world.measured("Gen1 Farmer IDs kept in legacy_farmer_id", "farmer")[:2] == (2, 2)
    assert world.measured("Farmers in Gen2 the migration did not load", "farmer")[0] == 0
    assert world.measured("Farmer drafts in the farmer intake form (no number until approved)", "farmer")[0] == 1


def test_the_summary_sheet_says_where_the_farmers_are(world):
    import openpyxl
    world.farmers(5)
    world.source("UPDATE res_partner SET state = 'approved' WHERE id IN (2, 3)")
    world.source("UPDATE res_partner SET state = 'draft' WHERE id IN (1, 4)")
    world.source("UPDATE res_partner SET state = 'rejected' WHERE id = 5")
    world.source("UPDATE res_partner SET farmer_id = 'FR-0000000001' WHERE id = 1")
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 3")
    world.source("INSERT INTO res_partner (id, name, is_group, active) VALUES (800, 'empty', true, true)")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    world.health()
    assert world.measured("Farmers migrated into the register", "farmer")[:2] == (1, 4)  # 2 approved
    # 1 and 4 drafts, and 5 rejected: a rejected submission (decided 10 Dec 2026)
    assert world.measured("Farmers migrated as drafts into the farmer intake form", "farmer")[:2] == (3, 4)
    assert world.measured("Drafts with a Gen1 Farmer ID, kept in legacy_farmer_id", "farmer")[:2] == (1, 3)
    assert world.measured("People who are not farmers: household members only", "farmer")[0] == 1
    assert world.measured("Households with no one in them", "household")[0] == 1
    folder = sorted((world.tmp / "out").glob("*-health*"))[-1]
    cells = [str(c.value) for row in openpyxl.load_workbook(folder / "health-report.xlsx")["Summary"].iter_rows() for c in row if c.value]
    assert any("1 are in the register and 3 are in the farmer intake form" in c for c in cells)
    assert "Farmers migrated as drafts into the farmer intake form" in cells
    assert "People who are not farmers: household members only" in cells
    assert "Households with no one in them" in cells


def test_a_rejected_farmer_is_a_rejected_submission(world):
    """Decided 10 Dec 2026: rejected is no inactive record. A rejected farmer is a submission of the farmer intake form,
    submitted and REJECTED by whom and when farmer profile rejected it (Odoo's tracking), its reason in the remarks.
    A rerun with nothing changed leaves it as it is: the migration's own REJECTED is not Gen2 working on it."""
    world.farmers(2)
    world.source("INSERT INTO res_users (id, login) VALUES (3, 'approver.am')")
    world.source("UPDATE res_partner SET state = 'rejected', rejection_reason = 'Photo is not clear' WHERE id = 2")
    world.source("INSERT INTO ir_model_fields (id, model, name) VALUES (50, 'res.partner', 'state')")
    world.source("INSERT INTO mail_message (model, res_id, date) VALUES ('res.partner', 2, '2025-04-02 09:30')")
    world.source("INSERT INTO mail_tracking_value (mail_message_id, field_id, new_value_char, create_uid) "
                 "VALUES (currval('mail_message_id_seq'), 50, 'Rejected', 3)")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    subs = world.rows("SELECT draft_status, approval_status, approved_by, to_char(approved_at, 'YYYY-MM-DD HH24:MI'), "
                      "remarks FROM g2p_intake_form_submissions")
    assert len(subs) == 1 and subs[0][:4] == ("FINAL", "REJECTED", "approver.am", "2025-04-02 09:30"), subs
    assert "Photo is not clear" in subs[0][4]
    assert world.one("SELECT count(*) FROM g2p_register_farmers") == 1
    assert world.one("SELECT count(*) FROM g2p_intake_form_farmers") == 1
    code, out = world.verify()
    assert code == 0, out[-3000:]
    n = world.counts()
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert not world.issues("conflict") and world.counts() == n


def test_a_household_of_drafts_only_is_in_its_heads_submission(world):
    """Three drafts in one household, farmer 2 its head: the household and all its members are in farmer 2's
    submission; farmers 1 and 3 have a submission each, linked to that household. Nothing is in the register."""
    from farmer_profile.transform import record_id
    world.farmers(3)
    world.household(9100, 1, 2, 3, head=2)
    world.source("UPDATE res_partner SET state = 'draft' WHERE id IN (1, 2, 3)")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    hh = record_id("household", 9100)
    assert register(world, "households") == 0 and register(world, "household_members") == 0
    assert register(world, "farmers") == 0 and intake(world, "submissions") == 3
    head = submission_id(2)
    assert world.rows("SELECT internal_record_id, submission_id FROM g2p_intake_form_households") == [(hh, head)]
    assert intake(world, "household_members", f"submission_id = '{head}'") == 3
    assert intake(world, "household_members") == 3
    assert intake(world, "farmers", f"link_internal_record_id = '{hh}'") == 3
    assert {r[0] for r in world.rows("SELECT submission_id FROM g2p_intake_form_farmers")} == \
        {submission_id(1), submission_id(2), submission_id(3)}
    code, out = world.verify()
    assert code == 0, out[-3000:]
    # a rerun changes nothing
    before = world.rows("SELECT count(*) FROM g2p_intake_form_household_members")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.rows("SELECT count(*) FROM g2p_intake_form_household_members") == before
    world.health()
    assert world.measured("Farmers without their household")[0] == 0
    # a household that is not in the form is found: the three farmers are linked to nothing
    world.rows("DELETE FROM g2p_intake_form_households")
    world.health()
    assert world.measured("Farmers without their household")[0] == 3


def test_a_household_of_drafts_with_no_head_is_not_migrated_until_gen1_says(world):
    world.farmers(2)
    world.household(9100, 1, 2)
    world.source("UPDATE res_partner SET state = 'draft' WHERE id IN (1, 2)")
    world.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET g2p_group_membership_kind_id = 4")
    code, out = world.migrate()
    assert code == 0, out[-3000:]  # the household is left out, not failed; its farmers come without one
    assert intake(world, "submissions") == 2 and intake(world, "households") == 0 and register(world, "households") == 0
    assert world.one("SELECT count(*) FROM g2p_intake_form_farmers WHERE link_internal_record_id IS NULL") == 2
    # farmer profile now says: the next run takes it
    world.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET g2p_group_membership_kind_id = 1 "
                 "WHERE g2p_group_membership_id = %s", 9100 * 1000 + 1)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert intake(world, "submissions") == 2 and intake(world, "households") == 1
    assert world.rows("SELECT submission_id FROM g2p_intake_form_households") == [(submission_id(1),)]


def test_a_new_head_in_gen1_moves_the_household_to_the_new_heads_submission(world):
    world.farmers(3)
    world.household(9100, 1, 2, 3, head=2)
    world.source("UPDATE res_partner SET state = 'draft' WHERE id IN (1, 2, 3)")
    assert world.migrate()[0] == 0
    assert world.rows("SELECT submission_id FROM g2p_intake_form_households") == [(submission_id(2),)]
    # farmer profile makes farmer 3 the head, and farmer 2 a son
    world.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET g2p_group_membership_kind_id = 4 "
                 "WHERE g2p_group_membership_id = %s", 9100 * 1000 + 2)
    world.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET g2p_group_membership_kind_id = 1 "
                 "WHERE g2p_group_membership_id = %s", 9100 * 1000 + 3)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.rows("SELECT submission_id FROM g2p_intake_form_households") == [(submission_id(3),)]
    assert intake(world, "household_members") == 3 and intake(world, "submissions") == 3
    assert {r[0] for r in world.rows("SELECT DISTINCT submission_id FROM g2p_intake_form_household_members")} == \
        {submission_id(3)}


def test_a_dry_run_says_where_the_farmers_and_households_go(world):
    """Farmers 1 and 2: drafts in household 9100, 1 its head. 3: a draft in no household. 4 (approved) and 5 (draft)
    in household 9200. 6: approved, in no household. 7 and 8: drafts in household 9300, its head, 9, no farmer. 10: a
    draft in household 9400, and nobody is its head."""
    world.farmers(10)
    world.household(9100, 1, 2, head=1)
    world.household(9200, 4, 5, head=4)
    world.household(9300, 7, 8, 9, head=9)
    world.household(9400, 10)
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 9")
    world.source("UPDATE res_partner SET hh_is_household_head = 'no' WHERE id = 10")
    world.source("UPDATE res_partner SET state = 'draft' WHERE id IN (1, 2, 3, 5, 7, 8, 9, 10)")
    world.source("UPDATE res_partner SET state = 'approved' WHERE id IN (4, 6)")
    world.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET g2p_group_membership_kind_id = 4 "
                 "WHERE g2p_group_membership_id = %s", 9400 * 1000 + 10)
    code, out = world.migrate("--all", "--dry-run")
    assert code == 3, out[-3000:]  # the household held back is a failed one
    lines = out[out.index("Where the farmers and households go"):].splitlines()
    block = "\n".join(lines[:12])
    for number, text in (
            (2, "farmers in the register"), (5, "draft and rejected farmers: a submission each"), (2, "households in the register"),
            (1, "households inside the submission of the draft who is their only farmer"),
            (1, "households of drafts only, inside the submission of their head"),
            (1, "drafts that are not their household's head"),
            (1, "households with a draft that stay in the register"),
            (2, "farmers in no household in farmer profile, marked household head"),
            (1, "farmers whose household has no one head in farmer profile"), (1, "households HELD BACK")):
        assert any(re.search(rf"INFO\s+{number}\s+", line) and text in line for line in block.splitlines()), \
            (number, text, block)
