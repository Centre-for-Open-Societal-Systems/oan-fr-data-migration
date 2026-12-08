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
CURRENT_LAND_USE = {"agricultural": "AGRICULTURAL", "residential": "RESIDENTIAL",
                    "grazing": "GRAZING", "forest": "FOREST",
                    # farmer profile's own words (the land's form, and the land records NRLAIS gave it) for the
                    # same uses; Fallow, Mixed, Built up area, Wood Land and Undefined wait for a decision
                    "crop production": "AGRICULTURAL", "rain fed annual crops": "AGRICULTURAL",
                    "rain fed perennial crops": "AGRICULTURAL", "natural forest": "FOREST"}
# g2p_land_information.means_of_acquisition (free text in farmer profile)
MEANS_OF_ACQUISITION = {"inheritance": "MOA_INHERITANCE", "inherited": "MOA_INHERITANCE",
                        "donation": "MOA_DONATION_GIFT", "gift": "MOA_DONATION_GIFT", "donation_gift": "MOA_DONATION_GIFT", "donation_or_gift": "MOA_DONATION_GIFT",
                        "expropriation": "MOA_EXPROPRIATION", "rent": "MOA_RENTING_LEASING",
                        "renting": "MOA_RENTING_LEASING", "lease": "MOA_RENTING_LEASING",
                        "leasing": "MOA_RENTING_LEASING", "renting_leasing": "MOA_RENTING_LEASING", "renting_or_leasing": "MOA_RENTING_LEASING",
                        # Only "reallocation" is Reallocation. "allocation" and Gen1's typed "land redistribution"
                        # have no value in Gen2's list: they are left empty and reported (issue 30), until ATI
                        # says what they mean or Master Data gets a value for them
                        "reallocation": "MOA_REALLOCATION",
                        "divorce": "MOA_DIVORCE_SETTLEMENT", "divorce_settlement": "MOA_DIVORCE_SETTLEMENT"}
SOIL_FERTILITY = {"high": "SF_HIGH", "medium": "SF_MEDIUM", "moderate": "SF_MEDIUM", "average": "SF_MEDIUM",
                  "low": "SF_LOW", "lower": "SF_LOW"}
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
# farmer profile's crop names (g2p_crop.name) the pack spells otherwise, by their key (_key) without what is in
# brackets; the rest match by name, without the Latin name in brackets, or without spaces ("Buck wheat")
CROP_ALIASES = {"tef": "teff", "sweet hot pepper": "pepper", "majoram oregano": "marjoram oregano",
                "brachiaria brizantha cv xaraes descriptors": "brachiaria", "camelina sativa": "camelina",
                "irish potato": "potato", "kororima": "korerima", "speare mint": "spearmint",
                "lemmon grass": "lemongrass", "noug": "nug", "oats": "oat", "tobaco": "tobacco",
                "rose scented geranium": "geranium"}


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
        """farmer profile's crop name -> its code: as written, then without the Latin name in brackets
        ("Bread wheat (Triticum aestivum L.)"), the first of "A/B", a known other spelling (CROP_ALIASES),
        and each of these without spaces ("Buck wheat", "Water melon")."""
        if not name:
            return None
        found = self.crops.get(_key(name)) or self.crops.get(_key("crop " + str(name)))
        if found:
            return found
        short = _key(re.sub(r"\([^)]*\)?", " ", str(name)))
        first = _key(re.split(r"[/,]", str(name))[0])
        compact = {k.replace(" ", ""): code for k, code in self.crops.items()}
        for key in dict.fromkeys(k for k in (short, first, CROP_ALIASES.get(short), CROP_ALIASES.get(first)) if k):
            for candidate in (key, "crop " + key):
                if candidate in self.crops:
                    return self.crops[candidate]
                if candidate.replace(" ", "") in compact:
                    return compact[candidate.replace(" ", "")]
        return None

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
