"""Gen1's is_duplicated flag reaches Gen2's Farmer.is_duplicated: true, false or empty, as in Gen1."""


def test_the_flag_is_carried_and_a_flagged_farmer_is_written_again_when_it_changes(world):
    world.farmers(3)
    world.source("UPDATE res_partner SET state = 'approved'")
    world.source("UPDATE res_partner SET is_duplicated = true WHERE id = 1")
    world.source("UPDATE res_partner SET is_duplicated = false WHERE id = 2")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert dict(world.rows("SELECT legacy_id, is_duplicated FROM g2p_register_farmers")) == {"1": True, "2": False, "3": None}
    assert [r[1] for r in world.issues("check") if "duplicate" in r[1]] == [
        "flagged as a duplicate in farmer profile, and approved: worth a look"]
    # Gen1 changes the flag later: the farmer is written again
    world.source("UPDATE res_partner SET is_duplicated = true WHERE id = 3")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT is_duplicated FROM g2p_register_farmers WHERE legacy_id = '3'") is True


def test_a_gen1_database_without_the_column_still_migrates(world):
    world.farmers(1)
    world.source("UPDATE res_partner SET state = 'approved'")
    world.source("ALTER TABLE res_partner DROP COLUMN is_duplicated")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert world.one("SELECT is_duplicated FROM g2p_register_farmers") is None
