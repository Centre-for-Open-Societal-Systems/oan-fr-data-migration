"""Cooperative, union and cluster answers: loaded as MembershipDetails, counted by the health report, compared by verify."""
from farmer_profile.transform import record_id


def fill(world):
    """Three farmers in no household: one answered all seven questions, one only said no, one answered none."""
    world.farmers(3)
    world.source("UPDATE res_partner SET is_member_of_primary_cooperative = 'yes', primary_cooperatives = 1, "
                 "is_member_of_cooperative_union = 'yes', cooperative_unions = 1, is_member_in_farmer_cluster = 'yes', "
                 "role_in_farmer_cluster = 'lead', primary_commodity = 2 WHERE id = 1")
    world.source("UPDATE res_partner SET is_member_of_primary_cooperative = 'no' WHERE id = 2")


def test_memberships_load_with_both_ids(world):
    fill(world)
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.rows("SELECT kind, odoo_id FROM migration.migrated_record WHERE kind = 'membership' ORDER BY 2") == \
        [("membership", 1), ("membership", 2)]
    row = world.rows("SELECT is_primary_cooperative_member, primary_cooperative_name, is_cooperative_union_member, "
                     "cooperative_union_name, is_farmer_cluster_member, farmer_cluster_role, primary_commodity "
                     "FROM g2p_register_membership_details WHERE internal_record_id = %s", record_id("membership", 1))
    assert row == [(True, "Wegahita", True, "Hadnet raya", True, "lead", "malt_barley")]
    assert world.one("SELECT is_primary_cooperative_member FROM g2p_register_membership_details "
                     "WHERE internal_record_id = %s", record_id("membership", 2)) is False
    assert world.one("SELECT count(*) FROM g2p_register_membership_details "
                     "WHERE link_internal_record_id = %s", record_id("farmer", 3)) == 0
    assert world.unlinked() == ([], [])


def test_the_health_report_counts_memberships_and_verify_compares_them(world):
    fill(world)
    world.migrate()
    world.health()
    assert world.measured("In Gen1", "membership")[0] == 2
    assert world.measured("Loaded", "membership")[0] == 2
    assert world.measured("Unexplained", "membership")[0] == 0
    # the values that arrived are counted field by field: Gen1's answer, Gen2's
    assert world.measured("Values lost without a reason", "membership")[0] == 0
    arrived = {v: (n, t) for v, n, t in world.rows(
        "SELECT split_value, count, total FROM migration_report.measure WHERE metric = 'Values that arrived' "
        "AND record_type = 'membership' AND snapshot_id = (SELECT max(snapshot_id) FROM migration_report.snapshot)")}
    assert arrived["primary_cooperatives -> primary_cooperative_name"] == (1, 1)
    assert arrived["primary_commodity -> primary_commodity"] == (1, 1)
    code, out = world.verify()
    assert code == 0, out[-4000:]
    # a wrong cooperative, a wrong answer and a missing record are differences
    world.rows("UPDATE g2p_register_membership_details SET primary_cooperative_name = 'Hiwet' "
               "WHERE internal_record_id = %s", record_id("membership", 1))
    world.rows("UPDATE g2p_register_membership_details SET is_primary_cooperative_member = true "
               "WHERE internal_record_id = %s", record_id("membership", 2))
    code, out = world.verify()
    assert code == 1, out[-4000:]
    text = (world.folder() / "summary.txt").read_text() + out
    for check in ("membership: primary cooperative", "membership: primary cooperative member"):
        assert check in text, (check, text[-4000:])
    world.rows("DELETE FROM g2p_register_membership_details")
    code, out = world.verify()
    assert code == 1 and "membership: a record for a farmer who answered" in (world.folder() / "summary.txt").read_text() + out


def test_a_cooperative_lost_without_a_reason_is_reported(world):
    fill(world)
    world.migrate()
    world.rows("UPDATE g2p_register_membership_details SET primary_cooperative_name = NULL")
    world.health()
    assert world.measured("Values lost without a reason", "membership")[0] == 1


def test_membership_answers_taken_back_in_gen1_set_the_record_inactive(world):
    fill(world)
    world.migrate()
    world.source("UPDATE res_partner SET is_member_of_primary_cooperative = NULL, primary_cooperatives = NULL, "
                 "is_member_of_cooperative_union = NULL, cooperative_unions = NULL, is_member_in_farmer_cluster = NULL, "
                 "role_in_farmer_cluster = NULL, primary_commodity = NULL WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT record_status FROM g2p_register_membership_details WHERE internal_record_id = %s",
                     record_id("membership", 1)) == "INACTIVE"
    assert world.one("SELECT record_status FROM g2p_register_membership_details WHERE internal_record_id = %s",
                     record_id("membership", 2)) == "ACTIVE"


def test_a_cooperative_the_farmer_typed_beside_other_is_loaded_and_compared(world):
    world.farmers(2)
    world.source("UPDATE res_partner SET is_member_of_primary_cooperative = 'yes', primary_cooperatives = 3, "
                 "is_member_of_cooperative_union = 'yes', cooperative_unions = 2, "
                 "additional_g2p_info = '{\"Primary Cooperative\": \"Typed Coop\", \"Cooperative Union\": \"Typed Union\"}' "
                 "WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    # a registry with the other_* columns (farmer-registry #543) keeps the pick, the typed name beside it
    has_other = world.one("SELECT count(*) FROM information_schema.columns WHERE table_name = "
                          "'g2p_register_membership_details' AND column_name = 'other_primary_cooperative'")
    assert world.rows("SELECT primary_cooperative_name, cooperative_union_name FROM g2p_register_membership_details "
                      "WHERE internal_record_id = %s", record_id("membership", 1)) == \
        [("Other PC", "Other CU") if has_other else ("Typed Coop", "Typed Union")]
    world.health()
    assert world.measured("Values lost without a reason", "membership")[0] == 0
    assert world.measured("Unexplained", "membership")[0] == 0
    code, out = world.verify()
    assert code == 0, out[-4000:]


def test_typed_beside_other_goes_to_the_registrys_other_columns(world):
    """farmer-registry #543: a cooperative or union picked as 'Other' keeps the pick and the name typed beside it; the
    land kebele typed beside 'Other' goes on the farmer's lands without a kebele. Verify compares both."""
    import pytest
    if not world.one("SELECT count(*) FROM information_schema.columns WHERE table_name = 'g2p_register_lands' "
                     "AND column_name = 'other_land_kebele'"):
        pytest.skip("this registry has no columns for what is typed beside 'Other' (farmer-registry #543)")
    world.farmers(1)  # lands 11 and 12
    world.source("INSERT INTO g2p_kebele VALUES (900, '140101101001', 'K') ON CONFLICT (id) DO NOTHING")
    world.source("UPDATE g2p_land_information SET land_kebele = 900 WHERE id = 11")
    world.source("UPDATE res_partner SET is_member_of_primary_cooperative = 'yes', primary_cooperatives = 3, "
                 "is_member_of_cooperative_union = 'yes', cooperative_unions = 2, additional_g2p_info = "
                 "'{\"Primary Cooperative\": \"Typed Coop\", \"Cooperative Union\": \"Typed Union\", \"Land Kebele\": \"Typed LK\"}' "
                 "WHERE id = 1")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.rows("SELECT primary_cooperative_name, other_primary_cooperative, cooperative_union_name, other_coop_union "
                      "FROM g2p_register_membership_details WHERE internal_record_id = %s", record_id("membership", 1)) == \
        [("Other PC", "Typed Coop", "Other CU", "Typed Union")]
    assert world.rows("SELECT internal_record_id, other_land_kebele FROM g2p_register_lands ORDER BY land_id") == \
        [(record_id("land", 11), None), (record_id("land", 12), "Typed LK")]
    code, out = world.verify()
    assert code == 0, out[-4000:]
    world.rows("UPDATE g2p_register_lands SET other_land_kebele = NULL")
    world.rows("UPDATE g2p_register_membership_details SET other_coop_union = 'Wrong'")
    code, out = world.verify()
    text = (world.folder() / "summary.txt").read_text() + out
    assert code == 1, out[-4000:]
    for check in ("land: the kebele typed beside 'Other' on each land without a kebele",
                  "membership: cooperative union typed beside 'Other'"):
        assert check in text, (check, text[-4000:])
