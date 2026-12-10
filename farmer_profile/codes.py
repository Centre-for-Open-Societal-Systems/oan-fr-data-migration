"""Odoo (g2p_ati) values to the registry's codes.

The codes are the country pack's (openg2p-data packs/ETH and ETH-OAN), the
lists Master Data serves to the registry. A value with no code returns None
and the caller records it as a problem: nothing is guessed.

Since openg2p-data PR 94 the ETH-OAN lists take Gen1's own codes and names
(scripts/packs/sources/gen1_alignment/crosswalk.csv), so most Gen1 values are
their Gen2 code as they are. The tables below are what still differs: Gen1's
selection keys written in another case, and the Gen2-only codes Gen1 has a value for.
"""
import json
import re
from pathlib import Path

GENDER = {"male": "Male", "female": "Female"}
MARITAL_STATUS = {"single": "single", "married": "married", "widowed": "widowed",
                  "divorced": "divorced", "separated": "SEPARATED"}
# Gen1 also has read_and_write for read_write
EDUCATION = {"illiterate": "illiterate", "read_write": "read_write", "read_and_write": "read_write",
             "non_formal": "NON_FORMAL", "basic": "basic", "primary": "PRIMARY", "intermediary": "intermediary",
             "secondary": "SECONDARY", "tertiary": "TERTIARY", "higher_education": "higher_education"}
FARMING_TYPE = {"crop_farming": "crop_farming", "livestock_farming": "livestock_farming",
                "mixed_farming": "mixed_farming"}
LAND_OWNERSHIP = {"owner": "owner", "tenant": "tenant", "crop_share": "crop_share", "family_gift": "family_gift"}
# Free-text Gen1 fields that are migrated only as one of a Master Data list's own values: a value is kept when it IS
# one of them, by code or by display name (case, spaces and punctuation aside). A synonym or another wording is not
# translated (decided 10 Dec 2026): it is left empty and reported, for Master Data's owners to add or to answer.
# Gen1 field (g2p_land_information) -> its Master Data list
AS_LISTED = {"current_land_use": "CURRENT_LAND_USE", "means_of_acquisition": "MEANS_OF_ACQUISITION",
             "soil_fertility": "SOIL_FERTILITY"}
# g2p_hh_income names (the pack's names are Gen1's too: Crop Production is crop)
INCOME = {"crop production": "crop", "livestock production": "livestock",
          "government/ ngo support": "gov_ngo", "government/ngo support": "gov_ngo",
          "others": "other", "shop": "shop"}
# The income code a value Gen2 has no code for is written as (its name goes in source_of_income_other)
OTHER_INCOME = "other"
# The relationship of the household head
HEAD = "Head"
# A farmer's main income, when they have several: the first of these they have (the mapping sheet's Farmer tab,
# row 40, and Value Mappings rows 16-19; decided in issue 34). Gen1 never asked for a main one. A code the
# sheet does not rank (shop) comes after them.
INCOME_PRIORITY = [INCOME[name] for name in ("crop production", "livestock production", "government/ngo support",
                                             "others")]


def main_income(codes):
    """The main one of a farmer's income codes: the first by INCOME_PRIORITY, None when there is none."""
    ranked = sorted(dict.fromkeys(c for c in codes if c),
                    key=lambda c: INCOME_PRIORITY.index(c) if c in INCOME_PRIORITY else len(INCOME_PRIORITY))
    return ranked[0] if ranked else None


# g2p_group_membership_kind names; the head is marked separately (is_head)
RELATIONSHIP = {"head": "Head", "wife - head": "Wife - Head", "husband - head": "Husband - Head",
                "son": "Son", "daughter": "Daughter", "parent": "PARENT", "sibling": "SIBLING", "other": "Other"}
# Gen1 primary commodity codes whose Master Data code differs: Gen1 has Malt Barley as `malt` here and as
# `malt_barley` in its crop list; Master Data has `malt_barley`
COMMODITY_ALIASES = {"malt": "malt_barley"}


def yes_no(value):
    """Odoo stores yes/no answers as text; None when not answered or unreadable."""
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    text = str(value).strip().lower()
    return True if text in ("yes", "true", "1") else False if text in ("no", "false", "0") else None


def lookup(table: dict, value):
    """The code for an Odoo selection value, None when it has none."""
    if value is None or value == "":
        return None
    return table.get(str(value).strip().lower())


def _items(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, list) else next(v for v in data.values() if isinstance(v, list))


def _key(text) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(text).lower()).strip()


def by_name(values) -> dict[str, str]:
    """A list's values as {key of its code or of its display name: code}."""
    index = {}
    for v in values:
        code = v.get("value_code") if isinstance(v, dict) else None
        if code:
            for name in (code, v.get("value_display")):
                if name:
                    index.setdefault(_key(name), code)
    index.pop("", None)
    return index


def find(index: dict, value):
    """The code of a value that is one of the list's values (codes.by_name), else None."""
    return index.get(_key(value)) if value not in (None, "") and index else None


def pack_lists(pack_root) -> dict[str, list]:
    """Every code list of the pack: {list id: its values}; ETH-OAN's list wins over ETH's, as Master Data loads them."""
    out = {}
    for pack in ("ETH", "ETH-OAN"):
        for path in sorted((Path(pack_root) / pack).rglob("*.json")):
            try:
                doc = json.loads(path.read_text(encoding="utf-8"))
            except (ValueError, UnicodeDecodeError):
                continue
            for item in doc if isinstance(doc, list) else [doc]:
                if isinstance(item, dict) and isinstance(item.get("values"), list):
                    attribute = item.get("attribute_id") or item.get("attribute_code")
                    if attribute:
                        out[attribute] = item["values"]
    return out


class PackCodes:
    """Code lists from the country pack, matched by code or by display name."""

    def __init__(self, pack_root: Path):
        self.root = Path(pack_root)
        agriculture = "ETH-OAN/domains/agriculture/"
        self.crops = self._index(agriculture + "crop_commodity.json")
        self.seasons = self._index(agriculture + "crop_season.json")
        self.infestation_agents = self._index(agriculture + "infestation_agent.json")
        self.languages = self._index("ETH-OAN/codelists/language.json")
        self.livestock_types = self._index(agriculture + "livestock_type.json")
        self.livestock_diseases = self._index(agriculture + "livestock_disease.json")
        self.water_sources = self._index(agriculture + "water_source.json")
        self.machinery_types = self._index(agriculture + "farm_machinery.json")
        self.finance_access_types = self._index(agriculture + "finance_access_type.json")
        self.irrigation_methods = self._index(agriculture + "irrigation_method.json")
        self._lists = None

    def listed(self, attribute: str) -> dict[str, str]:
        """A pack list's values by code and display name (codes.by_name): what Master Data was seeded from, used when
        a run has no Master Data names (--pack-only, tests)."""
        if self._lists is None:
            self._lists = {a: by_name(v) for a, v in pack_lists(self.root).items()}
        return self._lists.get(attribute, {})

    def _index(self, relative: str) -> dict[str, str]:
        index = {}
        for item in _items(self.root / relative):
            code = item["value_code"]
            index[_key(code)] = code
            index[_key(item.get("value_display") or "")] = code
            # "Meher (main rains)" is also called "Meher", "Guragigna (Gurage)" "Gurage"
            display = item.get("value_display") or ""
            index.setdefault(_key(re.sub(r"\(.*\)", "", display)), code)
            for inner in re.findall(r"\(([^)]*)\)", display):
                index.setdefault(_key(inner), code)
        index.pop("", None)
        return index

    def crop(self, name):
        if not name:
            return None
        return self.crops.get(_key(name)) or self.crops.get(_key("crop " + str(name)))

    def season(self, name):
        if not name:
            return None
        return self.seasons.get(_key(name)) or self.seasons.get(_key("season " + str(name)))

    @staticmethod
    def _find(index, name):
        return index.get(_key(name)) if name else None

    def infestation_agent(self, name):
        return self._find(self.infestation_agents, name)

    def livestock_type(self, name):
        return self._find(self.livestock_types, name)

    def livestock_disease(self, name):
        return self._find(self.livestock_diseases, name)

    def water_source(self, name):
        return self._find(self.water_sources, name)

    def machinery_type(self, name):
        return self._find(self.machinery_types, name)

    def finance_access_type(self, name):
        return self._find(self.finance_access_types, name)

    def irrigation_method(self, name):
        return self._find(self.irrigation_methods, name)

    def language(self, name):
        return self._find(self.languages, name)
