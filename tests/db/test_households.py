"""The household record itself (issue 41): its address, and whether it is disabled, archived or a household."""
from farmer_profile.transform import record_id


def household(world, gid, columns):
    return world.rows(f"SELECT {columns} FROM g2p_register_households WHERE internal_record_id = %s",
                      record_id("household", gid))[0]


def test_the_household_carries_its_address_and_its_disabled_archived_and_kind(world):
    world.farmers(8)
    world.household(900, 1, 2)
    world.household(901, 3, 4)
    world.household(902, 5, 6)
    world.household(903, 7, 8)
    world.source("UPDATE res_partner SET address = 'Kebele 03, house 12', kind = 1 WHERE id = 900")
    world.source("UPDATE res_partner SET disabled = now(), disabled_reason = 'moved away' WHERE id = 901")
    world.source("UPDATE res_partner SET active = false WHERE id = 902")
    world.source("UPDATE res_partner SET kind = 2 WHERE id = 903")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    status = "record_status, record_status_reason"
    assert household(world, 900, "address_line_1, " + status) == ("Kebele 03, house 12", "ACTIVE", None)
    assert household(world, 901, status) == ("INACTIVE", "moved away")
    assert household(world, 902, status) == ("ARCHIVED", "Archived in farmer profile")
    assert household(world, 903, status) == ("INACTIVE", "Not a household in farmer profile (group kind Family)")
    # its members take its status; its farmers keep their own
    assert world.one("SELECT count(*) FROM g2p_register_household_members WHERE link_internal_record_id = %s "
                     "AND record_status = 'INACTIVE'", record_id("household", 901)) == 2
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE record_status = 'ACTIVE'") == 8
    assert sorted(world.rows("SELECT odoo_id::text, field FROM migration.issue WHERE entity = 'household' "
                             "AND field IN ('active', 'kind')")) == [("902", "active"), ("903", "kind")]
    code, out = world.verify()
    assert code == 0, out[-3000:]
    # a later change of the household alone (its address) is brought by the next run
    world.source("UPDATE res_partner SET address = 'Kebele 04' WHERE id = 900")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert household(world, 900, "address_line_1")[0] == "Kebele 04"


def test_a_household_with_someone_who_is_not_a_farmer_is_compared_and_not_loaded_again(world):
    """Issue 54: verify left such a household out as changed, and a rerun took it as recomposed; a person alone who
    is not a farmer was taken as new on every run."""
    world.farmers(4)
    world.household(900, 1, 2, 3)
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id IN (3, 4)")  # 3 a member, 4 alone
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    n = world.counts()
    code, out = world.verify()
    assert code == 0, out[-3000:]
    assert "no household changed in farmer profile since the last run: expected 0, found" not in out, out[-3000:]
    # nothing changed in Gen1: a rerun does nothing, and loads nobody again
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.counts() == n
    assert world.one("SELECT count(*) FROM migration.change WHERE run_id = (SELECT max(run_id) FROM migration.run)") == 0
    assert set(world.progress().values()) == {"LOADED"}


def test_only_a_lone_farmer_marked_household_head_gets_a_household(world):
    """Decided 9 Dec 2026: a farmer in no household who is not marked household head has none in Gen2; someone alone
    who is not a farmer is not migrated. verify passes, and a rerun changes nothing."""
    world.farmers(4)
    world.source("UPDATE res_partner SET hh_is_household_head = 'no' WHERE id = 2")
    world.source("UPDATE res_partner SET hh_is_household_head = NULL WHERE id = 3")
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 4")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT count(*) FROM g2p_register_households") == 1  # farmer 1's
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE link_internal_record_id IS NULL") == 2
    assert world.one("SELECT count(*) FROM g2p_register_household_members") == 1
    assert world.one("SELECT count(*) FROM g2p_register_lands") == 6  # farmers 1, 2 and 3: two each
    n = world.counts()
    code, out = world.verify()
    assert code == 0, out[-3000:]
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.counts() == n
    assert world.one("SELECT count(*) FROM migration.change WHERE run_id = (SELECT max(run_id) FROM migration.run)") == 0
    # marked head since: the next run gives the household
    world.source("UPDATE res_partner SET hh_is_household_head = 'yes' WHERE id = 2")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT count(*) FROM g2p_register_farmers WHERE link_internal_record_id IS NULL") == 1
