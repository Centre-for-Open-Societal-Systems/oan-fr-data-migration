"""The checks verify.py runs. Three kinds:

- Records and values: every record the migration should have written is in
  the registry, and every column holds what the field map says (the expected
  rows are the transform's output for the same source rows).
- Against farmer profile directly, without the transform: names, dates,
  gender, how many lands, crops, phones and members each farmer has, and
  their land area. A bug in the transform shows here even though the values
  check agrees with it.
- The registry on its own: links resolve, one head per household, coded
  values are in their code lists, locations carry a hierarchy, the registry's
  hooks ran, functional ids are there or queued (Farmer IDs and household
  numbers alike), and Fayda IDs are FANs (16
  digits), masked as the registry masks them.

A record is the migration's when migration.migrated_record has it (tracking.mine):
created_by is farmer profile's user who created it.
"""
import collections
import decimal
import json
from datetime import date, datetime

from sqlalchemy import select, text

from . import fieldmap as F
from .tracking import mine
from .codes import COMMODITY_ALIASES, yes_no
from .delta import HIDDEN, REDACTED, REMOVED_REASON
from .transform import (FAN, FARM_INPUT_FIELDS, FIN, MASK, MEMBERSHIP_FIELDS, OTHER_COOPERATIVE_COLUMN, TYPED_LAND_KEBELE,
                        _additional_info, _answer, cooperative_answer, is_farmer, record_id)

PASS, FAIL, WARN = "PASS", "FAIL", "WARN"
# Kept per column; every difference is in differences.csv
EXAMPLES_PER_COLUMN = 1
SKIP_COLUMNS = {"search_text", "record_name"}  # the registry's hooks fill them: checked for presence instead


class Checks:
    def __init__(self):
        self.rows = []

    def add(self, group, check, expected, found, ok=None, detail="", warn_only=False):
        if ok is None:
            ok = expected == found
        result = PASS if ok else (WARN if warn_only else FAIL)
        self.rows.append({"group": group, "check": check, "expected": expected, "found": found,
                          "result": result, "detail": detail})
        return result


def shown(column, value):
    """A value as the reports and differences.csv show it: a person's ID as REDACTED (issue 66)."""
    return REDACTED if column in HIDDEN and value is not None else value


def norm(v):
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float, decimal.Decimal)):
        return round(float(v), 6)
    if isinstance(v, datetime):
        return v.replace(tzinfo=None, microsecond=0).isoformat()
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, (dict, list)):
        return json.dumps(v, sort_keys=True, default=str)
    if hasattr(v, "value"):  # enums
        return v.value
    return str(v).strip()


class Comparison:
    """Expected rows (the transform's) against the registry's, column by column."""

    def __init__(self):
        self.columns = {}  # (register, column) -> {"compared", "differ", "example"}
        self.missing = collections.Counter()
        self.expected = collections.Counter()
        self.differences = []

    def run(self, session, models, result, odoo_of):
        for register, rows in result.tables():
            self._compare(session, getattr(models, f"G2PRegister{register}"), register, rows, odoo_of)
        # a draft farmer's rows are in the farmer intake form, unless the submission was approved in Gen2 (then
        # they are in the register, with the same id)
        for register, rows in result.intake_tables():
            if register == "Submission":
                continue  # compared by the checks on the submission's own columns
            cls = getattr(models, f"G2PIntakeForm{register}")
            self._compare(session, cls, f"{register} (intake)", rows, odoo_of,
                          also=getattr(models, f"G2PRegister{register}"))

    def _compare(self, session, cls, register, rows, odoo_of, also=None):
        if not rows:
            return
        ids = [r["internal_record_id"] for r in rows]
        found = {r.internal_record_id: r for r in session.scalars(select(cls).where(cls.internal_record_id.in_(ids)))}
        if also is not None:
            for r in session.scalars(select(also).where(also.internal_record_id.in_(ids))):
                found.setdefault(r.internal_record_id, r)
        self.expected[register] += len(rows)
        for row in rows:
            target = found.get(row["internal_record_id"])
            if target is None:
                self.missing[register] += 1
                self.differences.append({"register": register, "record_id": row["internal_record_id"],
                                         "odoo_id": odoo_of.get(row["internal_record_id"]), "column": "(record)",
                                         "expected": "present", "found": "missing"})
                continue
            for column, want in row.items():
                if column in SKIP_COLUMNS or (column == "functional_record_id" and want is None):
                    continue
                if not hasattr(target, column):  # an intake-only column, and the submission is in the register now
                    continue
                have = getattr(target, column)
                stat = self.columns.setdefault((register, column), {"compared": 0, "differ": 0, "example": ""})
                stat["compared"] += 1
                if norm(want) != norm(have):
                    stat["differ"] += 1
                    want, have = shown(column, norm(want)), shown(column, norm(have))
                    if not stat["example"]:
                        stat["example"] = f"{row['internal_record_id']}: expected {want!r}, found {have!r}"[:300]
                    self.differences.append({"register": register, "record_id": row["internal_record_id"],
                                             "odoo_id": odoo_of.get(row["internal_record_id"]), "column": column,
                                             "expected": want, "found": have})

    def column_rows(self):
        return [{"register": r, "column": c, **s} for (r, c), s in sorted(self.columns.items())]


class Direct:
    """Farmer profile's raw rows against the registry, without the transform."""

    def __init__(self):
        self.stats = collections.defaultdict(lambda: [0, 0, ""])  # check -> [compared, differ, example]

    def _count(self, check, ok, example):
        s = self.stats[check]
        s[0] += 1
        if not ok:
            s[1] += 1
            s[2] = s[2] or example[:300]

    def run(self, conn, data):
        farmers = data["farmers"]
        fids = {f["id"]: record_id("farmer", f["id"]) for f in farmers}
        run = lambda sql, **p: conn.execute(text(sql), p).mappings().all()  # noqa: E731

        def q(sql, key=None, **p):
            """The rows of a register table, and of its intake form's table for the draft farmers' records not in the
            register (a record approved in Gen2 is in both: the register's counts). Name the table as {t}, and the
            column that identifies a row's owner as key."""
            rows = run(sql.replace("{t}", "g2p_register_"), **p)
            seen = {r[key] for r in rows} if key else set()
            return rows + [r for r in run(sql.replace("{t}", "g2p_intake_form_"), **p) if not key or r[key] not in seen]
        got = {r["internal_record_id"]: r for r in q(
            "SELECT internal_record_id, first_name, middle_name, last_name, gender, birth_date, first_name_amharic, "
            "father_name_amharic, grandfather_name_amharic, first_name_local, middle_name_local, last_name_local, pula_id "
            "FROM {t}farmers WHERE internal_record_id = ANY(:ids)", "internal_record_id", ids=list(fids.values()))}
        mavuno = {}  # the first Mavuno ID of each person
        for r in data["ids"]:
            if r["id_type"] == "Mavuno Farmer ID":
                mavuno.setdefault(r["partner_id"], r["value"])
        lands = {r["farmer"]: r for r in q(
            "SELECT link_internal_record_id AS farmer, count(*) AS n, coalesce(sum(land_size), 0) AS area "
            "FROM {t}lands WHERE link_internal_record_id = ANY(:ids) GROUP BY 1", "farmer", ids=list(fids.values()))}
        crops = {r["farmer"]: r["n"] for r in q(
            "SELECT link_internal_record_id AS farmer, count(*) AS n FROM {t}crops "
            "WHERE link_internal_record_id = ANY(:ids) GROUP BY 1", "farmer", ids=list(fids.values()))}
        livestock = {r["farmer"]: r["n"] for r in q(
            "SELECT link_internal_record_id AS farmer, count(*) AS n FROM {t}livestocks "
            "WHERE link_internal_record_id = ANY(:ids) GROUP BY 1", "farmer", ids=list(fids.values()))}
        src_livestock = collections.Counter(r["partner_id"] for r in data["livestock"])
        # each livestock record and each farmer's farm inputs, by registry id
        own = lambda table, ids: {r["internal_record_id"]: r for r in q(  # noqa: E731
            f"SELECT * FROM {{t}}{table} WHERE internal_record_id = ANY(:ids)", "internal_record_id", ids=list(ids))}
        stock = own("livestocks", (record_id("livestock", r["id"]) for r in data["livestock"]))
        inputs = own("farm_inputs", (record_id("farm_inputs", f["id"]) for f in farmers))
        src_inputs = {r["partner_id"] for r in data["inputs"]}
        memberships = own("membership_details", (record_id("membership", f["id"]) for f in farmers))
        member_rows = own("household_members",
                          (record_id("member", m["id"]) for m in data["memberships"] if m["farmer_id"] in fids))
        phones = collections.defaultdict(set)
        for r in q("SELECT link_internal_record_id AS farmer, phone_number FROM {t}farmer_phones "
                   "WHERE link_internal_record_id = ANY(:ids)", ids=list(fids.values())):
            phones[r["farmer"]].add(_digits(r["phone_number"])[-9:])
        src_lands, src_crops, src_phones = collections.defaultdict(list), collections.Counter(), collections.defaultdict(set)
        for l in data["lands"]:
            src_lands[l["partner_id"]].append(l)
        # the land kebele a farmer typed beside "Other", and their lands as the registry has them
        typed_land = {f["id"]: a for f in farmers
                      if (a := _answer(_additional_info(f["additional_g2p_info"])[0].get(TYPED_LAND_KEBELE, (None, None))[1]))}
        typed_lands = own("lands", (record_id("land", l["id"]) for l in data["lands"] if l["partner_id"] in typed_land)) \
            if typed_land else {}
        for c in data["crops"]:
            src_crops[c["partner_id"]] += 1
        for p in data["phones"]:
            if not p["disabled"] and _ethiopian(p["phone_no"]):
                src_phones[p["partner_id"]].add(_ethiopian(p["phone_no"]))

        for f in farmers:
            rid = fids[f["id"]]
            t = got.get(rid)
            tag = f"Odoo {f['id']}"
            if not is_farmer(f):  # a household member only
                self._count("not a farmer: no Farmer record", t is None, tag)
                continue
            if t is None:
                self._count("farmer is in the registry", False, tag)
                continue
            self._count("farmer is in the registry", True, "")
            for label, a, b in (("first name = given_name", f["given_name"], t["first_name"]),
                                ("middle name = family_name", f["family_name"], t["middle_name"]),
                                ("last name = gf_name_eng", f["gf_name_eng"], t["last_name"]),
                                ("birth date = birthdate", f["birthdate"], t["birth_date"]),
                                ("Amharic first name = first_name_amh", f["first_name_amh"], t["first_name_amharic"]),
                                ("Amharic father's name = family_name_amh", f["family_name_amh"], t["father_name_amharic"]),
                                ("Amharic grandfather's name = gf_name_amh", f["gf_name_amh"], t["grandfather_name_amharic"]),
                                ("own-language first name = first_name_other", f["first_name_other"], t["first_name_local"]),
                                ("own-language father's name = family_name_other", f["family_name_other"],
                                 t["middle_name_local"]),
                                ("own-language grandfather's name = gf_name_other", f["gf_name_other"], t["last_name_local"]),
                                ("Pula ID = Mavuno Farmer ID", mavuno.get(f["id"]), t["pula_id"])):
                column = "pula_id" if label.startswith("Pula ID") else ""
                self._count(label, norm(a) == norm(b), f"{tag}: {shown(column, norm(a))!r} / {shown(column, norm(b))!r}")
            if f["gender"]:
                self._count("gender = gender", str(f["gender"]).upper() == str(t["gender"] or "").upper(),
                            f"{tag}: {f['gender']!r} / {t['gender']!r}")
            mine = lands.get(rid, {"n": 0, "area": 0})
            self._count("number of lands", len(src_lands[f["id"]]) == mine["n"],
                        f"{tag}: {len(src_lands[f['id']])} / {mine['n']}")
            src_area = sum(float(l["total_land_area"] or 0) for l in src_lands[f["id"]])
            self._count("land area (sum of total_land_area)", abs(src_area - float(mine["area"])) < 1e-6,
                        f"{tag}: {src_area} / {mine['area']}")
            for l in src_lands[f["id"]] if f["id"] in typed_land else []:
                r = typed_lands.get(record_id("land", l["id"]))
                if r is not None and "other_land_kebele" in r:  # a registry with the column (farmer-registry #543)
                    expected = None if l["kebele_code"] else typed_land[f["id"]]
                    self._count("land: the kebele typed beside 'Other' on each land without a kebele",
                                r["other_land_kebele"] == expected, f"{tag} land {l['id']}")
            self._count("number of crops", src_crops[f["id"]] == crops.get(rid, 0),
                        f"{tag}: {src_crops[f['id']]} / {crops.get(rid, 0)}")
            self._count("number of livestock records", src_livestock[f["id"]] == livestock.get(rid, 0),
                        f"{tag}: {src_livestock[f['id']]} / {livestock.get(rid, 0)}")
            self._count("every Ethiopian phone number kept", src_phones[f["id"]] <= phones[rid],
                        f"{tag}: missing {sorted(src_phones[f['id']] - phones[rid])}")

        by_id = {f["id"]: f for f in farmers}
        in_registry = {f["id"] for f in farmers if is_farmer(f) and fids[f["id"]] in got}  # loaded, as the farmers above
        for r in data["livestock"]:
            if r["partner_id"] not in in_registry:
                continue
            tag, t = f"Odoo livestock {r['id']}", stock.get(record_id("livestock", r["id"]))
            self._count("livestock record is in the registry", t is not None, tag)
            if t is not None:
                self._count("livestock head count = number_of_livestock", norm(r["number_of_livestock"]) == norm(t["head_count"]),
                            f"{tag}: {r['number_of_livestock']!r} / {t['head_count']!r}")
                self._count("livestock is diseased = is_diseased", yes_no(r["is_diseased"]) == t["is_diseased"],
                            f"{tag}: {r['is_diseased']!r} / {t['is_diseased']!r}")
        for f in farmers:
            if f["id"] not in in_registry:
                continue
            tag, t = f"Odoo {f['id']}", inputs.get(record_id("farm_inputs", f["id"]))
            answered = f["id"] in src_inputs or any(f[c] not in (None, "") for c in FARM_INPUT_FIELDS)
            self._count("farm inputs: a record for a farmer who answered, none for one who did not", answered == (t is not None),
                        f"{tag}: answered {answered} / record {t is not None}")
            if t is not None:
                for label, a, b in (("fertilizer use", yes_no(f["do_you_use_fertilizer"]), t["fertilizer_use"]),
                                    ("pesticide use", yes_no(f["do_you_use_pesticide"]), t["pesticide_use"]),
                                    ("insecticide use", yes_no(f["do_you_use_insecticide"]), t["insecticide_use"]),
                                    ("improved seed use", yes_no(f["do_you_use_improved_seed"]), t["improved_seed_use"]),
                                    ("access to machinery", yes_no(f["access_to_machinery"]), t["access_to_machinery"]),
                                    ("access to finance", yes_no(f["has_finance_access"]), t["access_to_finance"]),
                                    ("amount of fertilizer", f["amount_fertilizer_utilized"], t["amount_fertilizer_utilized"]),
                                    ("amount of pesticide", f["amount_pesticide_utilized"], t["amount_pesticide_utilized"]),
                                    ("amount of insecticide", f["amount_insecticide_utilized"],
                                     t["amount_insecticide_utilized"]),
                                    ("amount of improved seed", f["amount_improved_seed_utilized"],
                                     t["amount_improved_seed_utilized"])):
                    self._count(f"farm inputs: {label}", norm(a) == norm(b), f"{tag}: {norm(a)!r} / {norm(b)!r}")
        for f in farmers:
            if f["id"] not in in_registry:
                continue
            tag, t = f"Odoo {f['id']}", memberships.get(record_id("membership", f["id"]))
            answered = any(f[c] not in (None, "") for c in MEMBERSHIP_FIELDS)
            self._count("membership: a record for a farmer who answered, none for one who did not", answered == (t is not None),
                        f"{tag}: answered {answered} / record {t is not None}")
            if t is not None:
                commodity = f["primary_commodity"]
                commodity = COMMODITY_ALIASES.get(str(commodity).strip().lower(), commodity) if commodity else None
                coop = {w: cooperative_answer(f, w, OTHER_COOPERATIVE_COLUMN[w] in t)
                        for w in ("primary_cooperative", "cooperative_union")}
                typed = [(f"{label} typed beside 'Other'", coop[w][1], t[OTHER_COOPERATIVE_COLUMN[w]])
                         for label, w in (("primary cooperative", "primary_cooperative"), ("cooperative union", "cooperative_union"))
                         if OTHER_COOPERATIVE_COLUMN[w] in t]
                for label, a, b in (("primary cooperative member", yes_no(f["is_member_of_primary_cooperative"]),
                                     t["is_primary_cooperative_member"]),
                                    ("primary cooperative", coop["primary_cooperative"][0], t["primary_cooperative_name"]),
                                    ("cooperative union member", yes_no(f["is_member_of_cooperative_union"]),
                                     t["is_cooperative_union_member"]),
                                    ("cooperative union", coop["cooperative_union"][0], t["cooperative_union_name"]),
                                    *typed,
                                    ("farmer cluster member", yes_no(f["is_member_in_farmer_cluster"]),
                                     t["is_farmer_cluster_member"]),
                                    ("farmer cluster role", f["role_in_farmer_cluster"], t["farmer_cluster_role"]),
                                    ("primary commodity", commodity, t["primary_commodity"])):
                    self._count(f"membership: {label}", norm(a) == norm(b), f"{tag}: {norm(a)!r} / {norm(b)!r}")
        for m in data["memberships"]:
            person, t = by_id.get(m["farmer_id"]), member_rows.get(record_id("member", m["id"]))
            if person is None or t is None:
                continue
            for label, a, b in (("Amharic first name", person["first_name_amh"], t["first_name_amharic"]),
                                ("Amharic father's name", person["family_name_amh"], t["father_name_amharic"]),
                                ("Amharic grandfather's name", person["gf_name_amh"], t["grandfather_name_amharic"]),
                                ("own-language first name", person["first_name_other"], t["first_name_local"]),
                                ("own-language father's name", person["family_name_other"], t["middle_name_local"]),
                                ("own-language grandfather's name", person["gf_name_other"], t["last_name_local"])):
                self._count(f"household member: {label}", norm(a) == norm(b), f"Odoo membership {m['id']}: {norm(a)!r} / {norm(b)!r}")

        members = collections.Counter(record_id("household", m["household_id"]) for m in data["memberships"]
                                      if m["farmer_id"] in fids)
        # a member record a later run set inactive (the person left the household) is no membership any more
        found = {r["hh"]: r["n"] for r in q(
            "SELECT link_internal_record_id AS hh, count(*) AS n FROM {t}household_members "
            "WHERE link_internal_record_id = ANY(:ids) AND record_status_reason IS DISTINCT FROM :removed GROUP BY 1",
            "hh", ids=list(members), removed=REMOVED_REASON)}
        for hh, n in members.items():
            self._count("household members = active memberships", n == found.get(hh, 0), f"{hh}: {n} / {found.get(hh, 0)}")

    def add_to(self, checks):
        for check, (compared, differ, example) in self.stats.items():
            checks.add("Against farmer profile", check, compared, compared - differ, ok=not differ,
                       detail=f"{differ} differ; e.g. {example}" if differ else "")


def _ethiopian(phone):
    """The 9 digits of an Ethiopian number, as 0912345678, 251912345678 or +251912345678 too; None for any other:
    the load leaves it out and reports it (decided 11 Dec 2026)."""
    digits = _digits(phone).removeprefix("251").removeprefix("0")
    return digits if len(digits) == 9 else None


def _digits(s):
    return "".join(ch for ch in str(s or "") if ch.isdigit())


# -- the migration's own tables -----------------------------------------------------------

def progress_checks(engine, models, checks, left_out):
    """left_out: status -> the households not compared."""
    from . import tracking
    failed, changed = left_out["FAILED"], left_out["CHANGED"]
    checks.add("Progress", "no household failed", 0, len(failed),
               detail=("not in the registry: " + ", ".join(failed[:20])) if failed else "")
    checks.add("Progress", "no household changed in farmer profile since the last run", 0, len(changed), warn_only=True,
               detail=("not compared; the next run of migrate.py --all updates them: " + ", ".join(changed[:20]))
               if changed else "")
    conflict = left_out["CONFLICT"]
    checks.add("Progress", "no conflict: changed in farmer profile and edited in the registry", 0, len(conflict),
               warn_only=True, detail=("not compared; see the migration report, sheet Conflicts: " + ", ".join(conflict[:20]))
               if conflict else "")
    edited = left_out["EDITED"]
    checks.add("Progress", "no household edited in the registry since it was migrated", 0, len(edited), warn_only=True,
               detail=("not compared: the registry's values are the ones that count now: " + ", ".join(edited[:20]))
               if edited else "")
    for kind, n in tracking.missing_records(engine, models).items():
        checks.add("Progress", f"every {kind} recorded as migrated is in the registry", 0, n)


def existing_members(engine, models, wanted) -> list:
    """wanted: (household key, member record id): the keys whose member record is in the registry."""
    table, out = models.G2PRegisterHouseholdMember.__tablename__, set()
    with engine.connect() as conn:
        for i in range(0, len(wanted), 10000):
            of = {rid: key for key, rid in wanted[i:i + 10000]}
            # one set inactive (the farmer joined a household since) is not a household of their own any more
            for rid in conn.execute(text(f"SELECT internal_record_id FROM {table} WHERE internal_record_id = ANY(:ids) "
                                         "AND record_status IS DISTINCT FROM 'INACTIVE'"),
                                    {"ids": list(of)}).scalars():
                out.add(of[rid])
    return sorted(out)


# -- the registry on its own --------------------------------------------------------------

_LINKS = [("Farmer", "Household"), ("HouseholdMember", "Household"), ("FarmerPhone", "Farmer"),
          ("Land", "Farmer"), ("Crop", "Farmer"), ("Livestock", "Farmer"), ("FarmInputs", "Farmer"),
          ("MembershipDetails", "Farmer")]


def structure_checks(one, models, checks, mine):
    """Links resolve, one head per household, one primary number per farmer. one(sql): its one value;
    mine(alias): the condition that a row is the migration's."""
    t = lambda reg: getattr(models, f"G2PRegister{reg}").__tablename__
    ti = lambda reg: getattr(models, f"G2PIntakeForm{reg}").__tablename__  # noqa: E731
    for child, parent in _LINKS:
        # a farmer in no household in farmer profile, not marked household head, has none (decided 9 Dec 2026):
        # an empty link is no broken one
        optional = " AND c.link_internal_record_id IS NOT NULL" if (child, parent) == ("Farmer", "Household") else ""
        n = one(f"SELECT count(*) FROM {t(child)} c WHERE {mine('c')}{optional} AND NOT EXISTS "
                f"(SELECT 1 FROM {t(parent)} p WHERE p.internal_record_id = c.link_internal_record_id)")
        # a draft farmer's rows are in the farmer intake form: their parent is in the same form (another
        # submission's, for a household of drafts only: the head's) or already in the register
        n += one(f"SELECT count(*) FROM {ti(child)} c WHERE {mine('c')}{optional} AND NOT EXISTS "
                 f"(SELECT 1 FROM {ti(parent)} p WHERE p.internal_record_id = c.link_internal_record_id) AND NOT EXISTS "
                 f"(SELECT 1 FROM {t(parent)} p WHERE p.internal_record_id = c.link_internal_record_id)")
        checks.add("Registry", f"every {child} links to a {parent}", 0, n)

    # records set inactive (no longer in farmer profile) or archived are no household's head or farmer's number
    live = lambda x: f"coalesce({x}.record_status, '') NOT IN ('INACTIVE', 'ARCHIVED')"  # noqa: E731
    n = one(f"""SELECT count(*) FROM {t('Household')} h WHERE {mine('h')} AND {live('h')} AND
                (SELECT count(*) FROM {t('HouseholdMember')} m
                  WHERE m.link_internal_record_id = h.internal_record_id AND m.is_head AND {live('m')}) <> 1""")
    checks.add("Registry", "every household has exactly one head member", 0, n)

    n = one(f"""SELECT count(*) FROM (SELECT p.link_internal_record_id FROM {t('FarmerPhone')} p WHERE {mine('p')}
                AND {live('p')} GROUP BY 1 HAVING count(*) FILTER (WHERE is_primary) <> 1) x""")
    checks.add("Registry", "every farmer with a phone has exactly one primary number", 0, n)


def registry_checks(conn, models, master, checks):
    t = lambda reg: getattr(models, f"G2PRegister{reg}").__tablename__
    one = lambda sql, **p: conn.execute(text(sql), p).scalar()
    structure_checks(one, models, checks, mine)

    for reg in F.WRITTEN:
        n = one(f"SELECT count(*) FROM {t(reg)} r WHERE {mine('r')} AND (record_name IS NULL OR search_text IS NULL)")
        checks.add("Registry", f"{reg}: records the registry gave a name and search text", 0, n, warn_only=True,
                   detail=f"{n} have none: the registry builds them from fields that are empty here (for a crop, "
                          "its commodity, e.g. one Master Data does not have)" if n else "")
    for reg in ("Farmer", "Household"):
        n = one(f"SELECT count(*) FROM {t(reg)} r WHERE {mine('r')} AND geo_lowest_level_value_id IS NOT NULL "
                f"AND (geo_code_hierarchy_json IS NULL OR geo_code_hierarchy_json->'hierarchy'->-1->>'level_value_id' "
                f"<> geo_lowest_level_value_id)")
        checks.add("Registry", f"{reg}: the location's hierarchy ends at its P-code", 0, n)
        n = one(f"SELECT count(*) FROM {t(reg)} r WHERE {mine('r')} AND geo_lowest_level_value_id IS NULL")
        total = one(f"SELECT count(*) FROM {t(reg)} r WHERE {mine('r')}")
        checks.add("Registry", f"{reg}: records with a location", total, total - n, ok=not n, warn_only=True,
                   detail=f"{n} without one (no P-code for any level: see the migration's issues)" if n else "")
        waiting_alone = f"""(r.functional_record_id LIKE 'TEMP-%%' AND NOT EXISTS (SELECT 1 FROM g2p_functional_id_generation_queue q
                         WHERE q.internal_record_id = r.internal_record_id))"""
        n = one(f"""SELECT count(*) FROM {t(reg)} r WHERE {mine('r')} AND (r.functional_record_id IS NULL
                    OR {waiting_alone})""")
        checks.add("Registry", f"{reg}: a functional id, or one queued", 0, n,
                   detail="run migrate.py --finalize-only to queue them" if n else "")
        n = one(f"""SELECT count(*) FROM {t(reg)} r JOIN g2p_functional_id_generation_queue q
                    ON q.internal_record_id = r.internal_record_id
                    WHERE {mine('r')} AND q.id_allocation_status = 'FAILED'""")
        checks.add("Registry", f"{reg}: functional id allocations that failed", 0, n, warn_only=True)

    # On the registry's values, not the transform's: Gen2's Fayda ID is the FAN, and the FIN has a field of its own
    farmers = t("Farmer")
    n = one(f"SELECT count(*) FROM {farmers} r WHERE {mine('r')} AND r.foundational_id IS NOT NULL "
            f"AND r.foundational_id !~ '{FAN.pattern}'")
    checks.add("Registry", "Farmer: every Fayda ID is a FAN (16 digits)", 0, n,
               detail=f"{n} are not: Gen2 takes the FAN, 16 digits without spaces" if n else "")
    if "fin" in models.G2PRegisterFarmer.__table__.columns:
        n = one(f"SELECT count(*) FROM {farmers} r WHERE {mine('r')} AND r.fin IS NOT NULL AND r.fin !~ '{FIN.pattern}'")
        checks.add("Registry", "Farmer: every FIN is 12 digits", 0, n)
    n = one(f"SELECT count(*) FROM {farmers} r WHERE {mine('r')} AND r.national_id_masked IS DISTINCT FROM "
            "CASE WHEN r.foundational_id IS NOT NULL THEN :mask || right(r.foundational_id, 4) END", mask=MASK)
    checks.add("Registry", "Farmer: national_id_masked is the Fayda ID masked", 0, n)

    _code_checks(conn, models, master, checks)
    _location_checks(conn, models, master, checks)


def _location_checks(conn, models, master, checks):
    """Every location the migration wrote is one Master Data has."""
    for register, column in (("Farmer", "geo_lowest_level_value_id"), ("Household", "geo_lowest_level_value_id"),
                             ("Land", "geo_lowest_level_value_id")):
        table = getattr(models, f"G2PRegister{register}").__tablename__
        bad, total = collections.Counter(), 0
        for value, n in conn.execute(text(f'SELECT "{column}", count(*) FROM {table} r WHERE {mine("r")} '
                                          f'AND "{column}" IS NOT NULL GROUP BY 1')).all():
            total += n
            if value not in master.nodes:
                bad[value] += n
        checks.add("Master Data", f"{register}.{column} is a location in Master Data", total,
                   total - sum(bad.values()), ok=not bad,
                   detail=("not in Master Data: " + ", ".join(f"{v} x{n}" for v, n in bad.most_common(10))) if bad else "")
    # a land's kebele is its kebele's name, as the registry keeps it; the P-code is the land's location
    table = models.G2PRegisterLand.__tablename__
    rows = conn.execute(text(f'SELECT land_kebele, geo_lowest_level_value_id, count(*) FROM {table} r WHERE {mine("r")} '
                             'AND land_kebele IS NOT NULL GROUP BY 1, 2')).all()
    wrong = sum(n for name, code, n in rows if (master.nodes.get(code) or {}).get("level_value_mnemonic") != name)
    total = sum(n for _, _, n in rows)
    checks.add("Master Data", "Land.land_kebele is the name of the land's kebele", total, total - wrong, ok=not wrong)


def _code_checks(conn, models, master, checks):
    """Every coded value the migration wrote is in the column's code list in Master Data."""
    for (register, column), attributes in sorted(master.bindings.items()):
        if register not in F.WRITTEN:
            continue
        cls = getattr(models, f"G2PRegister{register}")
        if column not in cls.__table__.columns:
            continue
        allowed = master.allowed(register, column)
        name = "/".join(sorted(attributes))
        if not allowed:
            checks.add("Master Data", f"{register}.{column} in {name}", "a code list", "none in Master Data",
                       ok=False, warn_only=True, detail="Master Data has no such code list: the column stays empty")
            continue
        bad, total = collections.Counter(), 0
        # grouped as text: json columns have no equality
        for value, n in conn.execute(text(f'SELECT "{column}"::text, count(*) FROM {cls.__tablename__} r '
                                          f'WHERE {mine("r")} AND "{column}" IS NOT NULL GROUP BY 1')).all():
            if str(cls.__table__.columns[column].type).upper() in ("JSON", "JSONB"):
                value = json.loads(value)
            values = value if isinstance(value, list) else [value]
            total += n
            for v in values:
                if v not in allowed:  # JSON null included: the column should be SQL NULL
                    bad[v] += n
        checks.add("Master Data", f"{register}.{column} in {name}", total, total - sum(bad.values()), ok=not bad,
                   detail=("not in Master Data: " + ", ".join(f"{v!r} x{n}" for v, n in bad.most_common(10))) if bad else "")
