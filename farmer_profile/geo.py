"""Odoo locations (g2p_region, g2p_zone, g2p_woreda, g2p_kebele) to Master Data units.

Master Data's geography uses Gen 1's own codes as unit IDs (openg2p-data PR 97:
`level_value_id` is the code Gen 1 stores, `pcode_source` is "Gen 1"). So a
location maps one to one: the Gen 1 code is the unit ID, written exactly as Gen 1
has it. Nothing is padded, stripped or translated. A code is used only when
Master Data has a unit with that ID *at that level*; otherwise the location falls
back to the next level up, and the transform reports it. The hierarchy is built
the way core's Master Data client builds it
(openg2p_registry_core.helpers.master_data.get_geo_hierarchy).
"""
import json
from pathlib import Path

LEVELS = ("region", "zone", "woreda", "kebele")


class Geo:
    def __init__(self, pack_root: Path, nodes: dict | None = None):
        """nodes: Master Data's locations (MasterData.nodes); default: the pack's."""
        pack = Path(pack_root) / "ETH-OAN"
        if nodes is not None:
            self.nodes = nodes
            return
        levels = {level["level_id"]: level["level_mnemonic"]
                  for level in json.loads((pack / "levels.json").read_text(encoding="utf-8"))}
        values = json.loads((pack / "values.json").read_text(encoding="utf-8"))
        values = values if isinstance(values, list) else next(v for v in values.values() if isinstance(v, list))
        self.nodes = {v["level_value_id"]: {"level_mnemonic": levels.get(v["level_id"]),
                                            "level_value_mnemonic": v["level_value_mnemonic"],
                                            "level_value_id": v["level_value_id"],
                                            "parent": v.get("parent_level_value_id")} for v in values}

    def pcode(self, level: str, gen1_code) -> str | None:
        """The Master Data unit ID for a Gen 1 location code: the code itself, when Master Data
        has a unit with that ID at this level. None when there is no code or no such unit."""
        if gen1_code is None:
            return None
        code = str(gen1_code).strip()
        node = self.nodes.get(code)
        return code if node and node["level_mnemonic"] == level else None

    def lowest(self, codes: dict) -> tuple[str | None, str | None]:
        """(unit ID, level) of the lowest location Master Data has, kebele first."""
        for level in reversed(LEVELS):
            code = self.pcode(level, codes.get(level))
            if code:
                return code, level
        return None, None

    def hierarchy(self, pcode: str | None) -> dict | None:
        """{"hierarchy": [...]} from the country down to pcode, as core stores it."""
        chain, current, seen = [], pcode, set()
        while current and current not in seen and current in self.nodes:
            seen.add(current)
            node = self.nodes[current]
            chain.append({k: node[k] for k in ("level_mnemonic", "level_value_mnemonic", "level_value_id")})
            current = node["parent"]
        return {"hierarchy": list(reversed(chain))} if chain else None
