"""Gen1 changes after the migration: a rerun of --all brings them, unless the registry has edited the household."""
import time

import openpyxl
import pytest

from conftest import TABLES, connect

CHANGES = {
    "joins a household": lambda w: w.household(9005, 10, 60, head=60),
    "leaves the household": lambda w: w.source("UPDATE g2p_group_membership SET is_ended = true WHERE individual = 2"),
    "a new member": lambda w: (w.farmers(1, 500), w.household(9001, 500, head=1)),
    "another head": lambda w: w.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET "
                                       "g2p_group_membership_kind_id = 5 - g2p_group_membership_kind_id "
                                       "WHERE g2p_group_membership_id IN (9001001, 9001002)"),
    "no head any more": lambda w: w.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET "
                                           "g2p_group_membership_kind_id = 4"),  # all marked head: no one of them
    "another primary phone": lambda w: (
        w.source("UPDATE g2p_phone_number SET phone_type = 'secondary' WHERE partner_id = 10"),
        w.source("INSERT INTO g2p_phone_number (id, partner_id, phone_no, phone_type) VALUES (9999, 10, '0922000001', 'primary')")),
    "another land": lambda w: w.source("INSERT INTO g2p_land_information (id, partner_id, total_land_area) VALUES (9999, 10, 2)"),
    "a land deleted": lambda w: w.source("DELETE FROM g2p_land_information WHERE id = 101"),
    "a certificate file added": lambda w: w.source("UPDATE g2p_land_information SET land_certificate = 7 WHERE id = 101"),
    "a phone disabled": lambda w: w.source("UPDATE g2p_phone_number SET disabled = now() WHERE partner_id = 10"),
    "membership answers added": lambda w: w.source(
        "UPDATE res_partner SET is_member_of_primary_cooperative = 'yes', primary_cooperatives = 1 WHERE id = 10"),
    "another name": lambda w: w.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10"),
    "a farmer archived": lambda w: w.source("UPDATE res_partner SET active = false WHERE id = 10"),  # ARCHIVED
    "a farmer gone": lambda w: w.source("UPDATE res_partner SET is_registrant = false WHERE id = 10"),  # INACTIVE
    "a member archived": lambda w: w.source("UPDATE res_partner SET active = false WHERE id = 3"),
    "a farmer disabled": lambda w: w.source("UPDATE res_partner SET disabled = now() WHERE id = 10"),
}


def start(world):
    world.farmers(60)
    world.household(9001, 1, 2, 3)
    code, out = world.migrate()
    assert code == 0, out[-3000:]


def active(world):
    """Every record that is in, as a fresh migration would write it: without what was set inactive."""
    out = {}
    for t in TABLES:
        out[t] = world.rows(f"SELECT (to_jsonb(x) - 'functional_record_id')::text FROM g2p_register_{t} x WHERE "
                            "internal_record_id NOT IN (SELECT gen2_id FROM migration.migrated_record "
                            "WHERE removed_run_id IS NOT NULL) ORDER BY 1")
    return out


def fresh(world):
    """The registry as a first migration of Gen1, as it is now, makes it."""
    world.rows("TRUNCATE " + ", ".join(f"g2p_register_{t}" for t in TABLES)
               + ", g2p_functional_id_generation_queue; DROP SCHEMA migration CASCADE")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    return active(world)


@pytest.mark.parametrize("change", CHANGES)
def test_a_rerun_brings_what_changed(world, change):
    start(world)
    CHANGES[change](world)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT count(*) FROM migration.change") > 0, out[-3000:]
    assert world.unlinked() == ([], [])
    assert world.rows("SELECT link_internal_record_id FROM g2p_register_household_members WHERE is_head "
                      "AND record_status = 'ACTIVE' GROUP BY 1 HAVING count(*) > 1") == []
    after, again = active(world), world.migrate()
    assert again[0] == 0 and active(world) == after  # nothing more to do
    assert world.one("SELECT count(*) FROM migration.change WHERE run_id = (SELECT max(run_id) FROM migration.run)") == 0
    assert after == fresh(world)


def test_a_farmer_archived_later_is_set_archived_with_their_records(world):
    """Decided 8 Dec 2026: archived in farmer profile is ARCHIVED in Gen2; restored, the farmer's status again."""
    start(world)
    world.source("UPDATE res_partner SET active = false WHERE id = 10")
    assert world.migrate()[0] == 0
    assert world.rows("SELECT DISTINCT record_status FROM g2p_register_farmer_phones p JOIN migration.migrated_record m "
                      "ON m.gen2_id = p.internal_record_id WHERE m.kind = 'phone' AND m.odoo_id = 10") == [("ARCHIVED",)]
    assert world.progress()["solo-10"] == "LOADED"
    world.source("UPDATE res_partner SET active = true WHERE id = 10")
    assert world.migrate()[0] == 0
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE record_status = 'ARCHIVED'") == 0
    assert world.one("SELECT count(*) FROM migration.change WHERE action = 'ACTIVE_AGAIN'") > 0


def test_what_changed_is_recorded_value_by_value(world):
    start(world)
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
    world.migrate()
    rows = world.rows("SELECT action, kind, odoo_id, field, old_value, new_value FROM migration.change "
                      "WHERE field NOT IN ('last_approved_at')")
    assert ("UPDATED", "farmer", 10, "first_name", "Abebe10", "X") in rows
    assert world.progress()["solo-10"] == "LOADED"
    assert world.one("SELECT first_name FROM g2p_register_farmers WHERE first_name = 'X'") == "X"


def test_certificate_provided_follows_the_file_and_a_rerun_keeps_it(world):
    """Gen2's rule (a land with a certificate file), not Gen1's tick box: a rerun writes the same, so nothing changes."""
    world.farmers(60)
    world.household(9001, 1, 2, 3)
    world.source("UPDATE g2p_land_information SET land_certificate = 7, certficate_provided = false WHERE id = 101")
    world.source("UPDATE g2p_land_information SET certficate_provided = true WHERE id = 102")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    got = dict(world.rows("SELECT m.odoo_id, l.certificate_provided FROM g2p_register_lands l JOIN migration.migrated_record m "
                          "ON m.gen2_id = l.internal_record_id AND m.kind = 'land' WHERE m.odoo_id IN (101, 102)"))
    assert got == {101: True, 102: False}
    assert world.one("SELECT count(*) FROM migration.issue WHERE entity = 'land' AND odoo_id = '102' "
                     "AND field = 'certficate_provided'") == 1
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")  # the household is rewritten
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT count(*) FROM migration.change WHERE field = 'certificate_provided'") == 0


def test_what_the_registry_fills_is_kept(world):
    start(world)
    # the migration queues the farmer for a Farmer ID; the registry's worker gives it, and the request is done
    assert world.one("SELECT functional_record_id FROM g2p_register_farmers WHERE first_name = 'Abebe10'").startswith("TEMP-")
    world.rows("UPDATE g2p_register_farmers SET functional_record_id = 'FR-77' WHERE first_name = 'Abebe10'")
    world.rows("UPDATE g2p_functional_id_generation_queue SET id_allocation_status = 'COMPLETED' WHERE internal_record_id = "
               "(SELECT internal_record_id FROM g2p_register_farmers WHERE first_name = 'Abebe10')")
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
    world.migrate()
    assert world.one("SELECT functional_record_id FROM g2p_register_farmers WHERE first_name = 'X'") == "FR-77"


def test_a_household_the_registry_edited_is_a_conflict(world):
    start(world)
    world.edited("farmers", "first_name = 'Abebe10'")
    world.rows("UPDATE g2p_register_farmers SET first_name = 'Staff' WHERE first_name = 'Abebe10'")
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
    world.source("UPDATE res_partner SET given_name = 'Y' WHERE id = 11")
    code, out = world.migrate()
    assert code == 3 and "--resolve" in out, out[-3000:]
    assert world.progress()["solo-10"] == "CONFLICT" and world.progress()["solo-11"] == "LOADED"
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE first_name = 'Staff'") == 1
    assert world.issues("conflict")[0][0] == "solo-10"
    assert world.statuses()[-1] == "COMPLETED_WITH_CONFLICTS"
    assert world.migrate()[0] == 3  # still a conflict
    code, out = world.run("--resolve", "solo-10")
    assert code == 0, out[-2000:]
    assert world.progress()["solo-10"] == "LOADED" and not world.issues("conflict")
    assert world.migrate()[0] == 0
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE first_name = 'Staff'") == 1
    world.source("UPDATE res_partner SET given_name = 'Z' WHERE id = 10")  # changed again: a conflict again
    assert world.migrate()[0] == 3


@pytest.mark.parametrize("fault", ["lose_connection:1", "lose_answer:1"])
def test_a_retried_update_reports_its_conflict_once(world, fault):
    """The first attempt finds the conflict, then its connection or its commit's answer is lost: what the
    retry reports is what the committed attempt decided, the reason not wrapped in itself (issue 71)."""
    start(world)
    world.edited("farmers", "first_name = 'Abebe10'")
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
    world.source("UPDATE res_partner SET given_name = 'Y' WHERE id = 11")
    code, out = world.migrate(fault=fault)
    assert code == 3 and "could not be written" in out, out[-3000:]
    assert world.progress()["solo-10"] == "CONFLICT" and world.progress()["solo-11"] == "LOADED"
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE first_name = 'Y'") == 1
    [(key, reason)] = world.issues("conflict")
    assert key == "solo-10" and reason.count("changed in farmer profile") == 1, reason
    logged = [line for line in out.splitlines() if "household solo-10:" in line]
    assert logged and all(line.count("changed in farmer profile") == 1 for line in logged), logged


def test_a_lock_held_too_long_stops_the_run_instead_of_waiting_for_ever(world):
    """Someone holds a row the update needs: each attempt waits MIGRATION_LOCK_TIMEOUT, then the run
    stops and says why. Once the lock is gone, the same run goes through (issue 71)."""
    start(world)
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
    holder = connect("registry_test")
    holder.autocommit = False
    holder.cursor().execute("SELECT 1 FROM g2p_register_farmers WHERE first_name = 'Abebe10' FOR UPDATE")
    try:
        p = world.start("--all", MIGRATION_LOCK_TIMEOUT="1s")
        waiting = []
        for _ in range(600):
            waiting = world.rows("SELECT application_name FROM pg_stat_activity WHERE wait_event_type = 'Lock' "
                                 "AND datname = current_database()")
            if waiting or p.poll() is not None:
                break
            time.sleep(0.1)
        assert waiting == [("farmer-profile-driver",)], waiting
        code, out = world.wait(p, timeout=120)
        assert code == 1 and "lock timeout" in out, out[-3000:]
    finally:
        holder.rollback()
        holder.close()
    assert world.migrate()[0] == 0
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE first_name = 'X'") == 1


def test_a_removal_in_a_household_the_registry_edited_is_a_conflict(world):
    start(world)
    world.edited("farmers", "first_name = 'Abebe10'")
    world.source("UPDATE res_partner SET is_registrant = false WHERE id = 10")
    code, out = world.migrate()
    assert code == 3, out[-3000:]
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE record_status = 'INACTIVE'") == 0
    assert world.issues("conflict")
    world.run("--resolve", "solo-10")
    assert not world.issues("conflict") and world.migrate()[0] == 0
    assert world.one("SELECT count(*) FROM migration.migrated_record WHERE removed_run_id = 'KEPT'") > 0
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE record_status = 'INACTIVE'") == 0


def test_a_removed_farmer_is_inactive_not_deleted(world):
    start(world)
    n = world.counts()
    world.source("UPDATE res_partner SET is_registrant = false WHERE id = 10")
    assert world.migrate()[0] == 0
    assert world.counts() == n
    assert world.rows("SELECT DISTINCT record_status FROM g2p_register_farmer_phones p JOIN migration.migrated_record m "
                      "ON m.gen2_id = p.internal_record_id WHERE m.kind = 'phone' AND m.odoo_id = 10") == [("INACTIVE",)]
    assert world.progress()["solo-10"] == "REMOVED"
    world.source("UPDATE res_partner SET is_registrant = true WHERE id = 10")  # back
    assert world.migrate()[0] == 0
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE record_status = 'INACTIVE'") == 0
    assert world.progress()["solo-10"] == "LOADED"
    assert world.one("SELECT count(*) FROM migration.change WHERE action = 'ACTIVE_AGAIN'") > 0


def test_only_all_sets_inactive(world):
    start(world)
    world.source("UPDATE res_partner SET is_registrant = false WHERE id = 10")
    world.source("DELETE FROM g2p_land_information WHERE id = 111")
    assert world.migrate("--ids", "11")[0] == 0
    assert world.one("SELECT count(*) FROM migration.migrated_record WHERE removed_run_id IS NOT NULL") == 0
    assert world.one("SELECT count(*) FROM migration.migrated_record WHERE orphaned") == 1  # the land, until --all


def test_a_dry_run_changes_nothing(world):
    start(world)
    before = world.contents()
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
    world.source("UPDATE res_partner SET active = false WHERE id = 11")
    code, out = world.migrate("--all", "--dry-run")
    assert code == 0, out[-3000:]
    assert world.contents() == before and world.one("SELECT count(*) FROM migration.change") == 0
    assert "updated from farmer profile" in out


def test_the_sql_file_refuses_updates(world):
    start(world)
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
    code, out = world.migrate("--all", "--sql-out")
    assert code == 1 and "only adds records" in out


@pytest.mark.parametrize("fault", ["kill_before_commit:1", "kill_after_commit:1"])
def test_a_killed_update_goes_on(world, fault):
    start(world)
    CHANGES["joins a household"](world)
    CHANGES["another name"](world)
    world.migrate("--all", "--batch-size", "10", fault=fault)
    assert world.migrate()[0] == 0
    assert active(world) == fresh(world)


def test_scores_are_computed_again(world):
    world.rows("UPDATE g2p_register_definitions SET completion_score_required = true WHERE register_mnemonic = 'Farmer'")
    section = {"section_id": "s1", "register_id": "r-f", "section_register_id": "r-f", "is_list": False}
    for column, kind in world.rows("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = "
                                   "'g2p_register_sections' AND is_nullable = 'NO' AND column_default IS NULL"):
        section.setdefault(column, False if kind == "boolean" else 0 if kind in ("integer", "numeric", "double precision", "bigint", "smallint", "real") else "s1")
    world.rows(f"INSERT INTO g2p_register_sections ({', '.join(section)}) VALUES ({', '.join(['%s'] * len(section))})",
               *section.values())
    try:
        start(world)
        world.rows("UPDATE g2p_completion_score_computation_queue SET compute_status = 'COMPLETED'")
        world.source("UPDATE res_partner SET given_name = 'X' WHERE id = 10")
        world.migrate()
        assert world.one("SELECT count(*) FROM g2p_completion_score_computation_queue WHERE compute_status = 'PENDING'") == 1
        # scores turned off (production, 18 Dec 2026): an update queues none either
        world.rows("UPDATE g2p_completion_score_computation_queue SET compute_status = 'COMPLETED'")
        world.source("UPDATE res_partner SET given_name = 'Again' WHERE id = 10")
        code, out = world.migrate("--all", "--no-completion-scores")
        assert code == 0, out[-3000:]
        assert world.one("SELECT first_name FROM g2p_register_farmers WHERE legacy_id = '10'") == "Again"
        assert world.one("SELECT count(*) FROM g2p_completion_score_computation_queue WHERE compute_status = 'PENDING'") == 0
    finally:
        world.rows("UPDATE g2p_register_definitions SET completion_score_required = false")


def test_verify_and_health_after_a_rerun(world):
    start(world)
    CHANGES["joins a household"](world)
    CHANGES["leaves the household"](world)  # a membership ended: the one way out of scope after a load (archived stays)
    world.migrate()
    code, out = world.verify()
    assert code == 0, out[-4000:]
    world.health()
    assert world.measured("Out of scope since, set inactive", "member")[0] == 1
    assert world.measured("Out of scope since, still active", "member")[2] == "GREEN"
    assert world.measured("Conflicts not settled", "household")[2] == "GREEN"
    # a removal not brought yet is red
    world.source("UPDATE g2p_group_membership SET is_ended = true WHERE individual = 3")
    world.health()
    assert world.measured("Out of scope since, still active", "member")[2] == "RED"
    # an edit in the registry is not a difference for verify
    world.migrate()
    world.edited("farmers", "first_name = 'Abebe13'")
    world.rows("UPDATE g2p_register_farmers SET first_name = 'Staff' WHERE first_name = 'Abebe13'")
    code, out = world.verify()
    assert code == 0 and "edited in the registry" in out, out[-4000:]


def test_verify_lists_a_household_whose_members_changed_before_a_rerun(world):
    start(world)
    CHANGES["leaves the household"](world)  # no migrate.py since: household-9001 is still LOADED
    code, out = world.verify()
    lines = out.splitlines()
    at = [i for i, line in enumerate(lines) if "no household changed in farmer profile since the last run" in line]
    assert at and "household-9001" in lines[at[0] + 1], out[-4000:]  # the households, on the next line


def test_a_changed_id_is_recorded_without_its_values(world):
    """Issue 66: a person's IDs are not in migration.change or the report, only that they changed. The masked
    Fayda ID, which shows its last 4 digits, is recorded as it is."""
    world.source("INSERT INTO g2p_id_type VALUES (4, 'Mavuno Farmer ID'), (5, 'Farmer ODK ACK ID'), "
                 "(6, 'Member ODK ACK ID'), (621, 'PSUT')")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 2, '1234 5678 9012 3456'), "
                 "(2, 1, 3, 'RID-1'), (3, 1, 5, 'ODK-F1'), (4, 1, 6, 'ODK-M1'), (5, 1, 621, 'PSUT-1')")
    start(world)
    world.source("UPDATE g2p_reg_id SET value = CASE id WHEN 1 THEN '1234 5678 9012 3457' ELSE value || 'b' END")
    world.source("DELETE FROM g2p_reg_id WHERE id = 5")  # PSUT removed
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (6, 1, 4, 'MV-1')")  # Mavuno added
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT rid FROM g2p_register_farmers WHERE rid IS NOT NULL") == "RID-1b"
    hidden = "[redacted]"
    rows = world.rows("SELECT kind, field, old_value, new_value FROM migration.change WHERE action = 'UPDATED' "
                      "AND field IN ('foundational_id', 'rid', 'odk_farmer_id', 'odk_member_id', 'pula_id', 'psut', "
                      "'national_id_masked')")
    from farmer_profile.transform import Transformer
    # a registry with the farmer's odk_member_id (1.0.7) has the ODK member ID on the farmer too
    on_farmer = [("farmer", "odk_member_id", hidden, hidden)] if Transformer.has_column("Farmer", "odk_member_id") else []
    assert sorted(rows) == sorted([
        ("farmer", "foundational_id", hidden, hidden), ("farmer", "rid", hidden, hidden),
        ("farmer", "odk_farmer_id", hidden, hidden), ("farmer", "pula_id", None, hidden),
        ("farmer", "psut", hidden, None), ("farmer", "national_id_masked", "*" * 12 + "3456", "*" * 12 + "3457"),
        ("member", "foundational_id", hidden, hidden), ("member", "odk_member_id", hidden, hidden), *on_farmer])
    secrets = ("5678", "RID-", "ODK-", "MV-", "PSUT-")
    logged = world.rows("SELECT coalesce(old_value, '') || ' ' || coalesce(new_value, '') FROM migration.change")
    assert not [v for (v,) in logged if any(s in v for s in secrets)]
    wb = openpyxl.load_workbook(world.folder() / "migration-report.xlsx")
    shown = [" ".join(str(c.value) for c in r) for r in wb["Updated"].iter_rows(min_row=2)]
    assert any("rid" in v and hidden in v for v in shown)
    assert not [v for v in shown if any(s in v for s in secrets)]


def test_verify_shows_no_id_value(world):
    """Issue 66: an ID that differs in Gen2 is in verify's files as [redacted], not as the ID."""
    world.source("INSERT INTO g2p_id_type VALUES (4, 'Mavuno Farmer ID')")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 3, 'RID-1'), (2, 1, 4, 'MV-1')")
    start(world)
    world.rows("UPDATE g2p_register_farmers SET rid = 'RID-9', pula_id = 'MV-9' WHERE rid = 'RID-1'")
    code, out = world.verify()
    assert code == 1, out[-3000:]
    folder = sorted((world.tmp / "out").glob("*-verify*"))[-1]
    differences = (folder / "differences.csv").read_text()
    assert "rid,[redacted],[redacted]" in differences
    wb = openpyxl.load_workbook(folder / "verify-report.xlsx")
    shown = " ".join(str(c.value) for ws in wb for row in ws.iter_rows() for c in row) + " ".join(
        f.read_text(errors="replace") for f in folder.iterdir() if f.suffix != ".xlsx")
    assert "[redacted]" in shown
    assert not [s for s in ("RID-", "MV-") if s in shown]


def test_the_report_lists_them(world):
    start(world)
    world.edited("farmers", "first_name = 'Abebe12'")
    world.source("UPDATE res_partner SET given_name = 'X' WHERE id IN (10, 12)")
    world.source("UPDATE res_partner SET active = false WHERE id = 11")
    world.migrate()
    wb = openpyxl.load_workbook(world.folder() / "migration-report.xlsx")
    assert wb["Conflicts"]["A2"].value == "solo-12"
    assert any(r[2].value == "UPDATED" and r[6].value == "first_name" for r in wb["Updated"].iter_rows(min_row=2))
    assert any(r[2].value == "SET_INACTIVE" for r in wb["Set inactive"].iter_rows(min_row=2))


def conflicts(world, *ids):
    """These farmers edited in the registry, and changed in Gen1."""
    for i in ids:
        world.edited("farmers", f"first_name = 'Abebe{i}'")
        world.rows(f"UPDATE g2p_register_farmers SET first_name = 'Staff{i}' WHERE first_name = 'Abebe{i}'")
        world.source(f"UPDATE res_partner SET given_name = 'Gen1{i}' WHERE id = {i}")
    assert world.migrate()[0] == 3


def test_resolve_takes_several_households(world):
    start(world)
    conflicts(world, 10, 11, 12)
    code, out = world.run("--resolve", "solo-10", "solo-11")
    assert code == 0, out[-2000:]
    assert [k for k, _ in world.issues("conflict")] == ["solo-12"]
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE first_name LIKE 'Staff%'") == 3


def test_overwrite_writes_gen1_over_the_edits(world):
    start(world)
    conflicts(world, 10, 11, 12)
    code, out = world.run("--overwrite", "solo-10", "solo-11")
    assert code == 0, out[-3000:]
    names = {r[0] for r in world.rows("SELECT first_name FROM g2p_register_farmers")}
    assert {"Gen110", "Gen111", "Staff12"} <= names and "Staff10" not in names
    assert [k for k, _ in world.issues("conflict")] == ["solo-12"]
    assert world.progress()["solo-10"] == "LOADED"
    assert ("OVERWRITTEN", "first_name", "Staff10", "Gen110") in world.rows(
        "SELECT action, field, old_value, new_value FROM migration.change")
    # the edits before the overwrite count no more: a later change in Gen1 is brought
    world.source("UPDATE res_partner SET given_name = 'Later' WHERE id = 10")
    assert world.migrate()[0] == 3  # solo-12 is still a conflict
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE first_name = 'Later'") == 1
    # a new edit after it does
    world.edited("farmers", "first_name = 'Later'")
    world.source("UPDATE res_partner SET given_name = 'Again' WHERE id = 10")
    world.migrate()
    assert world.progress()["solo-10"] == "CONFLICT"


def test_overwrite_sets_inactive_what_gen1_no_longer_has(world):
    start(world)
    world.edited("farmers", "first_name = 'Abebe10'")
    world.source("UPDATE res_partner SET is_registrant = false WHERE id = 10")
    assert world.migrate()[0] == 3
    code, out = world.run("--overwrite", "solo-10")
    assert code == 0, out[-3000:]
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE record_status = 'INACTIVE'") == 1
    assert not world.issues("conflict") and world.migrate()[0] == 0


def test_overwrite_refuses_an_unknown_household(world):
    start(world)
    code, out = world.run("--overwrite", "household-777")
    assert code == 1 and "no such household" in out
