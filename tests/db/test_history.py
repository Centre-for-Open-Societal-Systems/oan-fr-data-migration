"""history.py on a real registry: Gen1's change log archived, and an approved farmer's changes as versions."""
import json

import pytest

from conftest import HERE, TEST_PG, connect

ROOT = HERE.parents[1]
AUDIT = """
CREATE TABLE g2p_change_log (id SERIAL PRIMARY KEY, name TEXT, model_id INTEGER, model_name VARCHAR(255),
  model_model VARCHAR(255), res_id INTEGER, user_id INTEGER, method VARCHAR(64), log_type VARCHAR(10),
  http_session_id INTEGER, http_request_id INTEGER, create_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  write_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, create_uid INTEGER, write_uid INTEGER);
CREATE TABLE g2p_change_log_line (id SERIAL PRIMARY KEY, log_id INTEGER REFERENCES g2p_change_log(id) ON DELETE CASCADE,
  field_id INTEGER, field_name VARCHAR(255), field_description VARCHAR(255), old_value TEXT, new_value TEXT,
  old_value_text TEXT, new_value_text TEXT, create_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
  write_date TIMESTAMP DEFAULT CURRENT_TIMESTAMP, create_uid INTEGER, write_uid INTEGER);
"""
# register -> (register id, master register id, its section, its tab)
REGISTERS = {"Farmer": ("r-f", None, "farmer_header", "farmer_tab"),
             "Household": ("r-h", None, "household_header", "household_tab"),
             "HouseholdMember": ("r-m", "r-h", "household_members", "household_tab"),
             "FarmerPhone": ("r-p", "r-f", "farmer_phones", "farmer_tab"),
             "Land": ("r-l", "r-f", "farmer_lands", "land_tab"),
             "Crop": ("r-c", "r-f", "farmer_crops", "crop_tab"),
             "Livestock": ("r-v", "r-f", "farmer_livestock", "livestock_tab"),
             "FarmInputs": ("r-i", "r-f", "farmer_farm_inputs", "farm_input_tab"),
             "MembershipDetails": ("r-b", "r-f", "farmer_membership", "membership_tab")}
SUBJECT = {"r-f": "r-f", "r-h": "r-h", "r-m": "r-h", "r-p": "r-f", "r-l": "r-f", "r-c": "r-f", "r-v": "r-f", "r-i": "r-f", "r-b": "r-f"}


def _fill(cur, table, values):
    """Insert a row, every NOT NULL column without a default given something."""
    cur.execute("SELECT column_name, data_type FROM information_schema.columns WHERE table_name = %s "
                "AND is_nullable = 'NO' AND column_default IS NULL", (table,))
    row = dict(values)
    for name, kind in cur.fetchall():
        if name not in row:
            row[name] = False if kind == "boolean" else 0 if kind in ("integer", "bigint", "double precision",
                                                                       "numeric", "real") else f"{table}-{name}"
    cur.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join(['%s'] * len(row))}) ON CONFLICT DO NOTHING",
                list(row.values()))


@pytest.fixture
def audit():
    admin = connect("postgres")
    admin.cursor().execute("DROP DATABASE IF EXISTS audit_test WITH (FORCE)")
    admin.cursor().execute("CREATE DATABASE audit_test")
    conn = connect("audit_test")
    conn.cursor().execute(AUDIT)
    yield conn
    conn.close()


@pytest.fixture
def hist(world, audit):
    cur = world.gen2.cursor()
    for mnemonic, (rid, master, section, tab) in REGISTERS.items():
        _fill(cur, "g2p_register_definitions", {"register_id": rid, "register_mnemonic": mnemonic,
                                                 "register_subject": mnemonic, "master_register_id": master})
        cur.execute("UPDATE g2p_register_definitions SET master_register_id = %s WHERE register_id = %s", (master, rid))
        _fill(cur, "g2p_register_sections", {"section_id": section, "register_id": SUBJECT[rid],
                                              "section_register_id": rid, "section_mnemonic": section})
        _fill(cur, "g2p_register_ui_tabs", {"tab_id": tab, "register_id": SUBJECT[rid], "tab_label": tab, "tab_order": 1})
        _fill(cur, "g2p_register_ui_tab_sections", {"tab_section_id": f"{tab}-{section}", "register_id": SUBJECT[rid],
                                                     "tab_id": tab, "section_id": section, "section_order": 1})
    world.source("TRUNCATE res_users, res_partner_change_request")
    world.source("INSERT INTO res_users VALUES (2, 'admin', false), (5, 'agent1', true), (6, 'staff1', false)")
    world.audit = audit
    world.env["AUDIT_DSN"] = f"{TEST_PG} dbname=audit_test"
    return world


def history(w, *args):
    return w.wait(w.start(*args, program=ROOT / "history.py"))


def change(w, log_id, model, res_id, method, user, at, request, lines, log_type="full"):
    cur = w.audit.cursor()
    cur.execute("INSERT INTO g2p_change_log (id, model_model, res_id, method, user_id, create_date, http_request_id, "
                "log_type) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)", (log_id, model, res_id, method, user, at, request,
                                                                      log_type))
    for field, old, new in lines:
        cur.execute("INSERT INTO g2p_change_log_line (log_id, field_name, old_value, new_value, old_value_text, "
                    "new_value_text, create_date) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                    (log_id, field, old, new, old, new, at))


def two_farmers(w):
    """Farmer 1 (approved in the log) and farmer 2 (a disabled draft: never approved, in the register) in household
    900; farmer 1's changes."""
    w.farmers(2)
    w.household(900, 1, 2)
    w.source("UPDATE res_partner SET state = 'approved', registration_date = '2024-05-01' WHERE id = 1")
    w.source("UPDATE res_partner SET state = 'draft', disabled = '2025-01-05' WHERE id = 2")
    change(w, 1, "res.partner", 1, "create", 5, "2026-01-05 09:00", 100, [("given_name", None, "Abeba"),
                                                                         ("state", None, "draft")])
    change(w, 2, "res.partner", 1, "write", 6, "2026-01-06 10:00", 101, [("given_name", "Abeba", "Abebee")])
    change(w, 3, "res.partner", 1, "write", 6, "2026-01-07 11:00", 102, [("state", "draft", "approved")])
    change(w, 4, "res.partner", 1, "write", 6, "2026-02-01 08:00", 103, [("given_name", "Abebee", "Abebe1")])
    change(w, 5, "g2p.land.information", 11, "write", 6, "2026-02-01 08:00", 103, [("total_land_area", "1.0", "1.5")])
    change(w, 6, "res.partner", 1, "write", 2, "2026-03-05 22:01:10", None,
           [("registration_date", "false", "2024-05-01"), ("review_status", "pending", "reviewed")])
    # the same user in the same minute, without a request: the same version
    change(w, 7, "res.partner", 1, "write", 2, "2026-03-05 22:01:40", None, [("email", "false", "false")])
    change(w, 8, "g2p.phone.number", 1, "write", 6, "2026-03-10 12:00", 104, [("phone_no", "False", "0911000001")],
           log_type="fast")


def test_approved_farmer_gets_its_changes_from_approval_on(hist):
    w = hist
    two_farmers(w)
    assert w.migrate()[0] == 0
    code, out = history(w, "apply")
    assert code == 0, out
    farmer1 = w.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 1")
    rows = w.rows("SELECT v.version, e.approved_by, e.approved_at::text, e.change_request_source, e.first_name, "
                  "e.registration_date::text FROM g2p_register_history_farmers e JOIN migration.history_version v "
                  "USING (history_record_id) WHERE e.internal_record_id = %s ORDER BY e.approved_at", farmer1)
    # before approval (Abeba) is not a version; the approval is the baseline; then one version per request
    assert rows == [("baseline", "staff1", "2026-01-07 11:00:00", "STAFF_PORTAL", "Abebee", None),
                    ("change", "staff1", "2026-02-01 08:00:00", "STAFF_PORTAL", "Abebe1", None),
                    ("change", "admin", "2026-03-05 22:01:10", "PARTNER", "Abebe1", "2024-05-01")], out
    land = w.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'land' AND odoo_id = 11")
    assert w.rows("SELECT land_size, approved_at::text FROM g2p_register_history_lands WHERE internal_record_id = %s "
                  "ORDER BY approved_at", land) == [(1.0, "2026-01-07 11:00:00"), (1.5, "2026-02-01 08:00:00")]
    # a fast log has no old value: the phone keeps one version
    phone = w.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'phone' AND odoo_id = 1")
    assert w.one("SELECT count(*) FROM g2p_register_history_farmer_phones WHERE internal_record_id = %s", phone) == 1
    # farmer 2 was never approved: one version, the record as migrated
    farmer2 = w.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 2")
    assert w.rows("SELECT v.version, e.approved_by FROM g2p_register_history_farmers e JOIN migration.history_version v "
                  "USING (history_record_id) WHERE e.internal_record_id = %s", farmer2) == \
        [("version1", "farmer-profile-migration")]
    # the household follows its approved member; its head's name changed with him
    assert [r[0] for r in w.rows("SELECT household_head FROM g2p_register_history_households ORDER BY approved_at")] == \
        ["Abebee Kebede Tola", "Abebe1 Kebede Tola"]
    # every record has a version, and the subject of a land is its farmer
    assert w.one("SELECT count(*) FROM migration.migrated_record m WHERE NOT EXISTS (SELECT 1 FROM "
                 "migration.history_version v WHERE v.internal_record_id = m.gen2_id)") == 0
    assert w.one("SELECT DISTINCT subject_internal_record_id FROM g2p_register_history_lands l JOIN "
                 "g2p_register_lands r USING (internal_record_id) WHERE r.internal_record_id = %s", land) == farmer1
    # what became of every Gen1 line
    used = dict(w.rows("SELECT l.gen1_log_id || ':' || l.field_name, l.used FROM migration.gen1_change_log_line l"))
    assert used == {"1:given_name": "before_approval", "1:state": "before_approval", "2:given_name": "before_approval",
                    "3:state": "version", "4:given_name": "version", "5:total_land_area": "version",
                    "6:registration_date": "version", "6:review_status": "no_gen2_field",
                    "7:email": "version", "8:phone_no": "old_value_unknown"}

    # safe to run again; the history is not an edit made in the registry
    count = w.one("SELECT count(*) FROM migration.history_version")
    assert history(w, "apply")[0] == 0
    assert w.one("SELECT count(*) FROM migration.history_version") == count
    code, out = w.migrate()
    assert code == 0 and set(w.progress().values()) == {"LOADED"}, out
    code, out = history(w, "validate")
    assert code == 0, out


def test_the_number_the_registry_adds_to_a_household_name_is_not_a_difference(hist):
    """#68: the registry gives a household its number after the version is written, and appends it to record_name:
    the newest version is still the record."""
    w = hist
    two_farmers(w)
    assert w.migrate()[0] == 0
    assert history(w, "apply")[0] == 0
    assert history(w, "validate")[0] == 0
    w.rows("UPDATE g2p_register_households SET functional_record_id = 'HH-3437416979', "
           "record_name = record_name || ' HH-3437416979'")
    code, out = history(w, "validate")
    assert code == 0, out
    # a name that really differs is still found
    w.rows("UPDATE g2p_register_households SET record_name = 'Someone else HH-3437416979'")
    code, out = history(w, "validate")
    assert code != 0 and "newest_version_is_not_the_record" in out, out


def test_households_left_out(hist):
    w = hist
    w.farmers(3)
    w.source("UPDATE res_partner SET state = 'approved'")
    assert w.migrate()[0] == 0
    w.edited("farmers", "internal_record_id = (SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' "
                        "AND odoo_id = 1)")
    w.source("UPDATE res_partner SET given_name = 'Changed' WHERE id = 2")
    code, out = history(w, "apply")
    assert code == 3, out
    left = (w.tmp / "out").glob("*-history-apply/left-out.csv")
    text = next(left).read_text()
    assert "solo-1,has_gen2_history" in text and "solo-2,gen1_changed" in text and "solo-3" not in text
    # farmer 3, approved before the log: one version, the baseline
    assert w.rows("SELECT v.version, e.approved_by FROM g2p_register_history_farmers e JOIN migration.history_version v "
                  "USING (history_record_id)") == [("baseline", "farmer-profile-migration")]
    # after the delta, farmer 2's household gets its history
    assert w.migrate()[0] == 0
    assert history(w, "apply", "--only", "versions")[0] == 3  # farmer 1's is still the registry's
    assert w.one("SELECT count(*) FROM migration.history_version WHERE register = 'Farmer'") == 2


def test_a_first_partial_load_archives_only_its_records_changes_and_the_full_one_the_rest(hist):
    """apply --migrated-only (production's first load of 2,000, 18 Dec 2026): the changes, lines and update requests
    of the records loaded so far, nothing else; a full apply after it adds the rest, the lines before the partial
    one's included."""
    w = hist
    w.farmers(4)
    w.household(900, 1, 2)
    w.household(901, 3, 4)
    change(w, 1, "res.partner", 3, "write", 6, "2026-01-05 09:00", 100, [("given_name", "a", "b")])
    change(w, 2, "res.partner", 1, "write", 6, "2026-01-06 09:00", 101, [("given_name", "c", "d")])
    change(w, 3, "res.partner", 4, "write", 6, "2026-01-07 09:00", 102, [("given_name", "e", "f")])
    change(w, 4, "res.partner", 2, "write", 6, "2026-01-08 09:00", 103, [("family_name", "g", "h")])
    w.source("INSERT INTO res_partner_change_request (id, partner_id, name, state, create_date) VALUES "
             "(1, 1, 'r1', 'approved', now()), (2, 3, 'r2', 'approved', now())")
    assert w.migrate("--ids", "1", "2")[0] == 0
    code, out = history(w, "apply", "--migrated-only", "--only", "archive")
    assert code == 0, out
    assert w.rows("SELECT gen1_log_id, status FROM migration.gen1_change_log ORDER BY 1") == [(2, "linked"), (4, "linked")]
    assert w.rows("SELECT gen1_log_id FROM migration.gen1_change_log_line ORDER BY 1") == [(2,), (4,)]
    assert w.one("SELECT count(*) FROM migration.gen1_archive_partial") == 1
    assert history(w, "apply", "--migrated-only", "--only", "requests")[0] == 0
    assert w.rows("SELECT gen1_request_id FROM migration.gen1_change_request") == [(1,)]
    # measured against the loaded records' part of Gen1: the check passes
    assert history(w, "apply", "--migrated-only", "--only", "versions")[0] == 0
    code, out = history(w, "validate")
    assert code == 0, out
    # the rest of farmer profile, then the full archive: every change and line, the partial mark gone
    assert w.migrate()[0] == 0
    code, out = history(w, "apply", "--only", "archive")
    assert code == 0, out
    assert w.rows("SELECT gen1_log_id, status FROM migration.gen1_change_log ORDER BY 1") == \
        [(1, "linked"), (2, "linked"), (3, "linked"), (4, "linked")]
    assert w.one("SELECT count(*) FROM migration.gen1_change_log_line") == 4
    assert w.one("SELECT count(*) FROM migration.gen1_archive_partial") == 0


def test_photos_are_kept_once(hist):
    w = hist
    w.farmers(1)
    assert w.migrate()[0] == 0
    change(w, 1, "res.partner", 1, "write", 6, "2026-01-05 09:00", 100,
           [("image_1920", "false", "AAAA"), ("image_128", "false", "aa")])
    change(w, 2, "res.partner", 1, "write", 6, "2026-01-06 09:00", 101,
           [("image_1920", "AAAA", "BBBB"), ("image_128", "aa", "bb")])
    assert history(w, "apply", "--only", "archive")[0] == 0
    assert w.one("SELECT count(*) FROM migration.gen1_image") == 2
    assert w.rows("SELECT values_kept, old_value IS NULL, new_value LIKE 'sha256:%%' FROM migration.gen1_change_log_line "
                  "ORDER BY gen1_line_id") == [("sha256", False, True), ("resized", True, None),
                                               ("sha256", False, True), ("resized", True, None)]
    assert w.one("SELECT count(*) FROM migration.gen1_change_log_line") == 4


def test_the_delta_after_the_history(hist):
    """#23: the history's versions are not records of a household for the delta: one that changed, and
    one that is no longer in Gen1, are brought without touching them."""
    w = hist
    w.farmers(4)
    w.household(900, 1, 2)
    assert w.migrate()[0] == 0
    code, out = history(w, "apply")
    assert code == 0, out
    versions = w.one("SELECT count(*) FROM migration.history_version")
    assert versions
    w.source("UPDATE g2p_group_membership SET is_ended = true WHERE individual = 2")  # household-900 changes
    w.source("UPDATE res_partner SET is_registrant = false WHERE id = 4")              # solo-4 is gone
    code, out = w.migrate()
    assert code == 0, out[-4000:]
    farmer4 = w.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 4")
    assert w.one("SELECT record_status FROM g2p_register_farmers WHERE internal_record_id = %s", farmer4) == "INACTIVE"
    assert w.one("SELECT count(*) FROM migration.history_version") == versions
    assert w.one("SELECT count(*) FROM migration.migrated_record WHERE kind LIKE 'history%%'") == 0


def test_health_counts_the_history_itself(hist):
    """health.py does not take history.py's word: it counts Gen1's changes and the registry's versions."""
    from farmer_profile.health import HISTORY_ARCHIVED, HISTORY_REQUESTS, HISTORY_ZERO
    w = hist
    two_farmers(w)
    assert w.migrate()[0] == 0
    everything = [m for m, _, _ in HISTORY_ARCHIVED] + [HISTORY_REQUESTS, *HISTORY_ZERO]
    # before history.py has run, nothing is checked: not green, and not red either (the history comes after the load)
    assert w.health()[0] == 0
    assert {w.measured(m)[2] for m in everything} == {"NOT CHECKED"}
    assert history(w, "apply")[0] == 0
    assert w.health()[0] == 0
    assert w.measured("Gen1 changes archived") == (8, 8, "GREEN")
    lines = w.measured("Gen1 change lines archived")
    assert lines[0] == lines[1] > 0 and lines[2] == "GREEN"
    assert w.measured(HISTORY_REQUESTS)[2] == "GREEN"
    assert {w.measured(m)[::2] for m in HISTORY_ZERO} == {(0, "GREEN")}
    assert w.measured("History versions written", "land")[0] > 0
    # without the audit database the two counts against it are not made, and the rest still are
    audit_dsn = w.env.pop("AUDIT_DSN")
    assert w.health()[0] == 0
    assert w.measured("Gen1 changes archived")[2] == w.measured("Gen1 change lines archived")[2] == "NOT CHECKED"
    assert w.measured(HISTORY_REQUESTS)[2] == "GREEN"
    w.env["AUDIT_DSN"] = audit_dsn
    # a Gen1 change that is not in the archive
    w.rows("DELETE FROM migration.gen1_change_log WHERE gen1_log_id = (SELECT min(gen1_log_id) FROM migration.gen1_change_log)")
    # a line nobody made something of
    w.rows("UPDATE migration.gen1_change_log_line SET used = NULL WHERE gen1_log_id = 4")
    # the land's newest version gone from the registry's history; the phone's only one, so it has no history
    w.rows("DELETE FROM g2p_register_history_lands WHERE history_record_id = (SELECT history_record_id FROM "
           "migration.history_version WHERE register = 'Land' ORDER BY approved_at DESC LIMIT 1)")
    phones = w.one("SELECT count(*) FROM g2p_register_history_farmer_phones")
    w.rows("DELETE FROM g2p_register_history_farmer_phones")
    code, out = w.health()
    assert code == 3, out[-3000:]
    assert w.measured("Gen1 changes archived") == (7, 8, "RED")
    assert w.measured("Archived change lines nobody used")[::2] == (1, "RED")
    assert w.measured("History versions missing in Gen2")[::2] == (1 + phones, "RED")
    assert w.measured("History versions missing in Gen2", "land", "Land")[0] == 1
    assert w.measured("History versions missing in Gen2", "phone", "FarmerPhone")[0] == phones
    # a record whose every version is gone has no history: the phones
    assert w.measured("Records with no history", "phone", "FarmerPhone")[0] == phones
    assert w.measured("Records with no history")[::2] == (phones, "RED")


def sections(w):
    """The farmer register's sections as the registry has them: each draws its own fields (<register id>.<field>)."""
    cur = w.gen2.cursor()
    for section, fields in (("farmer_header", ["record_name", "record_status", "last_approved_at"]), ("farmer_personal_details", ["first_name", "created_at", "created_by"]),
                            ("farmer_registration", ["registration_date"])):
        _fill(cur, "g2p_register_sections", {"section_id": section, "register_id": "r-f", "section_register_id": "r-f",
                                              "section_mnemonic": section})
        cur.execute("UPDATE g2p_register_sections SET section_ui_schema = %s WHERE section_id = %s",
                    (json.dumps({"panels": [{"widgets": [{"widget-data-path": f"r-f.{f}"} for f in fields]}]}), section))
        _fill(cur, "g2p_register_ui_tab_sections", {"tab_section_id": f"farmer_tab-{section}", "register_id": "r-f",
                                                     "tab_id": "farmer_tab", "section_id": section, "section_order": 1})
    cur.execute("UPDATE g2p_register_sections SET is_list = true WHERE section_id IN ('farmer_lands', 'farmer_phones', "
                "'household_members', 'farmer_crops', 'farmer_livestock', 'farmer_farm_inputs', 'farmer_membership')")


def test_a_change_is_a_change_request_in_each_section_it_changed(hist):
    """#70: the portal counts and draws a version from its change request, one for each section a change is in."""
    w = hist
    sections(w)
    two_farmers(w)
    # the gender is on no section of the test: a change to it is not a version
    change(w, 9, "res.partner", 1, "write", 6, "2026-03-20 10:00", 105, [("gender", "female", "male")])
    assert w.migrate()[0] == 0
    code, out = history(w, "apply")
    assert code == 0, out
    assert w.one("SELECT used FROM migration.gen1_change_log_line WHERE gen1_log_id = 9") == "no_section"
    farmer1 = w.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 1")
    changes = w.rows("""SELECT e.approved_at::text, e.section_id, e.change_request_id IS NOT NULL, e.created_at::text
                          FROM g2p_register_history_farmers e JOIN migration.history_version v USING (history_record_id)
                         WHERE e.internal_record_id = %s AND v.version = 'change' ORDER BY e.approved_at, e.section_id""",
                     farmer1)
    # the name changed in one version, the registration date in the next; each is in the section that draws it, and
    # dated by when it was made. The Summary draws the name too, but the registry writes no version of it for an edit
    assert changes == [("2026-02-01 08:00:00", "farmer_personal_details", True, "2026-02-01 08:00:00"),
                       ("2026-03-05 22:01:10", "farmer_registration", True, "2026-03-05 22:01:10")], out
    # the baseline (the record at its approval) is a snapshot, in the first section, with no change request
    assert w.rows("SELECT e.section_id, e.change_request_id FROM g2p_register_history_farmers e JOIN "
                  "migration.history_version v USING (history_record_id) WHERE v.version = 'baseline' AND "
                  "e.internal_record_id = %s", farmer1) == [("farmer_header", None)]
    request = w.rows("""SELECT c.register_id, c.section_id, c.section_register_id, c.internal_record_id, c.approval_status,
                               c.created_by, c.approved_by, c.created_at::text, c.approved_at::text, c.source_partner_id,
                               p.change_payload::text
                          FROM g2p_register_change_requests c
                          JOIN g2p_register_change_request_payloads p USING (change_request_id)
                          JOIN g2p_register_history_farmers e USING (change_request_id)
                         WHERE e.section_id = 'farmer_personal_details' AND e.internal_record_id = %s""", farmer1)[0]
    assert request[:10] == ("r-f", "farmer_personal_details", "r-f", farmer1, "APPROVED", "staff1", "staff1",
                            "2026-02-01 08:00:00", "2026-02-01 08:00:00", "farmer-profile-migration")
    payload = json.loads(request[10])
    # every field of the section, and the record: not only what changed
    live = w.rows("SELECT created_at::text, created_by FROM g2p_register_farmers WHERE internal_record_id = %s", farmer1)[0]
    created_at, created_by = payload[0].pop("created_at"), payload[0].pop("created_by")
    assert payload == [{"internal_record_id": farmer1, "first_name": "Abebe1"}]
    # what the page draws (the Summary shows created on and by) is the record's own: not the day it was changed
    assert created_at[:10] == live[0][:10] != "2026-02-01" and created_by == live[1] != "staff1"
    # the history row is dated by the change, which the portal lists versions by
    assert w.one("SELECT created_at::text FROM g2p_register_history_farmers e WHERE e.internal_record_id = %s "
                 "AND e.section_id = 'farmer_personal_details'", farmer1) == "2026-02-01 08:00:00"
    # the change request is named for the farmer, and its search text is that name then the section's values
    name, text = w.rows("""SELECT c.record_name, p.search_text FROM g2p_register_change_requests c
                             JOIN g2p_register_change_request_payloads p USING (change_request_id)
                             JOIN g2p_register_history_farmers e USING (change_request_id)
                            WHERE e.section_id = 'farmer_personal_details' AND e.internal_record_id = %s""", farmer1)[0]
    first, last = w.rows("SELECT first_name, last_name FROM g2p_register_history_farmers WHERE internal_record_id = %s "
                         "AND section_id = 'farmer_personal_details'", farmer1)[0]
    assert name == f"{first} {last}" and text.startswith(name) and "Abebe1" in text
    # a list section: the changed records, each with what was done to it and the farmer it is of
    land = w.one("SELECT gen2_id FROM migration.migrated_record WHERE kind = 'land' AND odoo_id = 11")
    payload = json.loads(w.one("""SELECT p.change_payload::text FROM g2p_register_change_request_payloads p
                                    JOIN g2p_register_history_lands e USING (change_request_id)
                                   WHERE e.internal_record_id = %s""", land))
    assert len(payload) == 1 and payload[0]["internal_record_id"] == land and payload[0]["edit_action"] == "UPDATE"
    assert payload[0]["link_internal_record_id"] == farmer1 and float(payload[0]["land_size"]) == 1.5
    # a list's change request is named for the farmer the records are of, its text adds the records' values
    name, text = w.rows("""SELECT c.record_name, p.search_text FROM g2p_register_change_requests c
                             JOIN g2p_register_change_request_payloads p USING (change_request_id)
                             JOIN g2p_register_history_lands e USING (change_request_id)
                            WHERE e.internal_record_id = %s""", land)[0]
    assert name == f"{first} {last}" and text.startswith(name + " owner 1.5"), text
    code, out = history(w, "validate")
    assert code == 0, out

    # run again: the same rows, and the same change requests
    n = w.one("SELECT count(*) FROM g2p_register_change_requests")
    assert n >= 3 and history(w, "apply")[0] == 0
    assert w.one("SELECT count(*) FROM g2p_register_change_requests") == n
    # history written before it had change requests gets them on the next run
    w.rows("UPDATE g2p_register_history_farmers SET change_request_id = NULL, section_id = 'farmer_header'")
    w.rows("DELETE FROM g2p_register_change_request_payloads")
    w.rows("DELETE FROM g2p_register_change_requests")
    code, out = history(w, "validate")
    assert code != 0 and "no_change_request" in out, out
    assert history(w, "apply")[0] == 0
    assert w.one("SELECT count(*) FROM g2p_register_change_requests") == n
    code, out = history(w, "validate")
    assert code == 0, out
    # a change request that is not there is found
    w.rows("DELETE FROM g2p_register_change_request_payloads")
    code, out = history(w, "validate")
    assert code != 0 and "change_request_payload_missing" in out, out
