"""prepare() runs the registry's hooks in memory; the SQL it loads with is well formed."""
from datetime import date, datetime

from test_transform import data, farmer, land  # noqa: F401  (the same hand-made rows)


def test_prepare_runs_the_registry_hooks_without_a_database(models, pack_root):
    from farmer_profile import load
    from farmer_profile.codes import PackCodes
    from farmer_profile.geo import Geo
    from farmer_profile.transform import Transformer
    result = Transformer(PackCodes(pack_root), Geo(pack_root))(data([farmer(1)], lands=[land(1, 1)]))
    prepared = load.prepare(result)
    names, rows = prepared.tables["g2p_register_farmers"]
    row = dict(zip(names, rows[0]))
    assert row["record_name"] and "Abebe" in row["record_name"]          # core's / the extension's name hook
    assert row["search_text"] and "abebe" in row["search_text"].lower()  # core's search hook
    assert row["record_status"] == "ACTIVE"
    names, rows = prepared.tables["g2p_register_lands"]
    assert dict(zip(names, rows[0]))["record_name"]
    assert list(prepared.tables) == ["g2p_register_households", "g2p_register_farmers",  # parents first
                                     "g2p_register_household_members", "g2p_register_farmer_phones",
                                     "g2p_register_lands", "g2p_register_crops", "g2p_register_livestocks",
                                     "g2p_register_farm_inputs", "g2p_register_membership_details"]


def test_copy_text_format():
    from farmer_profile.load import copy_data
    line = copy_data([(None, True, "a\tb\nc\\d", {"k": [1, "é"]}, date(2020, 1, 2), datetime(2020, 1, 2, 3, 4, 5), 1.5)])
    assert line == '\\N\tt\ta\\tb\\nc\\\\d\t{"k": [1, "é"]}\t2020-01-02\t2020-01-02T03:04:05\t1.5\n'


def test_sql_file_is_one_transaction(tmp_path):
    from farmer_profile.load import Prepared, SqlFile
    p = Prepared()
    p.tables["g2p_register_crops"] = (["internal_record_id", "commodity"], [("x", "CROP_TEFF")])
    f = SqlFile(tmp_path / "m.sql", ["header"])
    f.add(p)
    f.finish([], [("queue", "SELECT 1")])
    text = (tmp_path / "m.sql").read_text()
    assert text.index("BEGIN;") < text.index("COPY") < text.index("INSERT INTO") < text.index("SELECT 1") < text.index("COMMIT;")
    assert "ON CONFLICT (internal_record_id) DO NOTHING" in text
    assert "x\tCROP_TEFF\n\\.\n" in text


def test_a_draft_farmer_is_prepared_for_the_intake_form(models, pack_root):
    """The submission and the intake tables, finished with the registry's hooks, parents first."""
    from farmer_profile import load
    from farmer_profile.codes import PackCodes
    from farmer_profile.geo import Geo
    from farmer_profile.transform import Transformer, submission_id
    result = Transformer(PackCodes(pack_root), Geo(pack_root))(
        data([farmer(1, state="draft", farmer_id="FR-0123456789")], lands=[land(1, 1)]))
    prepared = load.prepare(result)
    assert [t for t in prepared.tables if t.startswith("g2p_intake_form_")] == [
        "g2p_intake_form_submissions", "g2p_intake_form_households", "g2p_intake_form_farmers",
        "g2p_intake_form_household_members", "g2p_intake_form_lands"]   # no empty intake tables
    assert not any(rows for t, (_, rows) in prepared.items() if t.startswith("g2p_register_"))  # none for the register
    names, rows = prepared.tables["g2p_intake_form_submissions"]
    sub = dict(zip(names, rows[0]))
    assert (sub["submission_id"], sub["draft_status"], sub["approval_status"]) == (submission_id(1), "DRAFT", "PENDING")
    assert sub["deduplication_status_vs_register"] == "PENDING"  # the model's default, filled in
    names, rows = prepared.tables["g2p_intake_form_farmers"]
    row = dict(zip(names, rows[0]))
    assert row["submission_id"] == submission_id(1) and row["functional_record_id"] is None
    assert row["record_name"] and "Abebe" in row["record_name"]  # the same hooks as for the register
    # an intake table has no ids of the submissions; its own rows are found by internal_record_id
    assert prepared.ids("g2p_intake_form_submissions") == []
    assert len(prepared.ids("g2p_intake_form_farmers")) == 1


def test_a_register_batch_has_no_intake_tables(models, pack_root):
    from farmer_profile import load
    from farmer_profile.codes import PackCodes
    from farmer_profile.geo import Geo
    from farmer_profile.transform import Transformer
    prepared = load.prepare(Transformer(PackCodes(pack_root), Geo(pack_root))(data([farmer(1)])))
    assert not [t for t in prepared.tables if t.startswith("g2p_intake_form_")]


def test_the_intake_tables_conflict_on_their_own_keys():
    from farmer_profile.load import conflict_columns, insert_sql, register_twin
    assert conflict_columns("g2p_register_farmers") == ("internal_record_id",)
    assert conflict_columns("g2p_intake_form_farmers") == ("submission_id", "internal_record_id")
    assert conflict_columns("g2p_intake_form_submissions") == ("submission_id",)
    assert "ON CONFLICT (submission_id, internal_record_id) DO NOTHING" in insert_sql("g2p_intake_form_lands", ["a"])
    assert "ON CONFLICT (submission_id) DO NOTHING" in insert_sql("g2p_intake_form_submissions", ["a"])
    assert register_twin("g2p_intake_form_lands") == "g2p_register_lands"
    assert register_twin("g2p_intake_form_submissions") is None and register_twin("g2p_register_lands") is None
