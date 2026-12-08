"""Livestock, farm inputs and the IDs of a household member: what the health report counts and verify compares."""
from farmer_profile.transform import record_id

ID_MEMBER_METRIC = "Gen1 IDs not carried: the person is not a farmer, and their member record has no column for the type"


def fill(world, not_a_farmer=False):
    """A household of two farmers, one alone; livestock and farm inputs for the first.
    not_a_farmer: a third person in the household is not a farmer, and so is not migrated."""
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


def test_a_person_who_is_not_a_farmer_is_not_migrated_nor_their_ids(world):
    """Someone who is not a farmer is not migrated: no member record, so none of their IDs are carried or reported."""
    fill(world, not_a_farmer=True)
    world.source("INSERT INTO g2p_id_type VALUES (4, 'Mavuno Farmer ID')")
    world.source("INSERT INTO g2p_reg_id (id, partner_id, id_type, value) VALUES (1, 1, 3, 'RID-1'), (2, 3, 3, 'RID-3'), "
                 "(3, 3, 4, 'MV-3'), (4, 3, 1, '1234 5678 9012')")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT rid FROM g2p_register_farmers WHERE internal_record_id = %s", record_id("farmer", 1)) == "RID-1"
    assert world.one("SELECT count(*) FROM g2p_register_household_members WHERE internal_record_id = %s",
                     record_id("member", 900003)) == 0
    assert world.rows("SELECT entity, odoo_id, value FROM migration.issue WHERE field = 'reg_ids'") == []
    world.health()
    assert world.measured(ID_MEMBER_METRIC, "member")[0] == 0
    # verify compares the household (issue 54: it was skipped as changed)
    code, out = world.verify()
    assert code == 0, out[-3000:]
    assert "changed in farmer profile since the last run" not in out