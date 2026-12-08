"""Who created and who approved a record, its status and its Fayda ID, as farmer profile has them
(issues #4, #5, #6, #7, #8 and #10)."""
from farmer_profile.transform import MIGRATED_BY

STATE, OTHER_FIELD = 50, 51


def fill(world):
    """A household of two (1 the head, 2), a draft farmer in none (3); users, and the state's tracking."""
    world.farmers(3)
    world.household(9001, 1, 2)
    world.source("INSERT INTO res_users (id, login) VALUES (1, 'clerk'), (2, 'approver'), (3, 'approver.am')")
    world.source("UPDATE res_partner SET create_uid = 1")
    world.source("UPDATE g2p_phone_number SET create_uid = 2 WHERE partner_id = 1")
    world.source("UPDATE res_partner SET state = 'draft' WHERE id = 3")
    world.source("INSERT INTO ir_model_fields (id, model, name) VALUES (%s, 'res.partner', 'state'), "
                 "(%s, 'res.partner', 'validation_status')", STATE, OTHER_FIELD)
    world.source("""INSERT INTO ir_model_fields_selection (field_id, value, name) VALUES
                    (%s, 'approved', '{"en_US": "Approved", "am_ET": "ጸድቋል"}')""", STATE)
    # farmer 1: approved, then approved again by someone working in Amharic; another field's 'Approved' and
    # another model's message on the same id are not the farmer's approval
    track(world, "res.partner", 1, "2025-01-10 09:00", STATE, "Approved", 2)
    track(world, "res.partner", 1, "2025-03-05 14:00", STATE, "ጸድቋል", 3)
    track(world, "res.partner", 1, "2025-04-01 08:00", OTHER_FIELD, "Approved", 1)
    track(world, "g2p.land.information", 1, "2025-05-01 08:00", STATE, "Approved", 1)
    # farmer 2 is approved, with no tracking (approved before tracking was on)
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 1, '1234 5678 9012'), "
                 "(2, 2, 1, '1234 5678'), (3, 2, 2, '1111 2222 3333 4444')")


def track(world, model, res_id, when, field, label, user):
    world.source("INSERT INTO mail_message (model, res_id, date) VALUES (%s, %s, %s)", model, res_id, when)
    world.source("INSERT INTO mail_tracking_value (mail_message_id, field_id, new_value_char, create_uid) "
                 "VALUES (currval('mail_message_id_seq'), %s, %s, %s)", field, label, user)


def record(world, table, kind, odoo_id, columns):
    return world.rows(f"SELECT {columns} FROM migration.migrated_record m JOIN g2p_register_{table} r "
                      "ON r.internal_record_id = m.gen2_id WHERE m.kind = %s AND m.odoo_id = %s", kind, odoo_id)[0]


def test_creator_approval_status_and_fayda_id(world):
    fill(world)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    audit = "created_by, last_approved_by, to_char(last_approved_at, 'YYYY-MM-DD HH24:MI'), record_status"
    assert record(world, "farmers", "farmer", 1, audit) == ("clerk", "approver.am", "2025-03-05 14:00", "ACTIVE")
    assert record(world, "farmers", "farmer", 2, audit) == ("clerk", MIGRATED_BY, "2025-01-02 00:00", "ACTIVE")
    # a draft is ACTIVE (issue 31): farmer profile's state is in legacy_state
    assert record(world, "farmers", "farmer", 3, audit + ", record_status_reason, legacy_state") == \
        ("clerk", MIGRATED_BY, "2025-01-02 00:00", "ACTIVE", None, "draft")
    # the farmer's records were approved with it, and keep who created them
    assert record(world, "farmer_phones", "phone", 1, audit) == ("approver", "approver.am", "2025-03-05 14:00", "ACTIVE")
    assert record(world, "lands", "land", 11, audit) == (MIGRATED_BY, "approver.am", "2025-03-05 14:00", "ACTIVE")
    assert record(world, "households", "household", 9001, "record_status, last_approved_by") == ("ACTIVE", "approver.am")
    assert record(world, "households", "solo_household", 3, "record_status") == ("ACTIVE",)
    # the Fayda ID, without spaces; an invalid UID gives way to the FAN
    fayda = "foundational_id, national_id_masked"
    assert record(world, "farmers", "farmer", 1, fayda) == ("123456789012", "************9012")
    assert record(world, "farmers", "farmer", 2, fayda) == ("1111222233334444", "************4444")
    assert world.one("SELECT count(*) FROM migration.issue WHERE field = 'foundational_id' AND severity = 'dropped'") == 1
    # created_by no longer says a record is the migration's: functional ids are queued all the same (households:
    # a farmer without a Farmer ID in Gen1 is given none)
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE created_by = %s", MIGRATED_BY) == 0
    assert world.one("SELECT count(*) FROM g2p_functional_id_generation_queue q JOIN g2p_register_households h "
                     "USING (internal_record_id)") == world.one("SELECT count(*) FROM g2p_register_households") > 0
    assert world.one("SELECT count(*) FROM g2p_functional_id_generation_queue q JOIN g2p_register_farmers f "
                     "USING (internal_record_id)") == 0
    code, out = world.verify()
    assert code == 0, out[-3000:]


def test_a_later_approval_is_brought(world):
    fill(world)
    world.source("UPDATE res_partner SET disabled = '2025-02-01', disabled_reason = 'moved' WHERE id = 3")
    world.migrate()
    assert record(world, "farmers", "farmer", 3, "record_status, record_status_reason") == ("INACTIVE", "moved")
    assert record(world, "households", "solo_household", 3, "record_status") == ("INACTIVE",)
    # enabled again and approved; farmer 2 rejected: still ACTIVE (issue 31), with farmer profile's reason
    world.source("UPDATE res_partner SET state = 'approved', disabled = NULL, disabled_reason = NULL, "
                 "write_date = '2025-06-01' WHERE id = 3")
    track(world, "res.partner", 3, "2025-06-01 10:00", STATE, "Approved", 2)
    world.source("UPDATE res_partner SET state = 'rejected', rejection_reason = 'duplicate' WHERE id = 2")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    approval = "record_status, last_approved_by, to_char(last_approved_at, 'YYYY-MM-DD HH24:MI')"
    assert record(world, "farmers", "farmer", 3, approval) == ("ACTIVE", "approver", "2025-06-01 10:00")
    assert record(world, "households", "solo_household", 3, "record_status") == ("ACTIVE",)
    assert record(world, "farmers", "farmer", 2, "record_status, record_status_reason, legacy_state") == \
        ("ACTIVE", "Rejected in farmer profile: duplicate", "rejected")
    # the household still has an approved farmer, its head
    assert record(world, "households", "household", 9001, "record_status") == ("ACTIVE",)
    assert world.one("SELECT count(*) FROM migration.change WHERE action = 'ACTIVE_AGAIN'") > 0
    code, out = world.verify()
    assert code == 0, out[-3000:]


def test_the_report_counts_the_registry_columns(world):
    """inventory.target_columns() finds the migration's records through migrated_record: after a run that
    writes, the report's column coverage counts them (a local named like tracking.mine once hid it)."""
    from sqlalchemy import create_engine
    from farmer_profile import inventory
    world.farmers(2)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    engine = create_engine(world.env["TARGET_DSN"])
    try:
        rows = {(r["register"], r["column"]): r for r in inventory.target_columns(engine)}
    finally:
        engine.dispose()
    assert (rows[("Farmer", "first_name")]["migrated_rows"], rows[("Farmer", "first_name")]["rows_with_value"]) == (2, 2)
    assert rows[("Land", "land_size")]["rows_with_value"] == 4
    # and in the run's own report
    assert "the registry's columns could not be read" not in out
