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


def test_a_household_without_exactly_one_head_is_not_migrated_and_its_farmers_are(world):
    """Decided 11 Dec 2026. 900: nobody has the Head membership, two are marked head, 2 is not a farmer. 901: nobody is
    the head in any way. 902: no Head membership, but 5 alone is marked head: migrated. 903: two Head memberships."""
    from farmer_profile import source
    from farmer_profile.health import HOUSEHOLDS_NO_HEAD, NO_HEAD as REASON
    from farmer_profile.transform import NO_HEAD, NO_HEAD_NOT_A_FARMER
    world.farmers(7)
    for gid, people in ((900, (1, 2)), (901, (3,)), (902, (4, 5)), (903, (6, 7))):
        world.household(gid, *people)
    kind = "UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET g2p_group_membership_kind_id = %s "
    world.source(kind % 4)
    world.source(kind % 1 + "WHERE g2p_group_membership_id IN (903006, 903007)")
    world.source("UPDATE res_partner SET hh_is_household_head = 'no' WHERE id IN (3, 4, 6, 7)")
    world.source("UPDATE res_partner SET is_farmer = 'no' WHERE id = 2")
    code, out = world.migrate()
    assert code == 0, out[-3000:]

    def placed():
        """(households in the register, its farmers without a household, all its farmers, household members)"""
        return tuple(world.one(f"SELECT count(*) FROM g2p_register_{q}") for q in (
            "households WHERE record_status = 'ACTIVE'", "farmers WHERE link_internal_record_id IS NULL", "farmers",
            "household_members WHERE record_status = 'ACTIVE'"))

    assert source.headless(world.gen1) == [900, 901, 903]
    assert placed() == (1, 4, 6, 2)
    assert world.one("SELECT household_head FROM g2p_register_households") == "Abebe5 Kebede Tola"
    assert world.one("SELECT count(*) FROM g2p_register_lands") == 12  # two of each farmer
    assert [k for k, r in world.issues("check") if r == NO_HEAD] == ["solo-1", "solo-3", "solo-6", "solo-7"]
    assert [k for k, r in world.issues("skipped") if r == NO_HEAD_NOT_A_FARMER] == ["solo-2"]
    code, out = world.verify()
    assert code == 0, out[-3000:]
    world.health()
    assert world.measured(HOUSEHOLDS_NO_HEAD, "household")[0] == 3
    assert world.measured("Out of scope, by reason", "household", REASON)[0] == 3
    assert world.measured("Out of scope, by reason", "member", REASON)[0] == 5
    assert world.measured("Loaded, of what should be", "household")[:2] == (1, 1)
    assert world.measured("Unexplained", "member")[0] == 0
    # a rerun changes nothing
    n = world.counts()
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.counts() == n
    assert world.one("SELECT count(*) FROM migration.change WHERE run_id = (SELECT max(run_id) FROM migration.run)") == 0
    # Gen1 has a head for 901 now: the next run brings it, and links its farmer
    world.source(kind % 1 + "WHERE g2p_group_membership_id = 901003")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert placed() == (2, 3, 6, 3)
    code, out = world.verify()
    assert code == 0, out[-3000:]


def test_a_household_without_a_head_that_is_a_copy_of_another_is_reported_as_one(world):
    """Gen1 production 24764: the same family as 24757 imported twice, its head lost (17 Dec 2026). 900: head 1 with
    2 and 3, not farmers. 901: 4 and 5, the same as 2 and 3 (names, gender, birth date, role), and no head. 902: 6,
    no head either, but nobody's twin: not a copy."""
    from farmer_profile import source
    from farmer_profile.health import NO_HEAD as REASON, NO_HEAD_COPY as COPY
    from farmer_profile.transform import NO_HEAD_COPY, NO_HEAD_NOT_A_FARMER
    world.farmers(6)
    world.household(900, 1, 2, 3)
    world.household(901, 4, 5)
    world.household(902, 6)
    world.source("UPDATE g2p_group_membership_g2p_group_membership_kind_rel SET g2p_group_membership_kind_id = 4 "
                 "WHERE g2p_group_membership_id IN (901004, 902006)")
    world.source("UPDATE res_partner p SET given_name = q.given_name, birthdate = q.birthdate FROM res_partner q "
                 "WHERE (p.id, q.id) IN ((4, 2), (5, 3))")
    world.source("UPDATE res_partner SET is_farmer = 'no', hh_is_household_head = 'no' WHERE id IN (2, 3, 4, 5, 6)")
    assert source.headless(world.gen1) == [901, 902]
    assert source.copies(world.gen1, [901, 902]) == {901: (900, {4: 2, 5: 3})}
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert [k for k, r in world.issues("skipped") if r == NO_HEAD_COPY] == ["solo-4", "solo-5"]
    assert [k for k, r in world.issues("skipped") if r == NO_HEAD_NOT_A_FARMER] == ["solo-6"]
    assert "2  people who are not farmers, in such a household that is a copy of another" in out, out[-3000:]
    assert world.one("SELECT count(*) FROM g2p_register_household_members WHERE record_status = 'ACTIVE'") == 3
    world.health()
    assert world.measured("Out of scope, by reason", "household", COPY)[0] == 1
    assert world.measured("Out of scope, by reason", "member", COPY)[0] == 2
    assert world.measured("Out of scope, by reason", "household", REASON)[0] == 1
    assert world.measured("Unexplained", "member")[0] == 0
