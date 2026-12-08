"""A draft farmer goes to Gen2's farmer intake form, not its register, and without a Farmer ID."""
from farmer_profile.transform import application_reference, submission_id


def intake(world, table, where="true"):
    return world.one(f"SELECT count(*) FROM g2p_intake_form_{table} WHERE {where}")


def register(world, table, where="true"):
    return world.one(f"SELECT count(*) FROM g2p_register_{table} WHERE {where}")


def start(world):
    """Farmer 1 a draft, alone, with a Farmer ID; 2 and 3 approved in household 9001 with farmer 4, a draft."""
    world.farmers(4)
    world.household(9001, 2, 3, 4)
    world.source("UPDATE res_partner SET state = 'approved' WHERE id IN (2, 3)")
    world.source("UPDATE res_partner SET state = 'draft' WHERE id IN (1, 4)")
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


def test_a_draft_approved_in_gen1_is_a_conflict_not_a_second_record(world):
    start(world)
    world.source("UPDATE res_partner SET state = 'approved' WHERE id = 1")
    code, out = world.migrate()
    assert code == 3, "\n".join(l for l in out.split("\n") if "ERROR" in l or "Error" in l or "File " in l or l.startswith(" "))[-6000:]
    assert world.progress()["solo-1"] == "CONFLICT"
    assert register(world, "farmers", "first_name = 'Abebe1'") == 0
    assert "approved" in " ".join(r[1] for r in world.issues("conflict")).lower()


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
    assert "draft farmers with a Farmer ID: it is NOT carried over" in out
    assert "approved farmers with no Farmer ID: Gen2 generates one after the load" in out
    assert "farmers whose Farmer ID is carried over (FR- and 10 digits)" in out
