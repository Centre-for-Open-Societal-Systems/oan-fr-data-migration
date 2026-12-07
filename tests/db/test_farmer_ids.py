"""Farmer IDs: Gen1's numbers reserved in Gen2's ID generator, and never given to someone else."""
import csv

NUMBER = "1000000001"
FARMER_ID = "FR-" + NUMBER


def give_ids(world, *ids):
    """These farmers have a Farmer ID in Gen1: FR- and their unique_id."""
    for i in ids:
        world.source("UPDATE res_partner SET unique_id = %s, farmer_id = %s WHERE id = %s",
                     f"10000000{i:02d}", f"FR-10000000{i:02d}", i)


def pool(world):
    return dict(world.pool("SELECT id_value, status FROM id_pool_farmer"))


def reserve(world, *extra):
    return world.migrate("--reserve-ids", "--allocation-paused", *extra, pool=True)


def latest(world, command):
    return sorted((world.tmp / "out").glob(f"*-{command}"))[-1]


def test_check_lists_what_would_not_arrive(world):
    world.farmers(6)
    give_ids(world, 1)
    world.source("UPDATE res_partner SET farmer_id = 'FR-12' WHERE id = 2")                        # wrong format
    world.source("UPDATE res_partner SET farmer_id = 'FR-1000000003', unique_id = '1000000099' WHERE id = 3")
    world.source("UPDATE res_partner SET unique_id = %s WHERE id = 4", NUMBER)                     # repeated
    world.source("UPDATE res_partner SET farmer_id = 'FR-1000000005', unique_id = '1000000005' WHERE id = 5")
    code, out = world.migrate("--all")
    assert code == 0, out[-3000:]
    world.rows("UPDATE g2p_register_farmers SET functional_record_id = NULL WHERE first_name = 'Abebe5'")
    world.rows("UPDATE g2p_register_farmers SET functional_record_id = 'FR-1000000005' WHERE first_name = 'Abebe6'")
    code, out = world.migrate("--check-ids")
    assert code == 3, out[-3000:]
    with open(latest(world, "check-ids") / "farmer-ids.csv") as f:
        found = sorted((int(r["odoo_id"]), r["problem"]) for r in csv.DictReader(f))
    from farmer_profile import farmer_ids as F
    assert found == [(1, F.REPEATED), (2, F.ODD_FORMAT), (3, F.NOT_UNIQUE_ID), (5, F.IN_GEN2)]


def test_a_farmer_id_of_another_shape_is_carried_over_as_it_is(world):
    """It can be on cards and in other systems: listed, not held back. Spaces around it are left out."""
    world.farmers(4)
    world.source("UPDATE res_partner SET farmer_id = ' FR-12345678 ' WHERE id = 1")                   # 8 digits
    world.source("UPDATE res_partner SET farmer_id = 'fr-1000000002', unique_id = '1000000002' WHERE id = 2")
    world.source("UPDATE res_partner SET farmer_id = E'FR-1000000003\\t', unique_id = '1000000003' WHERE id = 3")
    code, out = world.migrate("--check-ids")
    assert code == 0, out[-3000:]
    with open(latest(world, "check-ids") / "farmer-ids.csv") as f:
        found = sorted((int(r["odoo_id"]), r["farmer_id"], r["problem"], r["holds_back_the_load"]) for r in csv.DictReader(f))
    from farmer_profile import farmer_ids as F
    assert found == [(1, "FR-12345678", F.ODD_FORMAT, "no"), (2, "fr-1000000002", F.ODD_FORMAT, "no")]
    assert reserve(world)[0] == 0
    assert pool(world) == {"1000000002": "TAKEN", "1000000003": "TAKEN"}  # 8 digits: Gen2 never makes it
    code, out = world.migrate("--all", pool=True)
    assert code == 0, out[-3000:]
    got = dict(world.rows("SELECT first_name, functional_record_id FROM g2p_register_farmers"))
    assert got.pop("Abebe4").startswith("TEMP-")  # none in Gen1: queued for one
    assert got == {"Abebe1": "FR-12345678", "Abebe2": "fr-1000000002", "Abebe3": "FR-1000000003"}
    world.health(pool=True)
    assert world.measured("Gen1 Farmer IDs not FR- and 10 digits, carried over as they are", "farmer")[:2] == (2, 3)
    assert world.measured("Gen1 Farmer IDs that arrived unchanged", "farmer") == (3, 3, "GREEN")


def test_the_same_farmer_id_twice_holds_back_the_load(world):
    world.farmers(2)
    world.source("UPDATE res_partner SET farmer_id = 'FR-12345678' WHERE id IN (1, 2)")
    code, out = world.migrate("--check-ids")
    assert code == 3, out[-3000:]
    with open(latest(world, "check-ids") / "farmer-ids.csv") as f:
        from farmer_profile import farmer_ids as F
        assert {(r["odoo_id"], r["problem"], r["holds_back_the_load"]) for r in csv.DictReader(f)} >= {
            ("1", F.REPEATED, "yes"), ("2", F.REPEATED, "yes")}


def test_check_is_clean_when_all_is_well(world):
    world.farmers(3)
    give_ids(world, 1, 2)
    code, out = world.migrate("--check-ids")
    assert code == 0, out[-3000:]
    assert "not reserved in Gen2's ID generator" not in out  # the pool was not given


def test_reserve_marks_every_gen1_number_taken(world):
    world.farmers(4)
    give_ids(world, 1)
    world.source("UPDATE res_partner SET unique_id = '1000000002', is_farmer = 'no' WHERE id = 2")   # no Farmer ID
    world.source("UPDATE res_partner SET unique_id = '1000000003', active = false WHERE id = 3")    # archived
    world.pool("INSERT INTO id_pool_farmer (id_value) VALUES ('1000000001'), ('5000000001')")       # AVAILABLE
    world.pool("INSERT INTO id_pool_farmer (id_value, status) VALUES ('1000000002', 'TAKEN')")
    code, out = reserve(world)
    assert code == 0, out[-3000:]
    assert pool(world) == {"1000000001": "TAKEN", "1000000002": "TAKEN", "1000000003": "TAKEN",
                           "5000000001": "AVAILABLE"}
    assert "added as TAKEN: 1" in out and "AVAILABLE, now TAKEN: 1" in out and "already TAKEN: 1" in out
    code, out = reserve(world)  # again: nothing changes
    assert code == 0 and "already TAKEN: 3" in out and len(pool(world)) == 4


def test_reserve_needs_allocation_paused(world):
    world.farmers(1)
    give_ids(world, 1)
    code, out = world.migrate("--reserve-ids", pool=True)
    assert code == 1 and "--allocation-paused" in out and pool(world) == {}
    world.rows("INSERT INTO g2p_functional_id_generation_queue (queue_id, register_id, internal_record_id, "
               "id_allocation_status, id_allocation_no_of_attempts, id_updation_status, id_updation_no_of_attempts) "
               "VALUES ('q', 'r-f', 'x', 'PROCESSING', 0, 'NOT_APPLICABLE', 0)")
    code, out = reserve(world)
    assert code == 1 and "PROCESSING" in out and pool(world) == {}


def test_a_dry_run_reserves_nothing(world):
    world.farmers(1)
    give_ids(world, 1)
    code, out = world.migrate("--reserve-ids", "--dry-run", pool=True)
    assert code == 0, out[-3000:]
    assert "added as TAKEN: 1" in out and pool(world) == {}


def test_a_load_refuses_a_farmer_id_not_reserved(world):
    world.farmers(3)
    give_ids(world, 1)
    code, out = world.migrate("--all", pool=True)
    assert code == 1 and "--reserve-ids" in out, out[-3000:]
    assert world.counts()["farmers"] == 0 and not world.one("SELECT to_regclass('migration.run') IS NOT NULL")
    assert reserve(world)[0] == 0
    code, out = world.migrate("--all", pool=True)
    assert code == 0, out[-3000:]
    assert world.one("SELECT functional_record_id FROM g2p_register_farmers WHERE first_name = 'Abebe1'") == FARMER_ID
    # a later run: a farmer Gen1 gave a number since is refused until it is reserved too
    world.farmers(1, 50)
    world.source("UPDATE res_partner SET unique_id = '1000000050', farmer_id = 'FR-1000000050' WHERE id = 50")
    assert world.migrate("--all", pool=True)[0] == 1 and world.counts()["farmers"] == 3
    assert reserve(world)[0] == 0 and world.migrate("--all", pool=True)[0] == 0 and world.counts()["farmers"] == 4


def test_a_load_without_the_pool(world):
    world.farmers(2)
    give_ids(world, 1)
    code, out = world.migrate("--all", IDGEN_DSN="", pool=True)
    assert code == 1 and "IDGEN_DSN is not set" in out and world.counts()["farmers"] == 0
    code, out = world.migrate("--all", "--dry-run", IDGEN_DSN="", pool=True)  # says so, and goes on
    assert code == 0 and "would refuse" in out, out[-3000:]
    code, out = world.migrate("--all")  # --no-id-reservation
    assert code == 0 and "NOT checked" in out and world.counts()["farmers"] == 2


def test_no_farmer_id_nothing_to_check(world):
    world.farmers(2)
    code, out = world.migrate("--all", IDGEN_DSN="", pool=True)
    assert code == 0, out[-3000:]


def test_a_number_is_never_written_over(world):
    """The allocation worker writes over a record's number: a farmer with one must have no request waiting."""
    world.farmers(2)
    give_ids(world, 1)
    assert world.migrate("--all")[0] == 0
    world.rows("INSERT INTO g2p_functional_id_generation_queue (queue_id, register_id, internal_record_id, "
               "id_allocation_status, id_allocation_no_of_attempts, id_updation_status, id_updation_no_of_attempts) "
               "SELECT 'q1', 'r-f', internal_record_id, 'PENDING', 0, 'NOT_APPLICABLE', 0 FROM g2p_register_farmers "
               "WHERE functional_record_id = %s", FARMER_ID)
    code, out = world.migrate("--finalize-only")
    assert code == 1 and "would write over it" in out, out[-3000:]
    world.health()
    assert world.measured("Farmers with a number, waiting in Gen2's queue for another", "farmer")[:2] == (1, None)
    assert world.measured("Farmers with a number, waiting in Gen2's queue for another", "farmer")[2] == "RED"


def test_health_flags(world):
    world.farmers(3)
    give_ids(world, 1, 2)
    assert reserve(world)[0] == 0 and world.migrate("--all", pool=True)[0] == 0
    world.health(pool=True)
    for metric in ("Gen1 numbers not reserved in Gen2's ID generator", "Gen1 numbers that another farmer has in Gen2",
                   "Farmers in Gen2 the migration did not load"):
        assert world.measured(metric, "farmer")[2] == "GREEN", metric
    assert world.measured("Gen1 numbers not reserved in Gen2's ID generator", "farmer")[:2] == (0, 2)
    # a person Gen1 gave a number since; a Gen1 number on another farmer; a farmer not from Gen1
    world.source("UPDATE res_partner SET unique_id = '1000000003' WHERE id = 3")
    world.rows("UPDATE g2p_register_farmers SET functional_record_id = 'FR-7000000007' WHERE first_name = 'Abebe2'")
    world.rows("UPDATE g2p_register_farmers SET functional_record_id = 'FR-1000000002' WHERE first_name = 'Abebe3'")
    world.rows("DELETE FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 1")
    code, out = world.health(pool=True)
    assert code == 3, out[-3000:]
    assert world.measured("Gen1 numbers not reserved in Gen2's ID generator", "farmer") == (1, 3, "RED")
    # Abebe3 has Abebe2's number; Abebe1 is no longer the migration's, so FR-1000000001 is someone else's too
    assert world.measured("Gen1 numbers that another farmer has in Gen2", "farmer") == (2, None, "RED")
    assert world.measured("Farmers in Gen2 the migration did not load", "farmer") == (1, None, "RED")


def test_health_without_the_pool_is_not_checked(world):
    world.farmers(2)
    world.migrate()
    assert world.health()[0] == 0
    assert world.measured("Gen1 numbers not reserved in Gen2's ID generator", "farmer")[2] == "NOT CHECKED"


def test_a_farmer_without_a_farmer_id_is_given_none(world):
    """Issue 51: the migration does not ask Gen2 for a Farmer ID. A Farmer ID farmer profile gives
    later arrives with the next run, unless Gen2 has one by then."""
    world.farmers(3)
    give_ids(world, 1)
    code, out = world.migrate("--all")
    assert code == 0, out[-3000:]
    ids = dict(world.rows("SELECT first_name, functional_record_id FROM g2p_register_farmers"))
    assert ids == {"Abebe1": "FR-1000000001", "Abebe2": None, "Abebe3": None}
    assert world.one("SELECT count(*) FROM g2p_functional_id_generation_queue WHERE register_id = 'r-f'") == 0
    assert world.one("SELECT count(*) FROM g2p_functional_id_generation_queue WHERE register_id = 'r-h'") == 3
    code, out = world.verify()
    assert code == 0, out[-3000:]
    assert "Farmer: records without a Farmer ID (none in farmer profile)" in out
    # farmer profile gives 2 and 3 a Farmer ID; Gen2 gave 3 one meanwhile, which stays
    give_ids(world, 2, 3)
    world.rows("UPDATE g2p_register_farmers SET functional_record_id = 'FR-7000000007' WHERE first_name = 'Abebe3'")
    code, out = world.migrate("--all")
    assert code == 0, out[-3000:]
    ids = dict(world.rows("SELECT first_name, functional_record_id FROM g2p_register_farmers"))
    assert ids == {"Abebe1": "FR-1000000001", "Abebe2": "FR-1000000002", "Abebe3": "FR-7000000007"}
