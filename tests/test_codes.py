"""Every code the migration writes from its own tables is one the pinned pack has.

Since openg2p-data PR 94 the ETH-OAN lists take Gen1's codes (MALE became Male, SOI_CROP_PRODUCTION
crop, SELF Head...). A table left on an old code would have its values dropped by the Master Data
check for almost every farmer, so this fails first.
"""
import json
from pathlib import Path

import pytest

from farmer_profile import codes as C

# codes.py table -> the Master Data list its values must be in
TABLES = {
    "GENDER": "GENDER", "MARITAL_STATUS": "MARITAL_STATUS", "EDUCATION": "EDUCATION_LEVEL",
    "FARMING_TYPE": "FARMING_TYPE", "LAND_OWNERSHIP": "LAND_OWNERSHIP_TYPE", "CURRENT_LAND_USE": "CURRENT_LAND_USE",
    "MEANS_OF_ACQUISITION": "MEANS_OF_ACQUISITION", "SOIL_FERTILITY": "SOIL_FERTILITY",
    "INCOME": "SOURCE_OF_INCOME", "RELATIONSHIP": "RELATIONSHIP_TO_HEAD", "COMMODITY_ALIASES": "CROP_COMMODITY",
}
# Codes the transform writes itself
CONSTANTS = [("OTHER_INCOME", "SOURCE_OF_INCOME"), ("HEAD", "RELATIONSHIP_TO_HEAD")]


@pytest.fixture(scope="module")
def lists(pack_root):
    """list id -> its codes; ETH-OAN's list wins over ETH's, as Master Data loads them."""
    out = {}
    for pack in ("ETH", "ETH-OAN"):
        for path in sorted((Path(pack_root) / pack).rglob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                continue
            if isinstance(data, dict) and "attribute_code" in data and isinstance(data.get("values"), list):
                out[data["attribute_code"]] = {v["value_code"] for v in data["values"]}
    return out


@pytest.mark.parametrize("table", sorted(TABLES))
def test_every_code_of_a_table_is_in_its_master_data_list(lists, table):
    codes = lists[TABLES[table]]
    assert {k: v for k, v in getattr(C, table).items() if v not in codes} == {}


@pytest.mark.parametrize(("name", "list_id"), CONSTANTS)
def test_the_codes_the_transform_writes_are_in_master_data(lists, name, list_id):
    assert getattr(C, name) in lists[list_id]


def test_phone_types_are_in_master_data(lists):
    assert {"primary", "secondary", "other"} <= lists["PHONE_NUMBER_TYPE"]


def test_the_catch_all_other_codes_are_in_master_data(lists):
    assert "AGENT_OTHER" in lists["INFESTATION_AGENT"]
    assert "LIVESTOCK_DISEASE_OTHER_DISEASE" in lists["LIVESTOCK_DISEASE"]


def test_crops_and_seasons_come_from_eth_oan(pack_root):
    """Gen1's crop names are the ETH-OAN pack's: wheat is generic wheat, not bread wheat."""
    pack = C.PackCodes(pack_root)
    assert [pack.crop(n) for n in ("Wheat", "Maize (Corn)", "Malt Barley", "Nug", "Korerima")] == \
        ["wheat", "maize", "malt_barley", "nug", "korerima"]
    assert pack.season("Meher") == "SEASON_MEHER"


def test_gen1_names_find_their_codes(pack_root):
    pack = C.PackCodes(pack_root)
    assert pack.water_source("Well Water(GroundWater)") == "well_water"
    assert pack.language("Afaan Oromoo") == "Afaan Oromoo" and pack.language("Other Languages") == "Other"
    assert pack.infestation_agent("Septoria Leaf Spot") == "septoria_leaf_spot"
    assert pack.infestation_agent("Something new") is None
