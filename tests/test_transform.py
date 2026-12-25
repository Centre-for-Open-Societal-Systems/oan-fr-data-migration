"""The transform on hand-made farmer profile rows: no database."""
from datetime import date, datetime

import pytest

from farmer_profile import fieldmap as F


@pytest.fixture(scope="module")
def transformer(models, pack_root):
    from farmer_profile.codes import PackCodes
    from farmer_profile.geo import Geo
    from farmer_profile.transform import Transformer
    return Transformer(PackCodes(pack_root), Geo(pack_root))


def farmer(id_, **kw):
    row = dict.fromkeys(
        "given_name family_name gf_name_eng first_name_amh family_name_amh gf_name_amh first_name_other "
        "family_name_other gf_name_other gender birthdate birthdate_not_exact age_int martial_status education is_disabled farming_type "
        "has_personal_phone has_national_id hh_is_household_head is_psnp_user email registration_date partner_latitude "
        "partner_longitude farmer_id state rejection_reason odk_instance_id is_duplicated size_of_family "
        "number_of_children_in_family number_of_males_in_family number_of_females_in_family "
        "other_family_member_own_land other_farmer_in_hh father_included mother_included is_farmer occupation address "
        "disabled disabled_reason additional_g2p_info enumerator_name enumerator_user_id data_collection_date "
        "enum_latitude enum_longitude enum_altitude enum_accuracy language import_source region_code region_name "
        "zone_code zone_name woreda_code woreda_name kebele_code kebele_name creator approved_at approved_by "
        "do_you_use_fertilizer do_you_use_pesticide do_you_use_insecticide do_you_use_improved_seed "
        "amount_fertilizer_utilized amount_pesticide_utilized amount_insecticide_utilized amount_improved_seed_utilized "
        "access_to_machinery irrigation_types has_finance_access is_member_of_primary_cooperative primary_cooperative "
        "is_member_of_cooperative_union cooperative_union is_member_in_farmer_cluster role_in_farmer_cluster "
        "primary_commodity".split())
    row.update(id=id_, is_farmer="yes", hh_is_household_head="yes", given_name="Abebe", family_name="Kebede", gf_name_eng="Tola", gender="male",
               birthdate=date(1980, 1, 1), state="approved", create_date=datetime(2025, 1, 1),
               write_date=datetime(2025, 2, 1))
    row.update(kw)
    return row


def data(farmers, **kw):
    out = {"farmers": farmers, "households": [], "memberships": [], "ids": [], "incomes": [], "phones": [],
           "lands": [], "crops": [], "livestock": [], "inputs": []}
    out.update(kw)
    return out


def phone(id_, partner, number, kind=None, disabled=None):
    return {"id": id_, "partner_id": partner, "phone_no": number, "phone_type": kind, "disabled": disabled,
            "creator": None, "create_date": datetime(2025, 1, 1), "write_date": datetime(2025, 1, 1)}


def test_farmer_alone_gets_a_household_and_names(transformer):
    out = transformer(data([farmer(1)]))
    f = out.farmers[0]
    assert (f["first_name"], f["middle_name"], f["last_name"]) == ("Abebe", "Kebede", "Tola")
    assert f["gender"] == "Male" and f["record_status"] == "ACTIVE"
    assert len(out.households) == 1 and out.members[0]["is_head"] and out.members[0]["relationship_to_the_head"] == "Head"
    assert f["link_internal_record_id"] == out.households[0]["internal_record_id"]
    assert any(i.field == "household" for i in out.issues)


def test_a_farmer_who_is_not_the_head_has_their_relationship_on_the_farmer_record(transformer):
    """The same Gen1 kind as on their household member record; the head has none (a registry without the column:
    left out)."""
    out = transformer(data(
        [farmer(1), farmer(2, hh_is_household_head="no")], households=[{"id": 900}],
        memberships=[{"id": 11, "household_id": 900, "farmer_id": 1, "kinds": "Head"},
                     {"id": 12, "household_id": 900, "farmer_id": 2, "kinds": "Wife - Head"}]))
    from farmer_profile.transform import record_id
    head = next(f for f in out.farmers if f["internal_record_id"] == record_id("farmer", 1))
    wife = next(f for f in out.farmers if f["internal_record_id"] == record_id("farmer", 2))
    wife_member = next(m for m in out.members if m["internal_record_id"] == record_id("member", 12))
    if transformer.has_column("Farmer", "relationship_to_head"):
        assert head["relationship_to_head"] is None
        assert wife["relationship_to_head"] == wife_member["relationship_to_the_head"] and wife["relationship_to_head"]
    else:
        assert "relationship_to_head" not in wife


def test_nrlais_as_the_land_api_answered_gen1(transformer):
    """The answer as open text (reported while the registry has no column); the status and time only where NRLAIS
    found the land or said it has none."""
    t = datetime(2026, 11, 20, 8, 0)
    out = transformer(data([farmer(1)], lands=[
        land(1, 1, api_response_status="found", integration_status="valid", api_last_attempted_at=t),
        land(2, 1, api_response_status="not_found", integration_status="invalid", api_last_attempted_at=t),
        land(3, 1, api_response_status="api_error", integration_status="invalid", api_last_attempted_at=t),
        land(4, 1, integration_status="invalid")]))
    rows = {l["land_id"]: l for l in out.lands}
    if transformer.has_column("Land", "nrlais_status"):
        assert [(rows[k]["nrlais_status"], rows[k]["nrlais_checked_at"]) for k in ("L1", "L2", "L3", "L4")] == \
            [("valid", t), ("invalid", t), (None, None), (None, None)]
    if transformer.has_column("Land", "nrlais_response"):
        assert rows["L1"]["nrlais_response"] == "found" and rows["L4"].get("nrlais_response") is None
    else:
        left = sorted((i.odoo_id, i.value) for i in out.issues if i.field == "api_response_status")
        assert left == [(1, "found"), (2, "not_found"), (3, "api_error")]


def test_knows_exact_birth_date_is_approximate_birthdate_the_other_way_round(transformer):
    out = transformer(data([farmer(1, birthdate_not_exact=True), farmer(2, birthdate_not_exact=False),
                            farmer(3, birthdate=None, hh_is_household_head="no")]))
    if transformer.has_column("Farmer", "knows_exact_birth_date"):
        from farmer_profile.transform import record_id
        got = {f["internal_record_id"]: f["knows_exact_birth_date"] for f in out.farmers}
        assert [got[record_id("farmer", i)] for i in (1, 2, 3)] == [False, True, None]


def test_household_size_is_the_heads_answer_never_counted(transformer):
    """Gen1's answers as they are: no answer stays empty, whatever the number of members."""
    out = transformer(data([farmer(1)]))
    assert out.households[0]["size_of_group"] is None
    out = transformer(data([farmer(1, size_of_family=6, number_of_males_in_family=3, number_of_females_in_family=3)]))
    h = out.households[0]
    assert (h["size_of_group"], h["number_of_male_members"], h["number_of_female_members"]) == (6, 3, 3)


def test_names_in_amharic_and_in_the_farmers_language_are_both_kept(transformer):
    """Issue #35: each set of names in its own columns; primary_Language is the farmer's language."""
    amharic = dict(first_name_amh="አበበ", family_name_amh="ከበደ", gf_name_amh="ቶላ")
    other = dict(first_name_other="Caalaa", family_name_other="Gammachuu", gf_name_other="Tolaa")
    for names, language in ((amharic, "Amharic"), (other, "Afaan Oromoo"), ({**amharic, **other}, "Afaan Oromoo")):
        out = transformer(data([farmer(1, language=language, **names)]))
        f, m = out.farmers[0], out.members[0]
        for row in (f, m):
            assert [row[k] for k in ("first_name_amharic", "father_name_amharic", "grandfather_name_amharic")] == \
                [names.get(k) for k in ("first_name_amh", "family_name_amh", "gf_name_amh")]
            assert [row[k] for k in ("first_name_local", "middle_name_local", "last_name_local")] == \
                [names.get(k) for k in ("first_name_other", "family_name_other", "gf_name_other")]
        code = language  # the pack's code is Gen1's name since openg2p-data PR 94
        assert (f["mother_tongue"], f["language_spoken"], f["local_language"]) == (code, code, None)
        assert not [i for i in out.issues if i.field == "first_name_other"]


def test_names_gen2_would_refuse_for_their_language_are_kept_and_reported(transformer):
    """Gen2's form wants Amharic names in Ge'ez script, and a language for names in the farmer's language."""
    out = transformer(data([farmer(1, first_name_other="Caalaa", language="Amharic")]))
    assert out.farmers[0]["first_name_local"] == "Caalaa"
    assert [(i.severity, i.field) for i in out.issues if i.field == "first_name_other"] == [("check", "first_name_other")]
    out = transformer(data([farmer(1, first_name_other="Caalaa")]))
    assert [i.reason for i in out.issues if i.field == "first_name_other"] == [
        "Farmer's language: the name is entered in the farmer's language, but no language is chosen. "
        "Choose the language it is written in."]


def test_ids_of_a_type_without_a_gen2_column_are_reported_not_their_value(transformer):
    """Issue #42."""
    out = transformer(data([farmer(1)], ids=reg_ids(1, **{"Unknown type": "998877", "Mavuno Farmer ID": "MV-1", "PSUT": " 00-P 7 "})))
    assert out.farmers[0]["pula_id"] == "MV-1"
    assert out.farmers[0]["psut"] == " 00-P 7 "
    assert [(i.severity, i.entity, i.odoo_id, i.field, i.value, i.reason) for i in out.issues if i.field == "reg_ids"] == \
        [("dropped", "farmer", 1, "reg_ids", "Unknown type", "no Gen2 column for this ID type")]


def test_ids_a_household_member_has_no_column_for_are_reported(transformer):
    """A person who is not a farmer has only a member record: it has the Fayda ID and the ODK member ID."""
    ids = reg_ids(1, RID="R-1", **{"Mavuno Farmer ID": "MV-1", "Member ODK ACK ID": "M-1", "UID": "123456789012"})
    out = transformer(data([farmer(1, is_farmer="no")], ids=ids))
    assert not out.farmers
    assert [(i.severity, i.entity, i.value) for i in out.issues if i.field == "reg_ids"] == \
        [("dropped", "household_member", "RID"), ("dropped", "household_member", "Mavuno Farmer ID")]
    # a farmer keeps all of theirs
    out = transformer(data([farmer(1)], ids=ids))
    assert out.farmers[0]["rid"] == "R-1" and not [i for i in out.issues if i.field == "reg_ids"]


def test_a_farmers_odk_member_id_is_on_the_farmer_and_on_their_member_record(transformer):
    """Gen1's Member ODK ACK ID of a farmer: on the Farmer record too, where the registry has the column (1.0.7)."""
    ids = reg_ids(1, **{"Member ODK ACK ID": "M-1", "Farmer ODK ACK ID": "F-1"})
    out = transformer(data([farmer(1)], households=[{"id": 900}],
                           memberships=[{"id": 11, "household_id": 900, "farmer_id": 1, "kinds": "Head"}], ids=ids))
    from farmer_profile.transform import record_id
    f = out.farmers[0]
    assert f["odk_farmer_id"] == "F-1"
    if transformer.has_column("Farmer", "odk_member_id"):
        assert f["odk_member_id"] == "M-1"
    else:
        assert "odk_member_id" not in f
    member = next(m for m in out.members if m["internal_record_id"] == record_id("member", 11))
    assert member["odk_member_id"] == "M-1"
    # no Member ODK ACK ID in Gen1: none on the farmer either
    out = transformer(data([farmer(1)], ids=reg_ids(1, **{"Farmer ODK ACK ID": "F-1"})))
    assert out.farmers[0].get("odk_member_id") is None


def test_a_second_id_of_a_type_keeps_the_first_and_is_reported(transformer):
    """Issue #42: the same value twice (spaces aside) is not reported."""
    ids = [{"partner_id": 1, "id_type": "FAN", "value": v} for v in (
        "1111222233334444", "1111 2222 3333 4444", "9999888877776666")]
    out = transformer(data([farmer(1)], ids=ids))
    assert out.farmers[0]["foundational_id"] == "1111222233334444"
    assert [(i.severity, i.value, i.reason) for i in out.issues if i.field == "reg_ids"] == \
        [("check", "FAN", "more than one FAN: the first is kept")]
    # nothing is reported for a person who is not migrated
    out = transformer(data([farmer(1)], ids=[{"partner_id": 2, "id_type": "PSUT", "value": "1"}]))
    assert not [i for i in out.issues if i.field == "reg_ids"]


def test_free_text_answers_go_to_their_columns(transformer):
    import json
    answers = {"woreda": "Typed W", "Kebele ": "Typed K", "Primary Language": "Typed L", "Region": "Typed R",
               "Zone": "Typed Z", "Household Income": "Bees", "Primary Cooperative": "Coop", "Land Kebele": "",
               "Cooperative Union": None}
    out = transformer(data([farmer(1, region_name="Amhara", additional_g2p_info=json.dumps(json.dumps(answers)))]))
    f = out.farmers[0]
    have = transformer.has_column("Farmer", "other_woreda")
    assert (f.get("other_woreda"), f.get("other_kebele"), f.get("other_language")) == \
        (("Typed W", "Typed K", "Typed L") if have else (None, None, None))
    # Gen1's own region name is kept; the zone it left empty takes the typed one
    assert (f["region_name"], f["zone_name"]) == ("Amhara", "Typed Z")
    assert f["income_sources"] == ["other"] and f["source_of_income_other"] == "Bees"
    assert f["woreda_name"] is None and f["kebele_name"] is None
    dropped = sorted((i.field, i.reason) for i in out.issues if i.field.startswith("additional_g2p_info"))
    # no pick and a typed cooperative: 'Other PC' on a registry with other_primary_cooperative, else left out
    expected = [] if transformer.has_column("MembershipDetails", "other_primary_cooperative") else \
        [("additional_g2p_info.primarycooperative", "typed name beside a list answer that is not 'Other' (or beside none): left out")]
    if not have:
        expected += [(f"additional_g2p_info.{q}", f"free-text answer: this registry has no {c} column yet")
                     for q, c in (("kebele", "other_kebele"), ("primarylanguage", "other_language"),
                                  ("woreda", "other_woreda"))]
    assert dropped == sorted(expected)
    # the report names the question, never what was typed
    assert all(i.value is None for i in out.issues if i.field.startswith("additional_g2p_info"))


def test_free_text_answers_on_a_registry_with_the_other_columns(transformer, monkeypatch):
    import json
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: True))
    answers = {"Woreda": "Typed W", "kebele": "Typed K", "Primary Language": "Typed L"}
    out = transformer(data([farmer(1, woreda_name="Gen1 W", additional_g2p_info=json.dumps(answers))]))
    f = out.farmers[0]
    assert (f["other_woreda"], f["other_kebele"], f["other_language"], f["woreda_name"]) == \
        ("Typed W", "Typed K", "Typed L", "Gen1 W")
    assert not [i for i in out.issues if i.field.startswith("additional_g2p_info")]


def test_an_odk_language_answer_gen1_did_not_match_is_the_language(transformer, monkeypatch):
    """Gen1's ODK import kept "other" as a typed answer and left the language empty: it is the list's Other. A language
    Gen1 has, or one typed in words, stays as it was."""
    import json
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: True))
    out = transformer(data([farmer(1, additional_g2p_info=json.dumps(json.dumps({"Primary Language": "other"}))),
                            farmer(2, language="Amharic", additional_g2p_info=json.dumps({"Primary Language": "other"})),
                            farmer(3, additional_g2p_info=json.dumps({"Primary Language": "Typed L"}))]))
    got = {f["legacy_id"]: (f["mother_tongue"], f["language_spoken"], f.get("other_language")) for f in out.farmers}
    assert got == {"1": ("Other", "Other", None), "2": ("Amharic", "Amharic", "other"), "3": (None, None, "Typed L")}
    assert [(i.severity, i.odoo_id, i.value) for i in out.issues if i.field == "primary_Language"] == [("check", 1, "other")]


def test_free_text_answers_that_are_not_an_object(transformer):
    for text, reported in (("not json", True), ('["a list"]', True), ("", False), (None, False), ("{}", False)):
        out = transformer(data([farmer(1, additional_g2p_info=text)]))
        got = [(i.severity, i.field, i.value, i.reason) for i in out.issues if i.field == "additional_g2p_info"]
        assert got == ([("dropped", "additional_g2p_info", None, "not a JSON object: left out")] if reported else []), text


def test_only_farmers_get_a_farmer_record(transformer):
    from farmer_profile.transform import NOT_A_FARMER
    head = farmer(1, is_farmer="yes", kebele_code="140101101001", martial_status="Married")
    wife = farmer(2, is_farmer="no", farmer_id="FR-0000000002", martial_status="Married", education="primary",
                  kebele_code="140101101001")
    child = farmer(3, is_farmer=None)                       # not answered: a member only too (only a yes is a farmer)
    alone = farmer(4, is_farmer="No")                       # in no household
    out = transformer(data(
        [head, wife, child, alone], households=[{"id": 900}],
        memberships=[{"id": 11, "household_id": 900, "farmer_id": 1, "kinds": "Head"},
                     {"id": 12, "household_id": 900, "farmer_id": 2, "kinds": "Wife - Head"},
                     {"id": 13, "household_id": 900, "farmer_id": 3, "kinds": "Son"}],
        ids=[{"partner_id": 2, "id_type": "FAN", "value": "1111 2222 3333 4444"}],
        phones=[phone(21, 2, "0911000002", "primary"), phone(22, 2, "bad")],
        lands=[land(31, 2)], crops=[crop(41, 2, "Teff")]))
    from farmer_profile.transform import record_id
    assert {f["internal_record_id"] for f in out.farmers} == {record_id("farmer", 1)}
    # everyone in household 900 is a member; the one alone, not a farmer, has nothing to be a member of (9 Dec 2026)
    assert len(out.households) == 1 and len(out.members) == 3
    wife_row = next(m for m in out.members if m["internal_record_id"] == record_id("member", 12))
    assert wife_row["foundational_id"] == "1111222233334444" and wife_row["marital_status"] == "married"
    assert wife_row["education_level"] == "PRIMARY" and wife_row["geo_lowest_level_value_id"] == \
        transformer.geo.pcode("kebele", "140101101001") and wife_row["geo_code_hierarchy_json"]
    assert [n["number"][-4:] for n in wife_row["phone_numbers"]] == ["0002"] and wife_row["phone_numbers"][0]["is_primary"]
    # a non-farmer's phone is on the member record only; the land and crop have nowhere to go
    assert not out.phones and not out.lands and not out.crops
    got = {(i.severity, i.entity, i.odoo_id, i.field, i.reason) for i in out.issues}
    assert ("skipped", "land", 31, "partner_id", NOT_A_FARMER) in got and ("skipped", "crop", 41, "partner_id", NOT_A_FARMER) in got
    assert {(i.entity, i.odoo_id) for i in out.issues if i.field == "is_farmer"} == \
        {("household_member", 2), ("household_member", 3)}
    from farmer_profile.transform import ALONE_NOT_A_FARMER
    assert ("skipped", "household_member", 4, "household", ALONE_NOT_A_FARMER) in got
    assert [(i.entity, i.odoo_id, i.value) for i in out.issues if i.field == "farmer_id"] == [("household_member", 2, None)]
    # the unreadable number is reported once, as a phone
    assert [i.odoo_id for i in out.issues if i.field == "phone_no"] == [22]


def test_a_farmers_details_are_reported_once(transformer):
    out = transformer(data([farmer(1, martial_status="Unknown status", kebele_code="999999999999")],
                           ids=[{"partner_id": 1, "id_type": "FAN", "value": "12"}]))
    member = out.members[0]
    f = out.farmers[0]
    for column in ("foundational_id", "marital_status", "geo_lowest_level_value_id", "phone_numbers"):
        assert member[column] == f[column], column
    # the household's own location is reported for the household
    person = sorted((i.entity, i.field) for i in out.issues if i.entity != "household"
                    and i.field in ("martial_status", "foundational_id", "location"))
    assert person == [("farmer", "foundational_id"), ("farmer", "location"), ("farmer", "martial_status")]


def test_disabled_farmer_is_inactive(transformer):
    f = transformer(data([farmer(1, disabled=datetime(2025, 3, 1), disabled_reason="dead")])).farmers[0]
    assert f["record_status"] == "INACTIVE" and f["record_status_reason"] == "dead"


def test_phones_one_primary_no_duplicates_no_disabled(transformer):
    out = transformer(data([farmer(1)], phones=[
        phone(1, 1, "0911000001", "secondary"), phone(2, 1, "+251911000002", "primary"),
        phone(3, 1, "911000001", "other"), phone(4, 1, "0911000003", disabled=datetime(2025, 1, 1))]))
    assert [(p["phone_number"][-4:], p["phone_type"], p["is_primary"]) for p in out.phones] == \
        [("0002", "primary", True), ("0001", "secondary", False)]
    # a second row for a number the farmer has loses no value: it is skipped, not "dropped"
    assert [(i.severity, i.odoo_id) for i in out.issues if i.reason.startswith("the farmer has this number")] == \
        [("skipped", 3)]


def land(id_, partner, **kw):
    row = dict(id=id_, partner_id=partner, land_id=f"L{id_}", ownership_type="owner", total_land_area=1.5,
               certficate_provided=None, has_certificate=False, year_of_acquisition=None, polygon_data=None, current_land_use=None,
               soil_fertility=None, means_of_acquisition=None, remark=None, kebele_code=None, creator=None,
               integration_status=None, api_response_status=None, api_last_attempted_at=None,
               create_date=datetime(2025, 1, 1), write_date=datetime(2025, 1, 1))
    row.update(kw)
    return row


def test_year_of_acquisition_is_the_date_where_the_registry_keeps_a_date(transformer):
    """Gen1 keeps a date. A registry with a date column (1.0.7-develop.144 on) gets it as it is; one before, its year."""
    from datetime import date as d
    out = transformer(data([farmer(1)], lands=[land(1, 1, year_of_acquisition=d(2016, 3, 9)), land(2, 1)]))
    got = [l["year_of_acquisition"] for l in out.lands]
    if transformer.is_date_column("Land", "year_of_acquisition"):
        assert got == [d(2016, 3, 9), None]
    else:
        assert got == [2016, None]


def test_certificate_provided_is_whether_the_land_has_a_file(transformer):
    """As Gen2 sets it on every save, not Gen1's tick box: a land ticked without a file is reported."""
    out = transformer(data([farmer(1)], lands=[
        land(1, 1, certficate_provided=False, has_certificate=True),
        land(2, 1, certficate_provided=True, has_certificate=False),
        land(3, 1, certficate_provided=True, has_certificate=True),
        land(4, 1, certficate_provided=None, has_certificate=False)]))
    assert [l["certificate_provided"] for l in out.lands] == [True, False, True, False]
    assert [(i.severity, i.entity, i.odoo_id) for i in out.issues if i.field == "certficate_provided"] == \
        [("check", "land", 2)]


def test_land_location_is_its_own_kebele_else_its_farmers(transformer):
    home, other = "140101101001", "140102101002"
    pcode = lambda code: transformer.geo.pcode("kebele", code)  # noqa: E731
    assert pcode(home) and pcode(other) and pcode(home) != pcode(other)
    out = transformer(data([farmer(1, kebele_code=home)], lands=[
        land(1, 1, kebele_code=home), land(2, 1, kebele_code=other), land(3, 1), land(4, 1, kebele_code="999999999999")]))
    f = out.farmers[0]
    assert [l["geo_lowest_level_value_id"] for l in out.lands] == [pcode(home), pcode(other), pcode(home), pcode(home)]
    # the kebele's name, as the registry keeps it (its P-code is the land's location above)
    name = lambda code: transformer.geo.nodes[pcode(code)]["level_value_mnemonic"]  # noqa: E731
    assert [l["land_kebele"] for l in out.lands] == [name(home), name(other), None, None]
    assert name(home) and name(home) != pcode(home)  # the name, not the P-code (a kebele's name may be a number)
    assert out.lands[1]["geo_code_hierarchy_json"] == transformer.geo.hierarchy(pcode(other))
    assert out.lands[2]["geo_code_hierarchy_json"] == out.lands[3]["geo_code_hierarchy_json"] == f["geo_code_hierarchy_json"]
    assert [(i.odoo_id, i.field) for i in out.issues if i.entity == "land"] == [(4, "land_kebele")]


def test_land_codes_and_shape(transformer):
    out = transformer(data([farmer(1)], lands=[land(1, 1, means_of_acquisition="Rent", soil_fertility="High",
                                                    polygon_data="[[9.0, 38.0], [9.1, 38.0], [9.1, 38.1]]")]))
    l = out.lands[0]
    assert l["means_of_acquisition"] == "Rent" and l["soil_fertility"] == "High"
    assert l["shape_coordinates_json"]["coordinates"][0][0] == [38.0, 9.0]
    assert l["shape_coordinates_json"]["coordinates"][0][-1] == [38.0, 9.0]
    assert out.farmers[0]["total_land_area"] == 1.5


def test_a_shape_in_lon_lat_text_is_read_too(transformer):
    """Decided 10 Dec 2026: some lands keep their shape as "lon,lat; lon,lat; ..." text: it is read, and reported."""
    text = "38.0,9.0; 38.0,9.1; 38.1,9.1; 38.0,9.0"
    out = transformer(data([farmer(1)], lands=[land(1, 1, polygon_data=text), land(2, 1, polygon_data="not a shape"),
                                               land(3, 1, polygon_data="200.0,9.0; 38.0,9.1; 38.1,9.1")]))
    assert out.lands[0]["shape_coordinates_json"]["coordinates"][0] == [[38.0, 9.0], [38.0, 9.1], [38.1, 9.1], [38.0, 9.0]]
    assert not out.lands[1].get("shape_coordinates_json") and not out.lands[2].get("shape_coordinates_json")
    got = {(i.odoo_id, i.severity) for i in out.issues if i.field == "polygon_data"}
    assert got == {(1, "check"), (2, "dropped"), (3, "dropped")}


def crop(id_, partner, name, illnesses=None):
    return {"id": id_, "partner_id": partner, "crop": name, "season": None, "collected_gc": None,
            "collected_ec": None, "is_diseased": "yes" if illnesses else None, "illnesses": illnesses,
            "creator": None, "create_date": datetime(2025, 1, 1), "write_date": datetime(2025, 1, 1)}


def test_crop_disease_codes(transformer):
    """Master Data has every Gen1 crop disease under Gen1's code (openg2p-data PR 94): each maps exactly.
    Every distinct disease code is retained."""
    out = transformer(data([farmer(1)], lands=[land(1, 1)], crops=[
        crop(1, 1, "Wheat", "Stem Rust"), crop(2, 1, "Maize", "Grey Leaf spot, MLND,Grey Leaf spot"), crop(3, 1, "Teff", "Smudge"),
        crop(4, 1, "Barley", "Leaf Rust"), crop(5, 1, "Teff", "Something new")]))
    assert [c["disease_type"] for c in out.crops] == \
        [["stem_rust"], ["grey_leaf_spot", "mlnd"], ["smudge"], ["leaf_rust"], ["AGENT_OTHER"]]
    assert [(i.severity, i.value, i.reason) for i in out.issues if i.field == "illness_type"] == [
        ("check", "Something new", "no Gen2 code for the value: added as Other (AGENT_OTHER)")]


def test_the_main_income_is_the_first_by_the_mapping_sheets_priority(transformer):
    """Issue #34: crop > livestock > government/NGO support > others; every income stays in income_sources."""
    def main(*names):
        incomes = [{"partner_id": 1, "name": n} for n in names]
        f = transformer(data([farmer(1)], incomes=incomes)).farmers[0]
        return f["source_of_income"], f["income_sources"]

    assert main() == (None, None)
    assert main("Others") == ("other", ["other"])
    assert main("Government/ NGO Support", "Livestock Production")[0] == "livestock"
    assert main("Others", "Government/NGO Support")[0] == "gov_ngo"
    assert main("Livestock Production", "Crop Production", "Others") == \
        ("crop", ["livestock", "crop", "other"])
    # a name with no code is an "Others" income; shop, which the sheet does not rank, comes after the four
    assert main("Bee keeping", "Livestock Production")[0] == "livestock"
    assert main("Bee keeping")[0] == "other"
    assert main("Shop", "Others")[0] == "other"
    assert main("Shop")[0] == "shop"


def test_open_text_of_a_land_is_kept_as_gen1_has_it(transformer):
    """Decided 11 Dec 2026: land use, means of acquisition and soil fertility are open text. Whatever farmer profile has
    is kept, with nothing reported; empty stays empty."""
    lands = [land(1, 1, current_land_use="Rain fed annual crops", means_of_acquisition="Land redistribution", soil_fertility="80"),
             land(2, 1, current_land_use="Agricultural", means_of_acquisition="Gift", soil_fertility=" Average "),
             land(3, 1, current_land_use="", means_of_acquisition=None, soil_fertility="")]
    out = transformer(data([farmer(1)], lands=lands))
    assert [(l["current_land_use"], l["means_of_acquisition"], l["soil_fertility"]) for l in out.lands] == [
        ("Rain fed annual crops", "Land redistribution", "80"), ("Agricultural", "Gift", " Average "), (None, None, None)]
    assert [i for i in out.issues if i.entity == "land"] == []


def test_values_added_as_other_are_reported(transformer):
    from farmer_profile.transform import ADDED_AS_OTHER
    out = transformer(data([farmer(1)], lands=[land(1, 1)], crops=[crop(1, 1, "Teff", "Something new"),
                                                                   crop(2, 1, "Maize", "Smudge")],
                           incomes=[{"partner_id": 1, "name": "Crop Production"}, {"partner_id": 1, "name": "Shop"},
                                    {"partner_id": 1, "name": "Bee keeping"}, {"partner_id": 1, "name": "Others"}]))
    f = out.farmers[0]
    # Shop is in Master Data since openg2p-data PR 94; Bee keeping is not
    assert f["income_sources"] == ["crop", "shop", "other"] and f["source_of_income_other"] == "Bee keeping"
    assert f["source_of_income"] == "crop"
    other = [(i.severity, i.entity, i.field, i.value) for i in out.issues if i.reason.startswith(ADDED_AS_OTHER)]
    # Others is a Gen1 answer of its own, and Smudge has a code of its own: not counted
    assert other == [("check", "farmer", "hh_income", "Bee keeping"), ("check", "crop", "illness_type", "Something new")]
    assert not [i for i in out.issues if i.reason == "no registry code for this value"]


def test_crops_belong_to_the_farmer_with_or_without_land(transformer):
    """Issue #35: a crop links to its farmer, as in farmer profile, so a farmer with no land keeps their crops."""
    out = transformer(data([farmer(1)], crops=[crop(1, 1, "Teff")]))
    assert [c["link_internal_record_id"] for c in out.crops] == [out.farmers[0]["internal_record_id"]]
    out = transformer(data([farmer(1)], lands=[land(1, 1), land(2, 1)], crops=[crop(1, 1, "Teff")]))
    assert out.crops[0]["link_internal_record_id"] == out.farmers[0]["internal_record_id"]
    assert not [i for i in out.issues if i.entity == "crop"]


def livestock(id_, partner, kind, heads, illnesses=None):
    return {"id": id_, "partner_id": partner, "livestock_type": kind, "number_of_livestock": heads, "season": None,
            "collected_gc": None, "collected_ec": None, "is_diseased": "yes" if illnesses else None,
            "illnesses": illnesses, "creator": None, "create_date": datetime(2025, 1, 1),
            "write_date": datetime(2025, 1, 1)}


def test_livestock_belongs_to_the_farmer(transformer):
    """Issue #11: one row per record, linked to the farmer; the head count as it is, 0 included."""
    out = transformer(data([farmer(1, disabled=datetime(2025, 3, 1), disabled_reason="moved")], livestock=[livestock(1, 1, "Cattle", 4), livestock(2, 1, "Chicken", 0)]))
    f = out.farmers[0]
    assert [(r["livestock_type"], r["head_count"], r["link_internal_record_id"], r["record_status"]) for r in out.livestock] == \
        [("cattle", 4, f["internal_record_id"], "INACTIVE"), ("chicken", 0, f["internal_record_id"], "INACTIVE")]


def test_livestock_keeps_multiple_diseases_and_reports_unknown_values(transformer):
    out = transformer(data([farmer(1)], livestock=[livestock(1, 1, "Cattle", 2, "Anthrax,Blackleg,Unknown Code"),
                                                  livestock(2, 1, "Goat", 1, "Something new")]))
    assert [r["disease_type"] for r in out.livestock] == [["anthrax", "blackleg", "LIVESTOCK_DISEASE_OTHER_DISEASE"], ["LIVESTOCK_DISEASE_OTHER_DISEASE"]]
    assert [(i.severity, i.value) for i in out.issues if i.entity == "livestock"] == \
        [("check", "Unknown Code"), ("check", "Something new")]


def test_farm_inputs_one_row_per_farmer_who_answered(transformer):
    """Issue #12: the farmer's answers, linked to the farmer; nothing for a farmer who answered nothing."""
    inputs = [{"partner_id": 1, "kind": k, "name": n} for k, n in (
        ("crop_water", "Rainfed"), ("crop_water", "Irrigation - Ground Water"), ("livestock_water", "Well Water(GroundWater)"),
        ("machinery", "Tractor"), ("finance", "Insurance"))]
    out = transformer(data([farmer(1, do_you_use_fertilizer="yes", amount_fertilizer_utilized=2.5, access_to_machinery="yes",
                                   has_finance_access="no"), farmer(2)], inputs=inputs))
    assert len(out.farm_inputs) == 1
    r = out.farm_inputs[0]
    assert r["link_internal_record_id"] == out.farmers[0]["internal_record_id"]
    assert (r["fertilizer_use"], r["amount_fertilizer_utilized"], r["access_to_machinery"], r["access_to_finance"]) == \
        (True, 2.5, True, False)
    assert (r["water_sources"], r["water_source"]) == (["rainfall", "irrigation_ground"], "rainfall")
    assert r["livestock_water_sources"] == ["well_water"] and r["machinery_types"] == ["tractor"]
    assert r["finance_access_types"] == ["insurance"]
    assert not [i for i in out.issues if i.entity == "farm_inputs"]


def test_memberships_one_row_per_farmer_who_answered(transformer):
    """Issue #13: the cooperative, union and cluster answers, linked to the farmer; nothing for one who answered none."""
    from farmer_profile.transform import record_id
    out = transformer(data([
        farmer(1, is_member_of_primary_cooperative="yes", primary_cooperative="Hiwet", is_member_of_cooperative_union="no",
               is_member_in_farmer_cluster="yes", role_in_farmer_cluster="lead", primary_commodity="malt"),
        farmer(2, is_member_of_primary_cooperative="no"),
        farmer(3)]))
    assert [r["internal_record_id"] for r in out.memberships] == \
        [record_id("membership", 1), record_id("membership", 2)]
    r = out.memberships[0]
    assert r["link_internal_record_id"] == out.farmers[0]["internal_record_id"]
    assert (r["is_primary_cooperative_member"], r["primary_cooperative_name"], r["is_cooperative_union_member"],
            r["cooperative_union_name"], r["is_farmer_cluster_member"], r["farmer_cluster_role"],
            r["primary_commodity"]) == (True, "Hiwet", False, None, True, "lead", "malt_barley")
    # "no" is an answer: the row is made, and holds it
    assert out.memberships[1]["is_primary_cooperative_member"] is False
    assert not [i for i in out.issues if i.entity == "membership"]


def typed(**answers):
    import json
    return json.dumps(answers)


def other_columns(transformer, monkeypatch, have):
    """The registry with (farmer-registry #543) or without the columns for what is typed beside 'Other'."""
    real = type(transformer).has_column
    new = {("Land", "other_land_kebele"), ("MembershipDetails", "other_primary_cooperative"),
           ("MembershipDetails", "other_coop_union")}
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(
        lambda register, column: have if (register, column) in new else real(register, column)))


@pytest.mark.parametrize("have", [False, True])
def test_a_cooperative_typed_beside_other(transformer, monkeypatch, have):
    """Gen1's lists have 'Other PC' and 'Other CU': the farmer types the name. A registry with the other_* columns
    keeps the pick and the typed name beside it, as its form does; one without them takes the typed name as the name."""
    other_columns(transformer, monkeypatch, have)
    out = transformer(data([farmer(1, is_member_of_primary_cooperative="yes", primary_cooperative="Other PC",
                                   is_member_of_cooperative_union="yes", cooperative_union="Other CU",
                                   additional_g2p_info=typed(**{"Primary Cooperative": " Typed Coop ",
                                                                "Cooperative Union": "Typed Union"}))]))
    r = out.memberships[0]
    if have:
        assert (r["primary_cooperative_name"], r["other_primary_cooperative"], r["cooperative_union_name"],
                r["other_coop_union"]) == ("Other PC", "Typed Coop", "Other CU", "Typed Union")
    else:
        assert (r["primary_cooperative_name"], r["cooperative_union_name"]) == ("Typed Coop", "Typed Union")
        assert "other_primary_cooperative" not in r and "other_coop_union" not in r
    assert not [i for i in out.issues if i.entity in ("membership", "farmer") and i.severity == "dropped"]


@pytest.mark.parametrize("have", [False, True])
def test_other_without_a_typed_name_says_so(transformer, monkeypatch, have):
    other_columns(transformer, monkeypatch, have)
    out = transformer(data([farmer(1, is_member_of_primary_cooperative="yes", primary_cooperative="Other PC")]))
    r = out.memberships[0]
    issues = [(i.severity, i.field, i.value) for i in out.issues if i.entity == "membership"]
    if have:  # the pick is kept, nothing typed beside it
        assert (r["primary_cooperative_name"], r["other_primary_cooperative"]) == ("Other PC", None)
        assert issues == [("check", "primary_cooperatives", "Other PC")]
    else:
        assert r["primary_cooperative_name"] is None
        assert issues == [("dropped", "primary_cooperatives", "Other PC")]


@pytest.mark.parametrize("have", [False, True])
def test_a_typed_name_beside_a_listed_cooperative_is_left_out_either_way(transformer, monkeypatch, have):
    other_columns(transformer, monkeypatch, have)
    out = transformer(data([farmer(1, primary_cooperative="Hiwet", additional_g2p_info=typed(**{"Primary Cooperative": "X"}))]))
    r = out.memberships[0]
    assert r["primary_cooperative_name"] == "Hiwet" and r.get("other_primary_cooperative") is None
    assert [(i.severity, i.field) for i in out.issues if i.entity == "membership"] == \
        [("dropped", "additional_g2p_info.primarycooperative")]


def test_a_typed_name_and_no_pick_is_other_on_a_registry_with_the_columns(transformer, monkeypatch):
    """Gen1's ODK import leaves the pick empty when the farmer chose 'other', and keeps the typed name."""
    other_columns(transformer, monkeypatch, True)
    out = transformer(data([farmer(1, is_member_of_primary_cooperative="yes", is_member_of_cooperative_union="yes",
                                   additional_g2p_info=typed(**{"Primary Cooperative": "Typed Coop",
                                                                "Cooperative Union": "Typed Union"}))]))
    r = out.memberships[0]
    assert (r["primary_cooperative_name"], r["other_primary_cooperative"], r["cooperative_union_name"],
            r["other_coop_union"]) == ("Other PC", "Typed Coop", "Other CU", "Typed Union")
    assert not [i for i in out.issues if i.entity == "membership"]


@pytest.mark.parametrize("have", [False, True])
def test_a_land_kebele_typed_beside_other(transformer, monkeypatch, have):
    """Gen1 keeps one typed land kebele per farmer; its lands without a kebele are the ones that chose 'Other'."""
    other_columns(transformer, monkeypatch, have)
    home = "140101101001"
    out = transformer(data([farmer(1, kebele_code=home, additional_g2p_info=typed(**{"Land Kebele": " Typed LK "}))],
                           lands=[land(1, 1, kebele_code=home), land(2, 1), land(3, 1)]))
    issues = [(i.severity, i.entity, i.field, i.reason) for i in out.issues if "landkebele" in i.field.lower().replace(" ", "")]
    if have:
        assert [l.get("other_land_kebele") for l in out.lands] == [None, "Typed LK", "Typed LK"]
        assert issues == []
    else:
        assert all("other_land_kebele" not in l for l in out.lands)
        assert issues == [("dropped", "farmer", "additional_g2p_info.Land Kebele", "free-text answer: no Gen2 column")]


def test_a_typed_land_kebele_with_no_land_to_put_it_on_is_reported(transformer, monkeypatch):
    other_columns(transformer, monkeypatch, True)
    home = "140101101001"
    out = transformer(data([farmer(1, kebele_code=home, additional_g2p_info=typed(**{"Land Kebele": "Typed LK"})),
                            farmer(2, additional_g2p_info=typed(**{"Land Kebele": "Typed LK"}))],
                           lands=[land(1, 1, kebele_code=home)]))
    assert [l.get("other_land_kebele") for l in out.lands] == [None]
    assert [(i.odoo_id, i.field, i.value) for i in out.issues if "landkebele" in i.field.lower().replace(" ", "")] == \
        [(1, "additional_g2p_info.Land Kebele", None), (2, "additional_g2p_info.Land Kebele", None)]


def test_a_typed_name_beside_a_listed_cooperative_is_left_out_and_the_listed_one_kept(transformer, monkeypatch):
    other_columns(transformer, monkeypatch, False)
    out = transformer(data([farmer(1, primary_cooperative="Hiwet", cooperative_union="Hadnet raya",
                                   additional_g2p_info=typed(**{"Primary Cooperative": "Typed Coop"})),
                            farmer(2, is_member_of_primary_cooperative="yes",
                                   additional_g2p_info=typed(**{"Primary Cooperative": "Typed Coop"}))]))
    assert [r["primary_cooperative_name"] for r in out.memberships] == ["Hiwet", None]
    assert [(i.severity, i.odoo_id, i.field) for i in out.issues if i.entity == "membership"] == \
        [("dropped", 1, "additional_g2p_info.primarycooperative"), ("dropped", 2, "additional_g2p_info.primarycooperative")]
    assert all(i.value is None for i in out.issues if i.entity == "membership")


def test_a_commodity_gen1_has_under_one_code_keeps_it(transformer):
    out = transformer(data([farmer(1, primary_commodity="teff")]))
    assert out.memberships[0]["primary_commodity"] == "teff"


def test_a_person_who_is_not_a_farmer_has_no_membership_record(transformer):
    out = transformer(data([farmer(1, is_farmer="no", is_member_of_primary_cooperative="yes")]))
    assert out.memberships == []
    assert [(i.severity, i.entity, i.odoo_id) for i in out.issues if i.entity == "membership"] == \
        [("skipped", "membership", 1)]


def test_a_cooperative_master_data_does_not_list_is_kept_and_reported(models, pack_root):
    from farmer_profile.codes import PackCodes
    from farmer_profile.geo import Geo
    from farmer_profile.masterdata import MasterData
    from farmer_profile.transform import Transformer
    master = MasterData.from_pack(pack_root)
    master.codes["PRIMARY_COOPERATIVE"] = {"Hiwet"}
    t = Transformer(PackCodes(pack_root), Geo(pack_root, master.nodes), master)
    out = t(data([farmer(1, primary_cooperative="Hiwet"), farmer(2, primary_cooperative="Unknown coop")]))
    assert [r["primary_cooperative_name"] for r in out.memberships] == ["Hiwet", "Unknown coop"]
    assert [(i.severity, i.odoo_id, i.value) for i in out.issues if i.entity == "membership"] == \
        [("check", 2, "Unknown coop")]


def reg_ids(partner, **values):
    return [{"partner_id": partner, "id_type": kind, "value": value, "status": None} for kind, value in values.items()]


def test_fayda_id_loses_its_spaces_and_is_masked(transformer):
    """Issues #4 and #5: the Fayda ID is the FAN, 16 digits without spaces."""
    f = transformer(data([farmer(1)], ids=reg_ids(1, FAN="1111 2222 3333 4444"))).farmers[0]
    assert (f["foundational_id"], f["national_id_masked"]) == ("1111222233334444", "************4444")


def test_dashes_in_a_fan_or_fin_are_left_out_as_spaces_are(transformer, monkeypatch):
    """Decided 23 Dec 2026: Gen1 has FANs and FINs written 0000-0000-0000-0000; the number is migrated."""
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: True))
    ids = reg_ids(1, FAN="1111-2222-3333-4444", UID="1234-5678-9012") + reg_ids(2, FAN="1111-2222-3333-444")
    out = transformer(data([farmer(1), farmer(2)], ids=ids))
    assert [(f["foundational_id"], f["fin"]) for f in out.farmers] == [("1111222233334444", "123456789012"), (None, None)]
    assert [(i.odoo_id, i.field, i.value) for i in out.issues if i.field in ("fin", "foundational_id")] == \
        [(2, "foundational_id", "15 digits")]
    # the same number written with spaces and with dashes is one FAN, not two
    out = transformer(data([farmer(1)], ids=reg_ids(1, FAN="1111 2222 3333 4444") + reg_ids(1, FAN="1111-2222-3333-4444")))
    assert not [i for i in out.issues if i.field == "reg_ids"]


def test_the_fin_is_never_the_fayda_id(transformer, monkeypatch):
    """Decided 11 Dec 2026 (farmer-registry PR 408): the FIN goes to fin only, a farmer's and a household member's."""
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: True))
    people = [farmer(1, has_national_id=None), farmer(2, is_farmer="no")]
    ids = reg_ids(1, UID="1234 5678 9012") + reg_ids(2, UID="2222 2222 2222")
    out = transformer(data(people, ids=ids, **household_of(1, 2)))
    f = out.farmers[0]
    assert (f["foundational_id"], f["fin"], f["national_id_masked"]) == (None, "123456789012", None)
    assert f["has_national_id"] is True  # a FIN is a Fayda ID to have
    assert [(m["foundational_id"], m["fin"]) for m in out.members] == [(None, "123456789012"), (None, "222222222222")]
    assert not [i for i in out.issues if i.field in ("fin", "foundational_id")]
    # a registry with no field for it: left out and reported, once for each person
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: False))
    out = transformer(data(people, ids=ids, **household_of(1, 2)))
    assert out.farmers[0]["foundational_id"] is None and "fin" not in out.farmers[0] and "fin" not in out.members[0]
    assert sorted((i.severity, i.entity, i.odoo_id, i.value, i.reason) for i in out.issues if i.field == "fin") == [
        ("dropped", "farmer", 1, None, "FIN (UID): this registry has no field for it yet"),
        ("dropped", "household_member", 2, None, "FIN (UID): this registry has no field for it yet")]


def test_fayda_shape_tells_what_an_id_is_made_of_without_it():
    from farmer_profile.transform import fayda_shape
    assert fayda_shape("1234 5678") == "8 digits"
    assert fayda_shape("1234-5678-9012") == "12 digits"  # dashes do not count either (23 Dec 2026)
    assert fayda_shape("1234/5678/9012") == "12 digits, 2 other characters"
    assert fayda_shape("12345678901O") == "11 digits, 1 other character"
    assert fayda_shape("7") == "1 digit"
    assert fayda_shape("ABC") == "0 digits, 3 other characters"


def test_an_id_of_another_length_is_left_out(transformer):
    """A FAN has 16 digits and a FIN 12: a FIN of 16, or a FAN of 12, is corrected in farmer profile, not guessed."""
    def run(**ids):
        out = transformer(data([farmer(1)], ids=reg_ids(1, **ids)))
        f = out.farmers[0]
        # issue 66: the issue says what the ID is made of, not the ID
        return f["foundational_id"], f.get("fin"), [(i.severity, i.field, i.value, i.reason) for i in out.issues
                                                    if i.field in ("foundational_id", "fin")]
    fan, fin = "FAN is not 16 digits: left out", "FIN (UID) is not 12 digits: left out"
    assert run(UID="1234 5678") == (None, None, [("dropped", "fin", "8 digits", fin)])
    assert run(UID="1111222233334444") == (None, None, [("dropped", "fin", "16 digits", fin)])
    assert run(FAN="123456789012") == (None, None, [("dropped", "foundational_id", "12 digits", fan)])
    # dashes are left out as spaces are (23 Dec 2026): this FIN is 12 digits
    has_fin = transformer.has_column("Farmer", "fin")
    assert run(UID="1234-5678-9012", FAN="1111 2222 3333 4444") == \
        ("1111222233334444", "123456789012" if has_fin else None,
         [] if has_fin else [("dropped", "fin", None, "FIN (UID): this registry has no field for it yet")])
    assert run(UID="1234/5678/9012") == (None, None, [("dropped", "fin", "12 digits, 2 other characters", fin)])
    f = transformer(data([farmer(1)], ids=reg_ids(1, FAN="1234"))).farmers[0]
    assert f["national_id_masked"] is None and f["has_national_id"] is False


def with_the_id(kind, value, **kw):
    return {"partner_id": 1, "id_type": kind, "value": value, "status": None, **kw}


ID_FIELDS = tuple(f"{name}_{what}" for name in ("foundational_id", "fin", "rid") for what in ("status", "description", "expiry_date"))
MIGRATION_FIELDS = ("fin", "fayda_validated", "fayda_response", "is_orphan", "import_sources", "legacy_farmer_id")


def test_the_registrys_data_migration_fields(transformer, monkeypatch):
    """farmer-registry PR 402 and the fields added after it: the FIN, what Gen1 has with each ID as it is, the Gen1
    Farmer ID, the source databases, the orphan flag, and when a phone number was collected."""
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: True))
    ids = [with_the_id("UID", "1234 5678 9012", status="invalid", description="Registration ID format is invalid.",
                       expiry_date=date(2031, 5, 6), fayda_processed="false"),
           with_the_id("FAN", "1111222233334444", status="valid", description="Processed", expiry_date=date(2030, 1, 2),
                       fayda_processed="true", fayda_response_status="PROCESSED"),
           with_the_id("RID", "R-1", status="In review", expiry_date=None),
           with_the_id("UID", "9999 9999 9999", status="valid")]
    out = transformer(data([farmer(1, is_orphan="yes", source_dbs=["8028", "NMIS"], farmer_id=" FR-1234567890 ")], ids=ids,
                           phones=[{**phone(1, 1, "0911000001", "primary"), "date_collected": date(2025, 3, 4)}]))
    f = out.farmers[0]
    assert f["foundational_id"] == "1111222233334444"
    assert [f[c] for c in ID_FIELDS] == ["valid", "Processed", date(2030, 1, 2),
                                         "invalid", "Registration ID format is invalid.", date(2031, 5, 6),
                                         "In review", None, None]
    assert [f[c] for c in MIGRATION_FIELDS] == ["123456789012", True, "PROCESSED", True, ["8028", "NMIS"], "FR-1234567890"]
    assert out.phones[0]["date_collected"] == date(2025, 3, 4)
    assert not [i for i in out.issues if i.field in ("foundational_id", "fin")]
    # only a FIN: nothing of it is put with the Fayda ID, and Fayda's answer is the FIN's
    f = transformer(data([farmer(1, is_orphan="no")], ids=ids[:1])).farmers[0]
    assert f["foundational_id"] is None and [f[c] for c in ID_FIELDS[:3]] == [None] * 3
    assert [f[c] for c in MIGRATION_FIELDS[:4]] == ["123456789012", False, None, False] and f["fin_status"] == "invalid"
    # a draft loses the Farmer ID, and keeps it here
    out = transformer(data([farmer(1, state="draft", farmer_id="FR-1234567890")]))
    f = out.intake["Farmer"][0]
    assert (f["functional_record_id"], f["legacy_farmer_id"]) == (None, "FR-1234567890")
    # nothing in Gen1, nothing in Gen2; an ID left out takes nothing with it
    for rows in ([], [with_the_id("UID", "12 34", status="valid", description="x", fayda_processed="true")]):
        f = transformer(data([farmer(1, farmer_id=None)], ids=rows)).farmers[0]
        assert [f[c] for c in (*ID_FIELDS, *MIGRATION_FIELDS)] == [None] * 15


def test_the_rids_fayda_answer_is_in_its_own_columns_where_the_registry_has_them(transformer, monkeypatch):
    """farmer-registry #516 (1.0.8): rid_validated and rid_response hold Fayda's answer for the RID, as Gen1 has it;
    the FAN's stays in fayda_validated and fayda_response."""
    rid = with_the_id("RID", "R-1", status="invalid", fayda_processed="false", fayda_response_status="REJECTED")
    fan = with_the_id("FAN", "1111222233334444", fayda_processed="true", fayda_response_status="PROCESSED")
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: True))
    f = transformer(data([farmer(1)], ids=[rid, fan])).farmers[0]
    assert [f[c] for c in ("fayda_validated", "fayda_response", "rid_validated", "rid_response")] == \
        [True, "PROCESSED", False, "REJECTED"]
    f = transformer(data([farmer(1)], ids=[with_the_id("RID", "R-1")])).farmers[0]
    assert [f[c] for c in ("fayda_validated", "fayda_response", "rid_validated", "rid_response")] == [None] * 4
    # a registry without the columns (before 1.0.8) gets none of them
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: column not in
                                                                       ("rid_validated", "rid_response")))
    f = transformer(data([farmer(1)], ids=[rid])).farmers[0]
    assert "rid_validated" not in f and "rid_response" not in f and f["rid_status"] == "invalid"


def test_the_fins_fayda_answer_is_in_its_own_columns_where_the_registry_has_them(transformer, monkeypatch):
    """farmer-registry #525 (1.0.10): fin_validated and fin_response hold Fayda's answer for the FIN. With no FAN it is
    in fayda_validated and fayda_response too, as the registry's own check of a FIN writes it."""
    columns = ("fayda_validated", "fayda_response", "fin_validated", "fin_response")
    fin = with_the_id("UID", "123456789012", fayda_processed="false", fayda_response_status="REJECTED")
    fan = with_the_id("FAN", "1111222233334444", fayda_processed="true", fayda_response_status="PROCESSED")
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: True))
    f = transformer(data([farmer(1)], ids=[fin, fan])).farmers[0]
    assert [f[c] for c in columns] == [True, "PROCESSED", False, "REJECTED"]
    f = transformer(data([farmer(1)], ids=[fin])).farmers[0]
    assert [f[c] for c in columns] == [False, "REJECTED", False, "REJECTED"]
    # a FIN that is left out (not 12 digits) takes its answer with it
    f = transformer(data([farmer(1)], ids=[{**fin, "value": "12 34"}])).farmers[0]
    assert [f[c] for c in columns] == [None] * 4
    # a registry without the columns (before 1.0.10) gets none of them
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: not column.startswith("fin_")))
    f = transformer(data([farmer(1)], ids=[fin])).farmers[0]
    assert not {"fin_validated", "fin_response"} & set(f) and f["fayda_response"] == "REJECTED"


def test_a_farmer_with_a_fan_or_fin_has_a_national_id_whatever_gen1_answered(transformer):
    """20 Dec 2026: most Gen1 farmers with a Fayda ID have the answer no, and Gen2 hides the Fayda ID on a no."""
    def answer(gen1, *ids):
        return transformer(data([farmer(1, has_national_id=gen1)], ids=list(ids))).farmers[0]["has_national_id"]
    fan, fin = with_the_id("FAN", "1111222233334444"), with_the_id("UID", "123456789012")
    assert [answer(gen1, i) for i in (fan, fin) for gen1 in ("no", "yes", None)] == [True] * 6
    # neither: the answer as it is, no when there is none; a RID is for who has no Fayda ID, and one left out is none
    rid, bad = with_the_id("RID", "R-1"), with_the_id("FAN", "1234")
    assert [answer(gen1) for gen1 in ("no", "yes", None)] == [False, True, False]
    assert [answer("no", rid), answer(None, rid), answer("no", bad)] == [False, False, False]


def test_the_fin_is_kept_out_of_the_reports_like_every_id():
    from farmer_profile.delta import HIDDEN
    from farmer_profile.verification import shown
    assert "fin" in HIDDEN and shown("fin", "123456789012") == "[redacted]"


def test_a_registry_without_the_data_migration_fields_gets_none_of_them(transformer, monkeypatch):
    monkeypatch.setattr(type(transformer), "has_column", staticmethod(lambda register, column: False))
    out = transformer(data([farmer(1, is_orphan="yes", source_dbs=["8028"])], phones=[phone(1, 1, "0911000001")],
                           ids=[with_the_id("UID", "123456789012"), with_the_id("FAN", "1111222233334444")]))
    assert not {*ID_FIELDS, *MIGRATION_FIELDS} & set(out.farmers[0]) and "date_collected" not in out.phones[0]
    assert out.farmers[0]["foundational_id"] == "1111222233334444"
    assert [i.reason for i in out.issues if i.field in ("foundational_id", "fin")] == \
        ["FIN (UID): this registry has no field for it yet"]


def test_a_household_member_has_their_registration_date(transformer):
    out = transformer(data([farmer(1, registration_date=date(2024, 5, 1))]))
    assert [m["registration_date"] for m in out.members] == [date(2024, 5, 1)]


def test_only_an_approved_farmer_is_active(transformer):
    """Issue #10: Gen2's register has no draft or rejected status (a draft or rejected farmer goes to the intake form)."""
    def of(**kw):
        f = transformer(data([farmer(1, **kw)])).farmers[0]
        return f["record_status"], f["record_status_reason"], f["legacy_state"]
    assert of(state="approved") == ("ACTIVE", None, "approved")
    assert of(state="update_requested") == ("ACTIVE", None, "update_requested")
    # a state the migration does not know is not a draft: it stays in the register, INACTIVE
    assert of(state="in_review") == ("INACTIVE", "Not approved in farmer profile (in_review)", "in_review")
    # rejected is no inactive record (decided 10 Dec 2026): not in the register, a rejected submission instead
    assert transformer(data([farmer(1, state="rejected", rejection_reason="duplicate")])).farmers == []
    # disabled wins, whatever the state; an old rejection reason does not stay on an approved farmer
    assert of(disabled=datetime(2025, 3, 1), disabled_reason="dead")[:2] == ("INACTIVE", "dead")
    assert of(state="approved", rejection_reason="was rejected once")[:2] == ("ACTIVE", None)
    # archived (decided 8 Dec 2026): ARCHIVED, Gen2's own status for it, whatever the state or disabling
    assert of(active=False, disabled=datetime(2025, 3, 1), disabled_reason="dead") == \
        ("ARCHIVED", "Archived in farmer profile", "approved")


def test_an_archived_person_is_archived_with_their_records(transformer):
    """Decided 8 Dec 2026: an archived farmer is migrated ARCHIVED, and so are their records; in a household that is
    not, their member record is ARCHIVED, unless they are its head (the household keeps its head)."""
    memberships = [{"id": 11, "household_id": 9, "farmer_id": 1, "kinds": "Head"},
                   {"id": 12, "household_id": 9, "farmer_id": 2, "kinds": "Son"}]
    households = [{"id": 9, "name": "hh", "create_date": datetime(2025, 1, 1), "write_date": datetime(2025, 1, 1),
                   "creator": "clerk"}]
    out = transformer(data([farmer(1), farmer(2, active=False)], households=households, memberships=memberships,
                           phones=[phone(1, 2, "0911000002", "primary")], lands=[land(1, 2)], crops=[crop(1, 2, "Teff")]))
    status = lambda rows: [(r["internal_record_id"], r["record_status"]) for r in rows]  # noqa: E731
    from farmer_profile.transform import record_id
    assert status(out.farmers) == [(record_id("farmer", 1), "ACTIVE"), (record_id("farmer", 2), "ARCHIVED")]
    assert out.households[0]["record_status"] == "ACTIVE"
    assert [(m["is_head"], m["record_status"]) for m in out.members] == [(True, "ACTIVE"), (False, "ARCHIVED")]
    assert {r["record_status"] for r in out.phones + out.lands + out.crops} == {"ARCHIVED"}
    # everyone archived: the household too
    out = transformer(data([farmer(1, active=False), farmer(2, active=False)], households=households,
                           memberships=memberships))
    assert {(r["record_status"], r["record_status_reason"]) for r in out.households + out.members} == \
        {("ARCHIVED", "Everyone in it is archived in farmer profile"), ("ARCHIVED", "Archived in farmer profile")}
    assert out.households[0]["record_status_reason"] == "Everyone in it is archived in farmer profile"


def test_records_follow_their_farmer(transformer):
    out = transformer(data([farmer(1, disabled=datetime(2025, 3, 1), disabled_reason="moved")], phones=[phone(1, 1, "0911000001", "primary")],
                           lands=[land(1, 1)], crops=[crop(1, 1, "Teff")]))
    rows = [out.farmers[0], out.phones[0], out.lands[0], out.crops[0], out.households[0], out.members[0]]
    assert {(r["record_status"], r["record_status_reason"]) for r in rows} == {("INACTIVE", "moved")}


def test_household_is_active_when_one_of_its_farmers_is(transformer):
    memberships = [{"id": 11, "household_id": 9, "farmer_id": 1, "kinds": "Head"},
                   {"id": 12, "household_id": 9, "farmer_id": 2, "kinds": "Son"}]
    households = [{"id": 9, "name": "hh", "create_date": datetime(2025, 1, 1), "write_date": datetime(2025, 1, 1),
                   "creator": "clerk"}]
    out = transformer(data([farmer(1, disabled=datetime(2025, 3, 1), disabled_reason="moved"), farmer(2)], households=households, memberships=memberships))
    assert out.households[0]["record_status"] == "ACTIVE"
    # its members take its status: the disabled head stays the active household's head
    assert [(m["is_head"], m["record_status"]) for m in out.members] == [(True, "ACTIVE"), (False, "ACTIVE")]
    assert [f["record_status"] for f in out.farmers] == ["INACTIVE", "ACTIVE"]
    out = transformer(data([farmer(1, disabled=datetime(2025, 3, 1), disabled_reason="moved"), farmer(2, disabled=datetime(2025, 3, 1), disabled_reason="moved")], households=households,
                           memberships=memberships))
    assert {(r["record_status"], r["record_status_reason"]) for r in out.households + out.members} == \
        {("INACTIVE", "None of its farmers is approved in farmer profile")}


def test_the_household_record_is_read_its_address_disabled_archived_and_kind(transformer):
    """Issue #41: the household is built from the group too, not from its farmers only."""
    memberships = [{"id": 11, "household_id": 9, "farmer_id": 1, "kinds": "Head"},
                   {"id": 12, "household_id": 9, "farmer_id": 2, "kinds": "Son"}]

    def household(**kw):
        group = {"id": 9, "name": "hh", "create_date": datetime(2025, 1, 1), "write_date": datetime(2025, 1, 1),
                 "creator": "clerk", "address": None, "disabled": None, "disabled_reason": None, "active": True,
                 "kind": None}
        group.update(kw)
        out = transformer(data([farmer(1), farmer(2)], households=[group], memberships=memberships))
        statuses = {(r["record_status"], r["record_status_reason"]) for r in out.households + out.members}
        return out.households[0], statuses, [(i.severity, i.field) for i in out.issues if i.entity == "household"]

    # the group's address; no kind, or Household: its farmers decide, as before
    for kind in (None, "Household"):
        row, statuses, issues = household(address="  Kebele 03, house 12 ", kind=kind)
        assert row["address_line_1"] == "Kebele 03, house 12"
        assert statuses == {("ACTIVE", None)} and issues == []
    assert household(address="  ")[0]["address_line_1"] is None
    # disabled: INACTIVE with its reason, whatever its farmers' (the mapping sheet's Household tab, row 14)
    _, statuses, issues = household(disabled=datetime(2025, 3, 1), disabled_reason="moved away")
    assert statuses == {("INACTIVE", "moved away")} and issues == []
    assert household(disabled=datetime(2025, 3, 1))[1] == {("INACTIVE", "Disabled in farmer profile")}
    # archived, or not a household: loaded INACTIVE and reported
    _, statuses, issues = household(active=False)
    assert statuses == {("ARCHIVED", "Archived in farmer profile")} and issues == [("check", "active")]
    _, statuses, issues = household(kind="Family")
    assert statuses == {("INACTIVE", "Not a household in farmer profile (group kind Family)")}
    assert issues == [("check", "kind")]


def test_creator_and_approval_come_from_farmer_profile(transformer):
    """Issues #6, #7 and #8."""
    from farmer_profile.transform import MIGRATED_BY
    approved = datetime(2025, 1, 20, 10, 30)
    p = phone(1, 1, "0911000001", "primary")
    p["creator"] = "enumerator7"
    out = transformer(data([farmer(1, creator="clerk", approved_at=approved, approved_by="approver")],
                           phones=[p], lands=[land(1, 1)], crops=[crop(1, 1, "Teff")]))
    f = out.farmers[0]
    assert (f["created_by"], f["created_at"]) == ("clerk", datetime(2025, 1, 1))
    assert (f["last_approved_by"], f["last_approved_at"]) == ("approver", approved)
    assert out.phones[0]["created_by"] == "enumerator7"
    # no creator in farmer profile: the migration's name
    assert out.lands[0]["created_by"] == MIGRATED_BY == out.crops[0]["created_by"]
    # everything of the farmer was approved when the farmer was
    for r in (out.phones[0], out.lands[0], out.crops[0], out.households[0], out.members[0]):
        assert (r["last_approved_by"], r["last_approved_at"]) == ("approver", approved)
    assert (out.households[0]["created_by"], out.members[0]["created_by"]) == ("clerk", "clerk")


def test_never_approved_takes_its_last_change(transformer):
    from farmer_profile.transform import MIGRATED_BY
    out = transformer(data([farmer(1, state="in_review", creator="clerk")], lands=[land(1, 1)]))
    f, l = out.farmers[0], out.lands[0]
    assert (f["last_approved_by"], f["last_approved_at"]) == (MIGRATED_BY, datetime(2025, 2, 1))
    assert (l["last_approved_by"], l["last_approved_at"]) == (MIGRATED_BY, datetime(2025, 1, 1))
    # an approver without a user in farmer profile
    f = transformer(data([farmer(1, approved_at=datetime(2025, 3, 1))])).farmers[0]
    assert (f["last_approved_by"], f["last_approved_at"]) == (MIGRATED_BY, datetime(2025, 3, 1))


def test_ids_are_stable():
    from farmer_profile.transform import record_id
    assert record_id("farmer", 12) == record_id("farmer", 12) != record_id("land", 12)


def test_values_master_data_does_not_have_are_left_empty(models, pack_root):
    """A code or location missing from Master Data is not migrated: the field stays empty and it is reported."""
    from farmer_profile.codes import PackCodes
    from farmer_profile.geo import Geo
    from farmer_profile.masterdata import MasterData
    from farmer_profile.transform import Transformer
    master = MasterData.from_pack(pack_root)
    master.codes["MARITAL_STATUS"].discard("married")
    master.bindings = {("Farmer", "marital_status"): {"MARITAL_STATUS"},
                       ("Farmer", "income_sources"): {"SOURCE_OF_INCOME"},
                       ("Crop", "commodity"): {"CROP_COMMODITY"}}
    master.codes["SOURCE_OF_INCOME"].discard("livestock")
    master.codes["CROP_COMMODITY"].discard("teff")
    t = Transformer(PackCodes(pack_root), Geo(pack_root, master.nodes), master)
    out = t(data([farmer(1, martial_status="married")], lands=[land(1, 1)], crops=[crop(1, 1, "Teff")],
                 incomes=[{"partner_id": 1, "name": "Crop Production"}, {"partner_id": 1, "name": "Livestock Production"}]))
    f = out.farmers[0]
    assert f["marital_status"] is None
    assert f["income_sources"] == ["crop"]
    assert out.crops[0]["commodity"] is None
    dropped = {(i.field, i.value) for i in out.issues if i.reason.startswith("not in Master Data")}
    assert dropped == {("marital_status", "married"), ("income_sources", "livestock"),
                       ("commodity", "teff")}


def test_location_master_data_does_not_have_falls_back_a_level(models, pack_root):
    from farmer_profile.geo import Geo
    from farmer_profile.masterdata import MasterData
    master = MasterData.from_pack(pack_root)
    code = "140101101001"
    parent = master.nodes[code]["parent"]
    geo = Geo(pack_root, {k: v for k, v in master.nodes.items() if k != code})
    assert geo.pcode("kebele", code) is None
    assert geo.lowest({"kebele": code, "woreda": parent}) == (parent, "woreda")


# -- draft farmers go to Gen2's farmer intake form, not its register ---------------------------------------

HOUSEHOLD_9 = [{"id": 9, "name": "hh", "create_date": datetime(2025, 1, 1), "write_date": datetime(2025, 1, 1),
                "creator": "clerk"}]


def household_of(*farmers):
    """One household (id 9) holding these farmers, the first as its head."""
    return {"households": HOUSEHOLD_9,
            "memberships": [{"id": 10 + i, "household_id": 9, "farmer_id": f, "kinds": "Head" if i == 0 else "Son"}
                            for i, f in enumerate(farmers)]}


def intake_ids(out, mnemonic):
    return [r["internal_record_id"] for r in out.intake.get(mnemonic, [])]


def test_is_draft():
    from farmer_profile.transform import is_draft
    assert is_draft(farmer(1, state="draft")) and is_draft(farmer(1, state=None)) and is_draft(farmer(1, state="Draft "))
    assert not is_draft(farmer(1, state="approved")) and not is_draft(farmer(1, state="rejected"))
    assert not is_draft(farmer(1, state="update_requested")) and not is_draft(farmer(1, state="in_review"))
    # disabled wins; a person who is not a farmer is a household member only
    assert not is_draft(farmer(1, state="draft", disabled=datetime(2025, 3, 1)))
    assert not is_draft(farmer(1, state="draft", is_farmer="no"))


def test_a_draft_farmer_alone_is_one_submission(transformer):
    from farmer_profile.transform import INTAKE_FORM_ID, INTAKE_REGISTER_ID, record_id, submission_id
    out = transformer(data([farmer(1, state="draft", farmer_id="FR-0123456789")],
                           phones=[phone(1, 1, "0911000001", "primary")], lands=[land(1, 1)], crops=[crop(1, 1, "Teff")],
                           livestock=[livestock(1, 1, "Cattle", 4)]))
    # nothing of it is in the register
    for name in ("households", "farmers", "members", "phones", "lands", "crops", "livestock", "farm_inputs", "memberships"):
        assert getattr(out, name) == [], name
    sub = out.submissions
    assert len(sub) == 1
    assert sub[0]["submission_id"] == submission_id(1) and sub[0]["form_id"] == INTAKE_FORM_ID
    assert sub[0]["register_id"] == INTAKE_REGISTER_ID
    assert (sub[0]["draft_status"], sub[0]["approval_status"], sub[0]["submission_source"]) == ("DRAFT", "PENDING", "PARTNER")
    assert sub[0]["remarks"] == "Migrated from Gen 1 draft farmer, Gen 1 Farmer ID FR-0123456789"
    assert sub[0]["first_created_at"] == sub[0]["last_updated_at"] == datetime(2025, 1, 1)
    # the farmer has no Farmer ID (Gen2 gives one on approval), is ACTIVE in the form, and keeps its Gen1 state
    f = out.intake["Farmer"][0]
    assert f["internal_record_id"] == record_id("farmer", 1) and f["functional_record_id"] is None
    assert (f["record_status"], f["record_status_reason"], f["legacy_state"]) == ("ACTIVE", None, "draft")
    # the household of its own, the member, and the farmer's children are in the same submission
    assert len(out.intake["Household"]) == 1 and len(out.intake["HouseholdMember"]) == 1
    assert f["link_internal_record_id"] == out.intake["Household"][0]["internal_record_id"]
    assert {"Household", "Farmer", "HouseholdMember", "FarmerPhone", "Land", "Crop", "Livestock"} <= set(out.intake)
    for mnemonic, rows in out.intake.items():
        assert {r["submission_id"] for r in rows} == {submission_id(1)}, mnemonic
        assert {r["application_reference"] for r in rows} == {sub[0]["application_reference"]}, mnemonic
        assert {(r["record_status"], r["record_status_reason"]) for r in rows} == {("ACTIVE", None)}, mnemonic
    # a rerun gives the same submission
    assert transformer(data([farmer(1, state="draft")])).submissions[0]["submission_id"] == submission_id(1)


def test_a_draft_farmer_without_a_farmer_id_says_so(transformer):
    out = transformer(data([farmer(1, state="draft")]))
    assert out.submissions[0]["remarks"] == "Migrated from Gen 1 draft farmer, no Gen 1 Farmer ID"


def test_a_draft_beside_an_active_farmer_links_to_the_household_in_the_register(transformer):
    from farmer_profile.transform import record_id
    out = transformer(data([farmer(1), farmer(2, state="draft")], **household_of(1, 2)))
    # the household and both members are in the register, ACTIVE; the draft farmer is in the form
    assert [h["record_status"] for h in out.households] == ["ACTIVE"]
    assert [(m["is_head"], m["record_status"]) for m in out.members] == [(True, "ACTIVE"), (False, "ACTIVE")]
    assert [f["internal_record_id"] for f in out.farmers] == [record_id("farmer", 1)]
    assert intake_ids(out, "Farmer") == [record_id("farmer", 2)]
    assert out.intake["Farmer"][0]["link_internal_record_id"] == record_id("household", 9)
    assert "Household" not in out.intake and "HouseholdMember" not in out.intake


def test_a_household_of_drafts_only_goes_into_its_heads_submission(transformer):
    """Two drafts and nobody else: the head's submission has the household and its members; the other draft's
    submission has only the farmer, linked to that household."""
    from farmer_profile.transform import application_reference, record_id, submission_id
    out = transformer(data([farmer(1, state="draft"), farmer(2, state="draft")], **household_of(1, 2)))
    assert out.households == [] and out.members == [] and out.farmers == []  # nothing in the register
    assert intake_ids(out, "Household") == [record_id("household", 9)]
    assert {h["submission_id"] for h in out.intake["Household"]} == {submission_id(1)}  # farmer 1 is the head
    assert {m["submission_id"] for m in out.intake["HouseholdMember"]} == {submission_id(1)}
    assert len(out.intake["HouseholdMember"]) == 2
    assert {f["internal_record_id"]: f["submission_id"] for f in out.intake["Farmer"]} == {
        record_id("farmer", 1): submission_id(1), record_id("farmer", 2): submission_id(2)}
    assert {f["link_internal_record_id"] for f in out.intake["Farmer"]} == {record_id("household", 9)}
    assert {h["record_status"] for h in out.intake["Household"]} == {"ACTIVE"}
    assert len(out.submissions) == 2
    assert any(i.severity == "check" and i.entity == "household" and "submission of its head" in i.reason
               for i in out.issues)
    assert application_reference(1) != application_reference(2)


def test_the_head_is_the_head_membership_else_the_farmer_marked_head(transformer):
    from farmer_profile.transform import submission_id
    # the second farmer is the Head membership
    memberships = household_of(1, 2)
    for m in memberships["memberships"]:
        m["kinds"] = "Son" if m["farmer_id"] == 1 else "Head"
    out = transformer(data([farmer(1, state="draft"), farmer(2, state="draft")], **memberships))
    assert {h["submission_id"] for h in out.intake["Household"]} == {submission_id(2)}
    # no Head membership: the farmer marked household head
    for m in memberships["memberships"]:
        m["kinds"] = "Son"
    out = transformer(data([farmer(1, state="draft", hh_is_household_head="no"),
                            farmer(2, state="draft", hh_is_household_head="yes")], **memberships))
    assert {h["submission_id"] for h in out.intake["Household"]} == {submission_id(2)}


def test_a_household_of_drafts_with_no_clear_draft_head_is_held_back(transformer):
    from farmer_profile.transform import HouseholdHeld
    memberships = household_of(1, 2)
    for m in memberships["memberships"]:
        m["kinds"] = "Son"  # nobody is the head, and nobody is marked
    with pytest.raises(HouseholdHeld, match="does not say which is its head"):
        transformer(data([farmer(1, state="draft", hh_is_household_head="no"),
                          farmer(2, state="draft", hh_is_household_head="no")], **memberships))
    # two marked
    with pytest.raises(HouseholdHeld, match="does not say which is its head"):
        transformer(data([farmer(1, state="draft", hh_is_household_head="yes"),
                          farmer(2, state="draft", hh_is_household_head="yes")], **memberships))
    # the head is a person who is not a farmer: by the Head membership, or as the only member marked head
    memberships = household_of(3, 1, 2)
    people = [farmer(1, state="draft", hh_is_household_head="no"), farmer(2, state="draft", hh_is_household_head="no"),
              farmer(3, is_farmer="no", hh_is_household_head="yes")]
    with pytest.raises(HouseholdHeld, match="the Head membership, 3. is not one of them"):
        transformer(data(people, **memberships))
    for m in memberships["memberships"]:
        m["kinds"] = "Son"
    with pytest.raises(HouseholdHeld, match="the member marked household head, 3. is not one of them"):
        transformer(data(people, **memberships))


def test_no_head_is_ever_guessed(transformer):
    """source.HEADED leaves out a household without one head; if one gets here all the same, it is held back."""
    from farmer_profile.transform import HouseholdHeld
    for marked in ("no", "yes"):  # nobody is marked head, or both are
        memberships = household_of(1, 2)
        for m in memberships["memberships"]:
            m["kinds"] = "Son"
        with pytest.raises(HouseholdHeld, match="does not say which is its head"):
            transformer(data([farmer(i, state="approved", hh_is_household_head=marked) for i in (1, 2)], **memberships))


def test_a_household_without_one_head_is_not_migrated_and_its_farmer_is(transformer):
    """Decided 11 Dec 2026: source.read leaves the household out, and says whose it is (headless)."""
    from farmer_profile.transform import NO_HEAD, NO_HEAD_NOT_A_FARMER, PLACEMENT, record_id
    rows = [{"household_id": 9, "farmer_id": 1}, {"household_id": 9, "farmer_id": 2}]
    out = transformer(data([farmer(1, hh_is_household_head="yes"), farmer(2, is_farmer="no")], headless=rows))
    assert out.households == [] and out.members == []
    assert [(f["internal_record_id"], f["link_internal_record_id"]) for f in out.farmers] == [(record_id("farmer", 1), None)]
    got = {(i.severity, i.entity, i.odoo_id, i.field, str(i.value), i.reason) for i in out.issues if i.field == "household"}
    assert got == {("check", "farmer", 1, "household", "9", NO_HEAD),
                   ("skipped", "household_member", 2, "household", "9", NO_HEAD_NOT_A_FARMER)}
    assert set(out.placement) <= set(PLACEMENT)
    from farmer_profile import source
    assert source.fingerprint({"farmers": [], "headless": rows}) == source.fingerprint({"farmers": []})


def test_a_household_without_one_head_that_is_a_copy_says_so(transformer):
    """source.copies: its people are the same as a migrated household's (Gen1 production 24764 = 24757). Someone who
    is not a farmer is not migrated again; a farmer is migrated without a household, as before, and is reported."""
    from farmer_profile.transform import NO_HEAD, NO_HEAD_COPY, NO_HEAD_COPY_FARMER, PLACEMENT
    rows = [{"household_id": 9, "farmer_id": 1, "copy_of": 8, "twin": 11},
            {"household_id": 9, "farmer_id": 2, "copy_of": 8, "twin": 12}]
    out = transformer(data([farmer(1, hh_is_household_head="yes"), farmer(2, is_farmer="no")], headless=rows))
    assert out.households == [] and out.members == [] and len(out.farmers) == 1
    got = {(i.severity, i.entity, i.odoo_id, i.field, str(i.value), i.reason) for i in out.issues if i.field in ("household", "duplicate")}
    assert got == {("check", "farmer", 1, "household", "9", NO_HEAD),
                   ("check", "farmer", 1, "duplicate", "farmer 11 in household 8", NO_HEAD_COPY_FARMER),
                   ("skipped", "household_member", 2, "household", "9 is a copy of 8 (this person: 12)", NO_HEAD_COPY)}
    assert out.placement["no_head_copy"] == 1 and not out.placement["no_head_not_migrated"]
    assert set(out.placement) <= set(PLACEMENT)


def test_a_draft_beside_only_disabled_farmers_is_reported(transformer):
    out = transformer(data([farmer(1, disabled=datetime(2025, 3, 1), disabled_reason="moved"), farmer(2, state="draft")], **household_of(1, 2)))
    assert [h["record_status"] for h in out.households] == ["ACTIVE"]
    assert any(i.severity == "check" and i.entity == "household" and "none of its other farmers" in i.reason
               for i in out.issues)


def test_members_who_are_not_farmers_follow_the_household(transformer):
    from farmer_profile.transform import record_id
    # an approved person who is not a farmer does not make the draft farmer's household live
    out = transformer(data([farmer(1, state="draft"), farmer(2, is_farmer="no")], **household_of(1, 2)))
    assert out.households == [] and out.members == [] and out.farmers == []
    assert intake_ids(out, "Household") == [record_id("household", 9)]
    assert sorted(intake_ids(out, "HouseholdMember")) == sorted([record_id("member", 10), record_id("member", 11)])
    assert {m["record_status"] for m in out.intake["HouseholdMember"]} == {"ACTIVE"}
    # with an approved farmer in the household, they stay in the register
    out = transformer(data([farmer(1, state="draft"), farmer(2), farmer(3, is_farmer="no")], **household_of(1, 2, 3)))
    assert len(out.households) == 1 and len(out.members) == 3 and "Household" not in out.intake


def test_rows_of_a_disabled_or_rejected_draft_stay_in_the_register(transformer):
    out = transformer(data([farmer(1, state="draft", disabled=datetime(2025, 3, 1), disabled_reason="dead")]))
    assert out.submissions == [] and out.intake == {} and out.farmers[0]["record_status"] == "INACTIVE"


def test_intake_tables_list_the_submissions_first(transformer):
    out = transformer(data([farmer(1, state="draft")]))
    names = [m for m, _ in out.intake_tables()]
    assert names[0] == "Submission" and names[1:] == [m for m, _ in out.tables()]


def test_joined_results_keep_the_intake_rows(transformer):
    from farmer_profile.transform import Result
    a = transformer(data([farmer(1, state="draft")]))
    b = transformer(data([farmer(2, state="draft")]))
    both = Result.joined([a, b])
    assert len(both.submissions) == 2 and len(both.intake["Farmer"]) == 2


def test_what_becomes_of_each_farmer_id(transformer):
    """Counted for the dry run: where each Gen1 Farmer ID goes (legacy_farmer_id), and who has none."""
    from farmer_profile.transform import ID_KINDS
    out = transformer(data([
        farmer(1, state="approved", farmer_id="FR-0123456789"),
        farmer(2, state="update_requested", farmer_id="fr 12345"),
        farmer(3, state="approved"),
        farmer(4, state="draft", farmer_id="FR-0123456780"),
        farmer(5, state="draft"),
        farmer(6, state="rejected", farmer_id="FR-0123456781"),
        farmer(7, state="rejected"),
        farmer(8, state="approved", farmer_id="FR-0123456782", is_farmer="no"),  # a member only: not counted
    ]))
    assert dict(out.id_counts) == {"legacy": 2, "none": 1, "draft_legacy": 1, "draft_none": 1,
                                   "rejected_legacy": 1, "rejected_none": 1}
    assert set(out.id_counts) <= set(ID_KINDS)


def test_gen1_code_is_the_unit_id_one_to_one(models, pack_root):
    from farmer_profile.geo import Geo
    from farmer_profile.masterdata import MasterData
    master = MasterData.from_pack(pack_root)
    geo = Geo(pack_root, master.nodes)
    kebele = "140101101001"
    assert geo.pcode("kebele", kebele) == kebele
    assert geo.pcode("kebele", f" {kebele} ") == kebele           # only whitespace is tolerated
    assert geo.pcode("kebele", "ET" + kebele) is None             # no prefix stripping
    assert geo.pcode("kebele", "0" + kebele) is None              # no zero padding
    assert geo.pcode("woreda", kebele) is None                    # the unit exists, at another level
    assert geo.pcode("kebele", None) is None and geo.pcode("kebele", "") is None
    assert geo.lowest({"region": "ET14", "kebele": "nope"}) == ("ET14", "region")
    chain = [n["level_value_id"] for n in geo.hierarchy(kebele)["hierarchy"]]
    assert chain[0] == "ET" and chain[-1] == kebele and len(chain) == 5


def test_every_pack_unit_maps_to_itself(models, pack_root):
    from farmer_profile.geo import Geo
    from farmer_profile.masterdata import MasterData
    geo = Geo(pack_root, MasterData.from_pack(pack_root).nodes)
    for code, node in geo.nodes.items():
        if node["level_mnemonic"] in ("region", "zone", "woreda", "kebele"):
            assert geo.pcode(node["level_mnemonic"], code) == code


def test_only_a_farmer_marked_household_head_gets_a_household_of_their_own(transformer):
    """Decided 9 Dec 2026: in no household in farmer profile, a farmer marked household head gets a household of
    their own; a farmer who is not gets none (a Farmer record without one); someone who is not a farmer is not
    migrated."""
    from farmer_profile.transform import ALONE_NOT_A_FARMER, NO_HOUSEHOLD, record_id
    out = transformer(data([farmer(1), farmer(2, hh_is_household_head="no"), farmer(3, hh_is_household_head=None),
                            farmer(4, is_farmer="no")], phones=[phone(1, 2, "0911000002", "primary")],
                           lands=[land(1, 2)], crops=[crop(1, 2, "Teff")]))
    assert [h["internal_record_id"] for h in out.households] == [record_id("household", "solo-1")]
    assert [m["internal_record_id"] for m in out.members] == [record_id("member", "solo-1")]
    links = {f["internal_record_id"]: f["link_internal_record_id"] for f in out.farmers}
    assert links == {record_id("farmer", 1): record_id("household", "solo-1"), record_id("farmer", 2): None,
                     record_id("farmer", 3): None}
    # the farmer without a household keeps their records
    assert [r["link_internal_record_id"] for r in out.phones + out.lands + out.crops] == [record_id("farmer", 2)] * 3
    got = {(i.severity, i.entity, i.odoo_id, i.reason) for i in out.issues if i.field == "household"}
    assert ("check", "farmer", 2, NO_HOUSEHOLD) in got and ("check", "farmer", 3, NO_HOUSEHOLD) in got
    assert ("skipped", "household_member", 4, ALONE_NOT_A_FARMER) in got


def test_a_farmer_in_a_household_keeps_it_whatever_the_head_mark(transformer):
    memberships = [{"id": 11, "household_id": 9, "farmer_id": 1, "kinds": "Head"},
                   {"id": 12, "household_id": 9, "farmer_id": 2, "kinds": "Son"}]
    households = [{"id": 9, "name": "hh", "create_date": datetime(2025, 1, 1), "write_date": datetime(2025, 1, 1),
                   "creator": "clerk"}]
    out = transformer(data([farmer(1), farmer(2, hh_is_household_head="no")], households=households,
                           memberships=memberships))
    from farmer_profile.transform import record_id
    assert {f["link_internal_record_id"] for f in out.farmers} == {record_id("household", 9)}
    assert len(out.members) == 2


def test_a_rejected_farmer_is_a_rejected_submission(transformer):
    """Decided 10 Dec 2026: rejected is no inactive record. A farmer rejected in farmer profile goes to the farmer intake
    form as Gen2 rejects a submission: FINAL, REJECTED, by whom and when, the reason in its remarks; no Farmer ID."""
    from farmer_profile.transform import is_rejected, record_id, submission_id
    rejected = farmer(1, state="rejected", rejection_reason="Photo is not clear", farmer_id="FR-0123456789",
                      rejected_by="approver.am", rejected_at=datetime(2025, 4, 2, 9, 30))
    out = transformer(data([rejected], lands=[land(1, 1)], crops=[crop(1, 1, "Teff")]))
    assert out.farmers == [] and out.lands == [] and out.crops == []
    [sub] = out.submissions
    assert (sub["submission_id"], sub["draft_status"], sub["approval_status"]) == (submission_id(1), "FINAL", "REJECTED")
    assert (sub["approved_by"], sub["approved_at"]) == ("approver.am", datetime(2025, 4, 2, 9, 30))
    assert "Photo is not clear" in sub["remarks"] and "FR-0123456789" in sub["remarks"]
    [f] = out.intake["Farmer"]
    assert f["internal_record_id"] == record_id("farmer", 1) and f["functional_record_id"] is None
    assert len(out.intake["Land"]) == 1 and len(out.intake["Crop"]) == 1
    # disabled or archived wins: those stay in the register
    assert not is_rejected(farmer(1, state="rejected", disabled=datetime(2025, 3, 1)))
    assert not is_rejected(farmer(1, state="rejected", active=False))
    assert not is_rejected(farmer(1, state="rejected", is_farmer="no"))


def test_where_the_farmers_and_households_go_is_counted(transformer):
    from farmer_profile.transform import PLACEMENT
    mem = household_of(1, 2)  # a household of two drafts, the first its head
    out = transformer(data([farmer(1, state="draft"), farmer(2, state="draft"), farmer(3, state="draft"),
                            farmer(4, state="approved")], **mem))
    # 3 is a draft in no household, 4 an approved farmer in none
    assert dict(out.placement) == {"farmers_register": 1, "farmers_draft": 3, "households_register": 1,
                                   "households_single": 1, "households_head": 1, "drafts_linking": 1, "solo": 2}
    assert set(out.placement) <= set(PLACEMENT)


def test_the_gen1_row_id_is_written_as_legacy_id_on_farmers_and_households(transformer):
    mem = household_of(1, 2)
    out = transformer(data([farmer(1, state="approved"), farmer(2, state="approved"), farmer(3, state="approved")], **mem))
    assert {r["legacy_id"] for r in out.farmers} == {"1", "2", "3"}
    # the household is the Gen1 household's row; the one made for farmer 3, in no household, has no Gen1 row
    legacy = sorted(r["legacy_id"] or "" for r in out.households)
    assert legacy[0] == "" and legacy[1] == str(mem["households"][0]["id"])
    assert all("legacy_id" not in m for m in out.members)


def test_the_fingerprint_changes_when_the_row_id_part_is_missing_from_an_old_one():
    from farmer_profile import source
    now = source.fingerprint({"farmers": [{"id": 7}], "households": [{"id": 70}]})
    old = {k: v for k, v in now.items() if k != "legacy_id"}
    assert source.changed_parts(old, now) == ["legacy_id"]
    assert source.changed_parts(now, source.fingerprint({"farmers": [{"id": 7}], "households": [{"id": 70}]})) == []


def test_is_duplicated_is_carried_as_gen1_has_it_and_an_approved_duplicate_is_reported(transformer):
    out = transformer(data([farmer(1, state="approved", is_duplicated=True), farmer(2, state="approved", is_duplicated=False),
                            farmer(3, state="approved", is_duplicated=None),
                            farmer(4, state="draft", is_duplicated=True),
                            farmer(5, state="approved", is_duplicated=True, active=False),
                            farmer(6, state="approved", is_duplicated=True, disabled=datetime(2025, 3, 1))]))
    flags = {r["legacy_id"]: r["is_duplicated"] for r in out.farmers}
    assert flags == {"1": True, "2": False, "3": None, "5": True, "6": True}
    # only an approved farmer that is ACTIVE in Gen2 is reported: not a draft, an archived or a disabled one
    assert [(i.severity, i.odoo_id) for i in out.issues if i.field == "is_duplicated"] == [("check", 1)]


def test_the_fingerprint_counts_is_duplicated_only_when_it_is_set():
    from farmer_profile import source
    base = {"id": 7, "given_name": "A"}
    unset = source.fingerprint({"farmers": [{**base, "is_duplicated": None}]})
    assert unset == source.fingerprint({"farmers": [base]})   # records loaded before the flag was read: unchanged
    assert source.changed_parts(unset, source.fingerprint({"farmers": [{**base, "is_duplicated": True}]})) == ["farmers"]
    assert source.changed_parts(source.fingerprint({"farmers": [{**base, "is_duplicated": False}]}),
                                source.fingerprint({"farmers": [{**base, "is_duplicated": True}]})) == ["farmers"]


def test_every_farmer_has_given_consent(transformer):
    """Decided 14 Dec 2026: every migrated farmer's data consent (consent_form) is yes, in the register and the intake form."""
    out = transformer(data([farmer(1, state="approved"), farmer(2, state="draft"), farmer(3, state="rejected")]))
    assert [f["consent_form"] for f in out.farmers] == [True]
    assert [f["consent_form"] for f in out.intake["Farmer"]] == [True, True]
