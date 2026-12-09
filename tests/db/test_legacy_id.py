"""The Gen1 row id is written to Gen2's legacy_id on farmers and households, and records already in get it."""


def ids(world, table):
    return sorted(r[0] for r in world.rows(f"SELECT legacy_id FROM g2p_register_{table}"))


def test_legacy_id_is_the_gen1_row_id_of_farmers_and_households(world):
    world.farmers(3)
    world.household(9001, 1, 2)
    world.source("UPDATE res_partner SET state = 'approved'")
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert ids(world, "farmers") == ["1", "2", "3"]
    # the Gen1 household, and the one made for farmer 3 who is in none, which has no Gen1 row
    assert world.one("SELECT legacy_id FROM g2p_register_households WHERE internal_record_id IN "
                     "(SELECT gen2_id FROM migration.migrated_record WHERE kind = 'household')") == "9001"
    assert world.one("SELECT count(*) FROM g2p_register_households WHERE legacy_id IS NULL") == 1
    world.health()
    assert world.measured("Records without their Gen1 row id", "farmer")[0] == 0
    assert world.measured("Records without their Gen1 row id", "household")[0] == 0


def test_a_record_loaded_before_gets_its_legacy_id_on_the_next_run(world):
    world.farmers(2)
    world.household(9001, 1, 2)
    world.source("UPDATE res_partner SET state = 'approved'")
    assert world.migrate()[0] == 0
    # as loaded by a migration that did not write it: no legacy_id, and the fingerprint without its part
    world.rows("UPDATE g2p_register_farmers SET legacy_id = NULL")
    world.rows("UPDATE g2p_register_households SET legacy_id = NULL")
    world.rows("UPDATE migration.household_progress SET fingerprint = fingerprint - 'legacy_id'")
    world.health()
    assert world.measured("Records without their Gen1 row id", "farmer")[0] == 2
    code, out = world.migrate()
    assert code == 0, out[-3000:]
    assert ids(world, "farmers") == ["1", "2"]
    assert world.one("SELECT legacy_id FROM g2p_register_households") == "9001"
    world.health()
    assert world.measured("Records without their Gen1 row id", "farmer")[0] == 0
