"""The health of the migration, in numbers.

The test for a metric: did the migration lose, change or fail to load something?
Every Gen1 record is put in exactly one group (Reconciliation), and the rest says
how the runs went, whether the data arrived, and whether it can be traced.

Counts only. What is stored and shown holds no names, numbers, ids or error
messages; an error is its kind. Farmer profile is only read. In the registry,
only temporary tables are written, and the results (schema migration_report).

A record is the migration's when migration.migrated_record has it, and edited in
Gen2 when the registry's history has a row for it that is not the migration's: the
registry writes one for every approved change. The history the migration brings from
Gen1 (history.py) is in migration.history_version, and is not counted as an edit.
Neither depends on what created_by and last_approved_by hold.
"""
import collections
import contextlib
import dataclasses
import io
import os
from pathlib import Path

import psycopg2
from sqlalchemy import text

from . import fieldmap as F
from . import db, farmer_ids, source, tracking
from . import history as H
from .load import copy_data
from .transform import FARM_INPUT_FIELDS, ID_TYPES, LARGE_PARCEL_HA, NOT_A_FARMER, ADDED_AS_OTHER, record_id

SCHEMA_SQL = Path(__file__).resolve().parents[1] / "deploy" / "migration-report-schema.sql"
GREEN, AMBER, RED, INFO, NOT_CHECKED = "GREEN", "AMBER", "RED", "INFO", "NOT CHECKED"
RECONCILIATION, RUNS, QUALITY, IDS, SPLITS, VERIFY = ("Reconciliation", "Run health", "Quality", "IDs", "Splits", "Verify")
SUMMARY = "Summary"  # numbers to know, for the first sheet: they have no target
FARMERS_IN_REGISTER = "Farmers migrated into the register"
FARMER_DRAFTS = "Farmers migrated as drafts into the farmer intake form"
DRAFTS_WITH_NUMBER = "Drafts that had a Gen1 Farmer ID, not carried over"
NOT_FARMERS = "People who are not farmers: household members only"
HOUSEHOLDS_EMPTY = "Households with no one in them"
HOUSEHOLDS_NO_REGISTRANT = "Households with people in them, none a registrant"
HOUSEHOLDS_NO_HEAD = "Households with no single head in Gen1"
AREAS = (RECONCILIATION, RUNS, QUALITY, IDS)

KINDS = {"farmer": "Farmer", "household": "Household", "member": "HouseholdMember", "phone": "FarmerPhone",
         "land": "Land", "crop": "Crop", "livestock": "Livestock", "farm_inputs": "FarmInputs",
         "membership": "MembershipDetails"}
# How the issues name a record of the kind
_ENTITY = {"farmer": "farmer", "household": "household", "member": "household_member", "phone": "phone",
           "land": "land", "crop": "crop", "livestock": "livestock", "farm_inputs": "farm_inputs",
           "membership": "membership"}
GROUPS = {"loaded": "Loaded", "failed": "Failed",
          "not_added": "Not added",
          "left_out": "Left out",
          "out_of_scope": "Out of scope",
          "removed": "Out of scope since, set inactive",
          "still_active": "Out of scope since, still active",
          "not_reached": "Not reached yet", "unexplained": "Unexplained"}
# Why a record is out of scope: when it belongs to nobody in scope, and when it is ruled out itself.
# Draft, rejected, disabled and archived farmers are in scope: they are migrated. Who is in scope is what
# source.units says, so a change of the migration's rules is a change here too.
# Every person once, as a Farmer or as a household member (Health.people), on the sheet Reconciliation below the table
PEOPLE = ("People: in Gen2 once, as a Farmer or a household member",
          "Farmers (a farmer: yes): Farmer records",
          "Not farmers (a farmer: no or not answered): household members only",
          "Farmer records of people who are not farmers")
# Gen1's "Are you a farmer?" not answered yes (transform.is_farmer: only yes is a farmer), on res_partner p
NOT_FARMER = "lower(btrim(coalesce(p.is_farmer, ''))) <> 'yes'"
NOT_A_FARMER_WHY = "Not a farmer in Gen1: a household member only"
# Gen2 keeps a land, crop, livestock, farm input or membership answer on a Farmer record; the load skips those of a
# person who is not a farmer (and says so in the issues), so they are not expected in Gen2
NOT_A_FARMER_KEPT_ON_FARMER = ("CASE WHEN " + NOT_FARMER + " THEN 'Not a farmer in Gen1: Gen2 keeps it on a Farmer "
                               "record, and the person is a household member only' END")
# A record whose person the migration does not read (not a registrant): archived people are read (loaded ARCHIVED)
NOT_IN_SCOPE = "Its person is not a registrant in Gen1"
NO_HEAD = "The household has no one head in Gen1: not migrated"
_OUT_OF_SCOPE = {"farmer": (NOT_IN_SCOPE, ""),
                 "household": ("No active farmer is in it", ""),
                 "member": ("No active farmer is in the household", "The membership has ended in Gen1"),
                 "phone": (NOT_IN_SCOPE, "The number is disabled in Gen1"),
                 "land": (NOT_IN_SCOPE, ""),
                 "crop": (NOT_IN_SCOPE, ""),
                 "livestock": (NOT_IN_SCOPE, ""),
                 "farm_inputs": (NOT_IN_SCOPE, ""),
                 "membership": (NOT_IN_SCOPE, "")}
# What verification.structure_checks asks for, as what is wrong when it is not so
RULES = {"every Farmer links to a Household": "Farmers without their household",
         "every HouseholdMember links to a Household": "Members without their household",
         "every FarmerPhone links to a Farmer": "Phones without their farmer",
         "every Land links to a Farmer": "Lands without their farmer",
         "every Crop links to a Farmer": "Crops without their farmer",
         "every Livestock links to a Farmer": "Livestock without their farmer",
         "every FarmInputs links to a Farmer": "Farm inputs without their farmer",
         "every MembershipDetails links to a Farmer": "Membership details without their farmer",
         "every household has exactly one head member": "Households without exactly one head",
         "every farmer with a phone has exactly one primary number": "Farmers with phones, and not exactly one primary"}
MADE = "Made for lone farmers"
NO_LEGACY_ID = "Records without their Gen1 row id"
# Gen1's record history in Gen2 (history.py): (metric, its target). A blocking check each; all of them are
# NOT CHECKED until history.py has run, since the history comes after the load.
HISTORY_ARCHIVED = (("Gen1 changes archived", "g2p_change_log", "gen1_change_log"),
                    ("Gen1 change lines archived", "g2p_change_log_line", "gen1_change_log_line"))
HISTORY_REQUESTS = "Gen1 update requests archived"
HISTORY_ZERO = ("Archived change lines nobody used", "Archived changes linked to a record that is not migrated",
                "Records with no history", "History versions missing in Gen2", "Newest history version is not the record")
HISTORY_VERSIONS = "History versions written"
FAN_SHAPE, FIN_SHAPE = "^[0-9]{16}$", "^[0-9]{12}$"  # Gen2 accepts only these
# Photos and documents (gen1-photos-to-garage, minio-to-garage): counted here, in Gen1 and in Gen2
PHOTOS = "Gen1 photos that are in Gen2"
PHOTOS_BY_DECISION = "Gen1 photos not carried: only the original is archived"
DOCUMENTS = "Gen1 documents that are in Gen2"
DOCUMENTS_NOT_IMAGES = "Gen1 documents left in Gen1: not an image"
IMAGE = "lower(coalesce(f.mimetype, '')) LIKE 'image/%'"
# The many-valued answers Gen1 keeps in a link table, as (model, field) -> (table, the column holding the record's id):
# the way transform.py's source reads them. A record counts once, whatever the number of values.
LINKED = {("res.partner", "hh_income_type"): ("g2p_hh_income_res_partner_rel", "res_partner_id"),
          ("res.partner", "crop_water_sources"): ("crop_water", "crop_water_source_rel"),
          ("res.partner", "livestock_water_sources"): ("livestock_water", "livestock_water_source_rel"),
          ("res.partner", "type_of_machinery"): ("g2p_machinery_res_partner_rel", "res_partner_id"),
          ("res.partner", "finance_accesses"): ("g2p_finance_access_res_partner_rel", "res_partner_id"),
          ("g2p.crop.information", "illness_type"): ("g2p_crop_information_g2p_illness_type_rel",
                                                     "g2p_crop_information_id"),
          ("g2p.livestock.information", "illness_type"): ("g2p_illness_type_g2p_livestock_information_rel",
                                                          "g2p_livestock_information_id")}
# The farmer's columns that make a MembershipDetails record (the three lists are columns holding a list item's id)
MEMBERSHIP_COLUMNS = ("is_member_of_primary_cooperative", "primary_cooperatives", "is_member_of_cooperative_union",
                      "cooperative_unions", "is_member_in_farmer_cluster", "role_in_farmer_cluster", "primary_commodity")
# The lists of a FarmInputs record's many-valued answers (its own answers: transform.FARM_INPUT_FIELDS)
FARM_INPUT_LISTS = (("crop_water", "crop_water_source_rel"), ("livestock_water", "livestock_water_source_rel"),
                    ("g2p_machinery_res_partner_rel", "res_partner_id"),
                    ("g2p_finance_access_res_partner_rel", "res_partner_id"))


def _filled(name, data_type):
    """Gen1's records with an answer in this column. A yes/no stored as a real boolean counts when it is false too:
    an answer of "no" is an answer."""
    from .inventory import _count_expr
    if data_type == "boolean":
        return f'count(x."{name}")'
    return _count_expr(name, data_type)


@dataclasses.dataclass
class Measure:
    area: str
    metric: str
    count: int | None = None
    total: int | None = None
    result: str = INFO
    target: str = ""
    record_type: str = ""
    split_by: str = ""
    split_value: str = ""
    blocking: bool = False


def worst(measures) -> str:
    """RED if a blocking one is; else AMBER if any is not as it should be, or not checked yet."""
    if any(m.blocking and m.result == RED for m in measures):
        return RED
    return AMBER if any(m.result in (RED, AMBER, NOT_CHECKED) for m in measures) else GREEN


class NotMeasurable(Exception):
    pass


# -- storing ------------------------------------------------------------------------------

def exists(engine) -> bool:
    with engine.connect() as conn:
        return all(conn.exec_driver_sql(f"SELECT to_regclass('migration_report.{t}')").scalar()
                   for t in ("snapshot", "measure"))


def ensure(engine):
    if exists(engine):
        return
    raw = engine.raw_connection()
    try:
        raw.cursor().execute(SCHEMA_SQL.read_text(encoding="utf-8"))
        raw.commit()
    except psycopg2.errors.InsufficientPrivilege as exc:
        raw.rollback()
        raise NotMeasurable(f"the report's tables are missing and this user may not create them: have a DBA run "
                            f"{SCHEMA_SQL.name}") from exc
    finally:
        raw.close()


_COLUMNS = [f.name for f in dataclasses.fields(Measure)]


def save(engine, taken_by, run_id, measures, overall) -> int:
    ensure(engine)
    raw = engine.raw_connection()
    try:
        cur = raw.cursor()
        cur.execute("INSERT INTO migration_report.snapshot (taken_by, run_id, overall) VALUES (%s, %s, %s) "
                    "RETURNING snapshot_id", (taken_by, run_id, overall))
        snapshot = cur.fetchone()[0]
        rows = [(snapshot, *(getattr(m, c) for c in _COLUMNS)) for m in measures]
        cur.copy_expert(f"COPY migration_report.measure (snapshot_id, {', '.join(_COLUMNS)}) FROM STDIN",
                        io.StringIO(copy_data(rows)))
        raw.commit()
        return snapshot
    except Exception:
        with contextlib.suppress(Exception):
            raw.rollback()
        raise
    finally:
        raw.close()


def history(engine, limit=10) -> list[tuple[dict, dict]]:
    """The latest snapshots, oldest first: (snapshot, (area, metric, record_type) -> its count, total, result)."""
    with engine.connect() as conn:
        taken = [dict(r) for r in conn.exec_driver_sql(
            "SELECT snapshot_id, taken_at, taken_by, run_id, overall FROM migration_report.snapshot "
            "WHERE taken_by <> 'verify' ORDER BY snapshot_id DESC LIMIT %s", (limit,)).mappings()]
        out = []
        for s in reversed(taken):
            out.append((s, {(r[0], r[1], r[2]): tuple(r[3:]) for r in conn.exec_driver_sql(
                "SELECT area, metric, record_type, count, total, result FROM migration_report.measure "
                "WHERE snapshot_id = %s AND split_by = ''", (s["snapshot_id"],))}))
        return out


def save_verify(engine, rows, everything):
    """verify.py's checks, for the health report: what was compared and what agreed. Their
    details hold ids and values and are not kept."""
    if not everything:
        return
    measures = {}
    for c in rows:
        number = lambda v: v if isinstance(v, int) and not isinstance(v, bool) else None  # noqa: E731
        measures[c["check"]] = Measure(VERIFY, c["check"], number(c["found"]), number(c["expected"]),
                                       {"PASS": GREEN, "FAIL": RED, "WARN": AMBER}[c["result"]], record_type=c["group"])
    run = None
    with engine.connect() as conn:
        if conn.exec_driver_sql("SELECT to_regclass('migration.run')").scalar():
            run = conn.exec_driver_sql("SELECT run_id FROM migration.run WHERE mode <> 'finalize' "
                                       "ORDER BY started_at DESC LIMIT 1").scalar()
    result = collections.Counter(c["result"] for c in rows)
    save(engine, "verify", run, list(measures.values()), RED if result["FAIL"] else AMBER if result["WARN"] else GREEN)


# -- measuring ----------------------------------------------------------------------------

class Health:
    """One measurement. connection: psycopg2, on the registry; conn: on farmer profile."""

    def __init__(self, raw, conn, models, log, status=None):
        """status: of the run that is measuring itself, which is still marked RUNNING."""
        self.raw, self.conn, self.models, self.log, self.status = raw, conn, models, log, status
        self.cur = raw.cursor()
        self.measures = []
        # What the registry holds of each kind: its register, and the farmer intake form's rows that are not in
        # it yet (a draft farmer's), as temporary views made when the measuring starts (make_views)
        self.tables = {k: f"h_rows_{k}" for k in KINDS}
        self.history = {k: getattr(models, f"G2PRegisterHistory{r}").__tablename__ for k, r in KINDS.items()}

    def add(self, *args, **kw):
        self.measures.append(Measure(*args, **kw))

    def rows(self, sql, params=None):
        self.cur.execute(sql, params)
        return self.cur.fetchall()

    def one(self, sql, params=None):
        self.cur.execute(sql, params)
        return self.cur.fetchone()[0]

    def mine(self, alias):
        return f"{alias}.internal_record_id IN (SELECT gen2_id FROM migration.migrated_record)"

    def edited(self, kind, alias):
        return tracking.edited_sql(self.history[kind], alias)

    def zero(self, area, metric, count, total=None, blocking=False, bad=None, **kw):
        """A metric that should be 0."""
        self.add(area, metric, count, total, GREEN if not count else (bad or (RED if blocking else AMBER)),
                 target="0", blocking=blocking, **kw)

    def all_of(self, area, metric, count, total, blocking=False, **kw):
        """A metric that should be all of the total."""
        self.add(area, metric, count, total, GREEN if count == total else (RED if blocking else AMBER),
                 target="100%", blocking=blocking, **kw)

    def make_views(self):
        """h_rows_<kind>: the register's rows and, after them, the intake form's rows the register does not have
        (not approved yet), with in_intake telling them apart. Only the columns both tables have."""
        for kind, mnemonic in KINDS.items():
            register = getattr(self.models, f"G2PRegister{mnemonic}").__table__
            intake = getattr(self.models, f"G2PIntakeForm{mnemonic}").__table__
            columns = ", ".join(f'"{c.name}"' for c in register.columns if c.name in intake.columns)
            self.cur.execute(
                f'CREATE OR REPLACE TEMP VIEW {self.tables[kind]} AS SELECT {columns}, false AS in_intake FROM "{register.name}" '
                f'UNION ALL SELECT {columns}, true FROM "{intake.name}" i WHERE NOT EXISTS '
                f'(SELECT 1 FROM "{register.name}" r WHERE r.internal_record_id = i.internal_record_id)')

    def measure(self):
        if not self.one("SELECT to_regclass('migration.household_progress') IS NOT NULL") \
                or not self.one("SELECT EXISTS (SELECT 1 FROM migration.household_progress)"):
            raise NotMeasurable("nothing has been migrated yet (the migration's tables are missing or empty)")
        self.make_views()
        self.copy_gen1()
        self.reconcile()
        self.people()
        self.run_health()
        self.quality()
        self.ids()
        self.numbers_reserved()
        self.summary()
        return self.measures

    # -- Gen1's records, in temporary tables beside the registry's -----------------------

    def copy(self, table, query, params=None, change=None):
        """change: what is written for a row as read."""
        cur = self.conn.cursor(name=f"copy_{table}")
        cur.itersize = 50000
        cur.execute(query, params)
        while rows := cur.fetchmany(50000):
            self.cur.copy_expert(f"COPY {table} FROM STDIN", io.StringIO(copy_data(map(change, rows) if change else rows)))
        cur.close()

    def copy_gen1(self):
        chosen = source.select_farmers(self.conn)
        planned, _ = source.units(self.conn, chosen)
        self.units = {u.key: u for u in planned}
        self.cur.execute("""
            CREATE TEMP TABLE h_farmer_unit (farmer_id bigint, key text) ON COMMIT DROP;
            CREATE TEMP TABLE h_household_unit (household_id bigint, key text) ON COMMIT DROP;
            CREATE TEMP TABLE h_gen1 (kind text, odoo_id bigint, farmer_id bigint, household_id bigint, ruled_out boolean,
              why text, gen2_id text) ON COMMIT DROP;
            CREATE TEMP TABLE h_made (kind text, gen2_id text) ON COMMIT DROP;
            CREATE TEMP TABLE h_person (farmer_id bigint, region text, source text, state text, legacy_number text,
              uid text, fan text, rid text, odk text, mavuno text, psut text, other_ids int) ON COMMIT DROP;
            CREATE TEMP TABLE h_land (odoo_id bigint, land_id text) ON COMMIT DROP;""")
        self.cur.copy_expert("COPY h_farmer_unit FROM STDIN", io.StringIO(copy_data(
            (f, u.key) for u in planned for f in u.farmers)))
        self.cur.copy_expert("COPY h_household_unit FROM STDIN", io.StringIO(copy_data(
            (h, u.key) for u in planned for h in u.households)))
        self.cur.copy_expert("COPY h_made FROM STDIN", io.StringIO(copy_data(
            (kind, record_id(kind, f"solo-{f}")) for u in planned if not u.households for f in u.farmers
            for kind in ("household", "member"))))
        with_id = lambda row: (*row, record_id(row[0], row[1]))  # noqa: E731
        # people in scope only as members of a farmer's household count as farmers too
        people = "(p.is_registrant OR p.id = ANY(%s)) AND NOT p.is_group"
        registrants = set(chosen)
        extra = [f for u in planned for f in u.farmers if f not in registrants]
        # someone who is not a farmer is a household member only (transform.is_farmer): no Farmer record, and
        # their numbers are on their member record
        self.copy("h_gen1", f"SELECT 'farmer', p.id, p.id, NULL, {NOT_FARMER}, CASE WHEN {NOT_FARMER} THEN "
                            f"'{NOT_A_FARMER_WHY}' END FROM res_partner p WHERE {people}", (extra,), with_id)
        no_head = source.headless(self.conn)
        self.copy("h_gen1", f"SELECT 'household', p.id, NULL, p.id, false, CASE WHEN p.id = ANY(%s) THEN '{NO_HEAD}' END "
                            "FROM res_partner p WHERE p.is_group AND (p.is_registrant OR p.id = ANY(%s))",
                  (no_head, [h for u in planned for h in u.households]), with_id)
        self.copy("h_gen1", "SELECT 'member', m.id, m.individual, m.\"group\", coalesce(m.is_ended, false), "
                            f"CASE WHEN m.\"group\" = ANY(%s) AND NOT coalesce(m.is_ended, false) THEN '{NO_HEAD}' END "
                            "FROM g2p_group_membership m WHERE m.\"group\" IS NOT NULL", (no_head,), with_id)
        self.no_head = len(no_head)
        for kind, table, ruled_out, why in (
                ("phone", "g2p_phone_number", f"x.disabled IS NOT NULL OR {NOT_FARMER}",
                 f"CASE WHEN x.disabled IS NULL AND {NOT_FARMER} THEN 'Not a farmer in Gen1: the number is on the "
                 "household member record' END"),
                ("land", "g2p_land_information", NOT_FARMER, NOT_A_FARMER_KEPT_ON_FARMER),
                ("crop", "g2p_crop_information", NOT_FARMER, NOT_A_FARMER_KEPT_ON_FARMER),
                ("livestock", "g2p_livestock_information", NOT_FARMER, NOT_A_FARMER_KEPT_ON_FARMER)):
            self.copy("h_gen1", f"SELECT '{kind}', x.id, x.partner_id, NULL, {ruled_out}, {why} FROM {table} x "
                                f"JOIN res_partner p ON p.id = x.partner_id WHERE {people}", (extra,), with_id)
        # farm inputs: the answers of a person who gave any, kept on the person in Gen1; Gen2 keeps them on a
        # Farmer record, so those of someone who is not a farmer are not migrated
        answered = " OR ".join([f"nullif(trim(p.{c}::text), '') IS NOT NULL" for c in FARM_INPUT_FIELDS] + [
            f"EXISTS (SELECT 1 FROM {t} r WHERE r.{c} = p.id)" for t, c in FARM_INPUT_LISTS])
        self.copy("h_gen1", f"SELECT 'farm_inputs', p.id, p.id, NULL, {NOT_FARMER}, {NOT_A_FARMER_KEPT_ON_FARMER} "
                            "FROM res_partner p "
                            f"WHERE ({people}) AND ({answered})", (extra,), with_id)
        # membership details: the answers of a person who gave any of the seven; Gen2 keeps them on a Farmer record
        answered = " OR ".join(f"nullif(trim(p.{c}::text), '') IS NOT NULL" for c in MEMBERSHIP_COLUMNS)
        self.copy("h_gen1", f"SELECT 'membership', p.id, p.id, NULL, {NOT_FARMER}, {NOT_A_FARMER_KEPT_ON_FARMER} "
                            "FROM res_partner p "
                            f"WHERE ({people}) AND ({answered})", (extra,), with_id)
        first = lambda t: ("(SELECT r.value FROM g2p_reg_id r JOIN g2p_id_type t ON t.id = r.id_type "  # noqa: E731
                           f"WHERE r.partner_id = p.id AND t.name = '{t}' ORDER BY r.id LIMIT 1)")
        self.copy("h_person", f"""
            SELECT p.id, reg.name, src.name, coalesce(p.state, '(none)'), {farmer_ids.trimmed_sql('p.farmer_id')},
                   nullif(regexp_replace({first('UID')}, '\\s+', '', 'g'), ''),
                   nullif(regexp_replace({first('FAN')}, '\\s+', '', 'g'), ''),
                   nullif({first('RID')}, ''), nullif({first('Farmer ODK ACK ID')}, ''),
                   nullif({first('Mavuno Farmer ID')}, ''),
                   (SELECT r.value FROM g2p_reg_id r JOIN g2p_id_type t ON t.id = r.id_type
                     WHERE r.partner_id = p.id AND t.name = 'PSUT' AND length(r.value) BETWEEN 1 AND 100
                     ORDER BY r.id LIMIT 1),
                   (SELECT count(*) FROM g2p_reg_id r JOIN g2p_id_type t ON t.id = r.id_type
                     WHERE r.partner_id = p.id AND t.name NOT IN %s)
              FROM res_partner p LEFT JOIN g2p_region reg ON reg.id = p.region
              LEFT JOIN g2p_import_source src ON src.id = p.rec_import_source WHERE {people}""", (ID_TYPES, extra))
        self.copy("h_land", "SELECT id, land_id FROM g2p_land_information WHERE coalesce(land_id, '') <> ''")
        for t in ("h_farmer_unit", "h_household_unit", "h_gen1", "h_person", "h_land"):
            self.cur.execute(f"ANALYZE {t}")

    # -- where every Gen1 record went -------------------------------------------------------

    def reconcile(self):
        self.cur.execute("""
            CREATE TEMP TABLE h_class (kind text, odoo_id bigint, farmer_id bigint, key text, grp text, why text) ON COMMIT DROP;
            CREATE TEMP TABLE h_owned ON COMMIT DROP AS
              SELECT DISTINCT u.key FROM h_farmer_unit u JOIN migration.migrated_record m
                  ON m.kind = 'farmer' AND m.odoo_id = u.farmer_id
              UNION SELECT u.key FROM h_household_unit u JOIN migration.migrated_record m
                  ON m.kind = 'household' AND m.odoo_id = u.household_id""")
        for kind, table in self.tables.items():
            unit = "h_household_unit h ON h.household_id = g.household_id" if kind in ("household", "member") \
                else "h_farmer_unit h ON h.farmer_id = g.farmer_id"
            named = "g.farmer_id" if kind == "member" else "g.odoo_id"  # a skipped member is named by the person
            none, ruled = _OUT_OF_SCOPE[kind]
            none = f"coalesce(g.why, '{none}')" if kind in ("household", "member") else f"'{none}'"
            self.cur.execute(f"""
                INSERT INTO h_class
                SELECT g.kind, g.odoo_id, g.farmer_id, h.key, CASE
                  WHEN m.odoo_id IS NOT NULL THEN CASE WHEN r.internal_record_id IS NULL THEN 'unexplained'
                    WHEN m.removed_run_id IS NOT NULL THEN 'removed'
                    WHEN g.ruled_out OR h.key IS NULL THEN 'still_active' ELSE 'loaded' END
                  WHEN g.ruled_out OR h.key IS NULL THEN 'out_of_scope'
                  WHEN p.status = 'FAILED' THEN 'failed'
                  WHEN p.status IN ('CHANGED', 'CONFLICT') THEN 'not_added'
                  WHEN p.status IS NULL THEN CASE WHEN o.key IS NULL THEN 'not_reached' ELSE 'not_added' END
                  WHEN EXISTS (SELECT 1 FROM migration.issue i WHERE i.household_key = h.key
                                AND i.severity IN ('skipped', 'dropped') AND i.entity = %s AND i.odoo_id = {named}::text)
                    THEN 'left_out'
                  ELSE 'look' END, CASE WHEN h.key IS NULL THEN {none} ELSE coalesce(g.why, '{ruled}') END
                  FROM h_gen1 g LEFT JOIN {unit}
                  LEFT JOIN migration.migrated_record m ON m.kind = g.kind AND m.odoo_id = g.odoo_id
                  LEFT JOIN {table} r ON r.internal_record_id = m.gen2_id
                  LEFT JOIN migration.household_progress p ON p.household_key = h.key
                  LEFT JOIN h_owned o ON o.key = h.key
                 WHERE g.kind = %s""", (_ENTITY[kind], kind))
        self.look()
        counts = collections.defaultdict(collections.Counter)
        for kind, grp, n in self.rows("SELECT kind, grp, count(*) FROM h_class GROUP BY 1, 2"):
            counts[kind][grp] = n
        for kind in KINDS:
            total, mine = sum(counts[kind].values()), counts[kind]
            self.add(RECONCILIATION, "In Gen1", total, record_type=kind)
            for grp, label in GROUPS.items():
                if grp in ("unexplained", "still_active"):
                    self.zero(RECONCILIATION, label, mine[grp], total, blocking=True, record_type=kind)
                elif grp == "not_reached":
                    self.zero(RECONCILIATION, label, mine[grp], total, record_type=kind)
                else:
                    self.add(RECONCILIATION, label, mine[grp], total, record_type=kind)
            in_scope = total - mine["out_of_scope"] - mine["removed"] - mine["still_active"]
            self.all_of(RECONCILIATION, "Loaded, of what should be", mine["loaded"], in_scope, record_type=kind)
            gone = dict(self.rows("SELECT m.removed_run_id IS NOT NULL, count(*) FROM migration.migrated_record m "
                                  "WHERE m.kind = %s AND NOT EXISTS (SELECT 1 FROM h_gen1 g WHERE g.kind = m.kind "
                                  "AND g.odoo_id = m.odoo_id) GROUP BY 1", (kind,)))
            self.add(RECONCILIATION, "Deleted from Gen1 since, set inactive", gone.get(True, 0), record_type=kind)
            self.zero(RECONCILIATION, "Deleted from Gen1 since, still active", gone.get(False, 0), blocking=True,
                      record_type=kind)
            made = self.one("SELECT count(*) FROM migration.migrated_record WHERE kind = %s", (f"solo_{kind}",))
            self.add(RECONCILIATION, MADE, made, record_type=kind)
        for kind, why, n in self.rows("SELECT kind, why, count(*) FROM h_class WHERE grp = 'out_of_scope' GROUP BY 1, 2 "
                                      "ORDER BY 1, 3 DESC"):
            self.add(RECONCILIATION, "Out of scope, by reason", n, record_type=kind, split_by="Why", split_value=why)
        for by in ("region", "source", "state"):
            for value, loaded, total in self.rows(f"""
                    SELECT coalesce(p.{by}, '(none)'), count(*) FILTER (WHERE c.grp = 'loaded'), count(*)
                      FROM h_class c JOIN h_person p ON p.farmer_id = c.farmer_id
                     WHERE c.kind = 'farmer' AND c.grp <> 'out_of_scope' GROUP BY 1 ORDER BY 3 DESC, 1"""):
                self.add(SPLITS, "Farmers loaded", loaded, total, record_type="farmer",
                         split_by={"region": "Region", "source": "Import source", "state": "Gen1 status"}[by],
                         split_value=value)

    def people(self):
        """Every person in Gen1 is in Gen2 once: a farmer as a Farmer record, someone who is not a
        farmer as a household member only (one in no household is not migrated)."""
        gen1 = dict(self.rows("""
            SELECT g.ruled_out, count(DISTINCT g.odoo_id) FROM h_gen1 g JOIN h_farmer_unit u ON u.farmer_id = g.odoo_id
             WHERE g.kind = 'farmer' GROUP BY 1"""))
        farmers = self.one("SELECT count(*) FROM migration.migrated_record WHERE kind = 'farmer' AND removed_run_id IS NULL")
        # the people who are not farmers with a member record: in a household, or in one of their own
        members = self.one("""
            SELECT count(DISTINCT g.odoo_id) FROM h_gen1 g WHERE g.kind = 'farmer' AND g.ruled_out
               AND EXISTS (SELECT 1 FROM migration.migrated_record m LEFT JOIN h_gen1 s ON s.kind = 'member'
                            AND s.odoo_id = m.odoo_id AND m.kind = 'member'
                            WHERE m.removed_run_id IS NULL AND ((m.kind = 'member' AND s.farmer_id = g.odoo_id)
                               OR (m.kind = 'solo_member' AND m.odoo_id = g.odoo_id)))""")
        # someone who is not a farmer and in no household has nothing to be a member of: not migrated (9 Dec 2026)
        alone = self.one("""
            SELECT count(DISTINCT g.odoo_id) FROM h_gen1 g JOIN h_farmer_unit u ON u.farmer_id = g.odoo_id
             WHERE g.kind = 'farmer' AND g.ruled_out AND NOT EXISTS (SELECT 1 FROM h_household_unit h WHERE h.key = u.key)""")
        n_farmers, n_others = gen1.get(False, 0), gen1.get(True, 0) - alone
        self.all_of(RECONCILIATION, PEOPLE[0], farmers + members, n_farmers + n_others, record_type="person")
        self.all_of(RECONCILIATION, PEOPLE[1], farmers, n_farmers, record_type="person")
        self.all_of(RECONCILIATION, PEOPLE[2], members, n_others, record_type="person")
        t = self.tables["farmer"]
        self.zero(RECONCILIATION, PEOPLE[3],
                  self.one(f"SELECT count(*) FROM {t} r WHERE {self.mine('r')} AND r.is_farmer IS FALSE"),
                  blocking=True, record_type="farmer")

    def look(self):
        """Records of a loaded household that are not in and have no reason: Gen1 has changed
        since (the next run will report the household), or they are unexplained."""
        keys = [k for (k,) in self.rows("SELECT DISTINCT key FROM h_class WHERE grp = 'look'")]
        changed = []
        for i in range(0, len(keys), 500):
            some = [self.units[k] for k in keys[i:i + 500] if k in self.units]
            before = {k: (f, v) for k, f, v in self.rows(
                "SELECT household_key, fingerprint, fingerprint_version FROM migration.household_progress "
                "WHERE household_key = ANY(%s)", ([u.key for u in some],))}
            for unit, data, error in source.read_units(self.conn, some):
                was, version = before.get(unit.key, (None, None))
                if error is not None or (was and version == source.FINGERPRINT_VERSION
                                         and source.changed_parts(was, source.fingerprint(data))):
                    changed.append(unit.key)
        self.cur.execute("UPDATE h_class SET grp = CASE WHEN key = ANY(%s) THEN 'not_added' ELSE 'unexplained' END "
                         "WHERE grp = 'look'", (changed,))

    # -- how the runs went --------------------------------------------------------------------

    def run_health(self):
        run = self.rows("SELECT run_id, status, extract(epoch FROM coalesce(finished_at, clock_timestamp()) - started_at), "
                        "counts FROM migration.run WHERE mode <> 'finalize' ORDER BY started_at DESC LIMIT 1")
        status = self.status or (run[0][1] if run else None)
        self.run_id = run[0][0] if run else None
        done = status in ("COMPLETED", "COMPLETED_WITH_FAILURES", "COMPLETED_WITH_CONFLICTS")
        self.add(RUNS, "Last run completed", int(done), 1, GREEN if done else RED, target="Yes", blocking=True)
        if run:
            seconds = int(run[0][2])
            self.add(RUNS, "Last run: seconds", seconds)
            loaded = self.one("SELECT coalesce(sum(cardinality(farmer_ids)), 0) FROM migration.household_progress "
                              "WHERE last_run_id = %s AND status = 'LOADED'", (self.run_id,))
            self.add(RUNS, "Last run: farmers loaded", int(loaded))
            self.add(RUNS, "Last run: farmers per minute", int(loaded * 60 / seconds) if seconds else None)
        for s, n in self.rows("SELECT status, count(*) FROM migration.run WHERE mode <> 'finalize' GROUP BY 1 ORDER BY 1"):
            if not (s == "RUNNING" and self.status):
                self.add(RUNS, "Runs by how they ended", n, split_by="Status", split_value=s)

        failed = self.one("SELECT count(*) FROM migration.household_progress WHERE status = 'FAILED'")
        self.zero(RUNS, "Households that failed to load", failed, blocking=True, record_type="household")
        for cls, n in self.rows("SELECT coalesce(error_class, '(unknown)'), count(*) FROM migration.household_progress "
                                "WHERE status = 'FAILED' GROUP BY 1 ORDER BY 2 DESC") or [("(none)", 0)]:
            self.add(RUNS, "Failed households by kind of error", n, failed, split_by="Error", split_value=cls)
        for age, n in self.rows("""
                SELECT CASE WHEN d < 1 THEN 'under 1 day' WHEN d < 7 THEN '1 to 7 days' ELSE 'over 7 days' END, count(*)
                  FROM (SELECT household_key, extract(epoch FROM clock_timestamp() - min(first_seen)) / 86400 AS d
                          FROM migration.issue WHERE severity = 'failed' AND status = 'OPEN' GROUP BY 1) x
                 GROUP BY 1 ORDER BY 1""") or [("(none)", 0)]:
            self.add(RUNS, "Failed households by age", n, failed, split_by="Open for", split_value=age)
        taken = self.one("SELECT count(*) FROM migration.household_progress WHERE status = 'FAILED' "
                         "AND error_class = 'UniqueViolation' AND error LIKE %s", ("%functional_record_id%",))
        self.zero(RUNS, "Households left out because a farmer's number is taken", taken, record_type="household")
        changed = self.one("SELECT count(*) FROM migration.household_progress WHERE status = 'CHANGED'")
        self.add(RUNS, "Households not compared with Gen1", changed, None,
                 AMBER if changed else GREEN, target="Reviewed", record_type="household")
        conflicts = self.one("SELECT count(DISTINCT household_key) FROM migration.issue "
                             "WHERE status = 'OPEN' AND severity = 'conflict'")
        self.zero(RUNS, "Conflicts not settled", conflicts, blocking=True, record_type="household")
        for action, metric in (("UPDATED", "Values updated from Gen1 since the first load"),
                               ("OVERWRITTEN", "Values written over edits in Gen2 by a person's decision"),
                               ("ADDED", "Records added to households that were in"),
                               ("KEPT", "Records kept in Gen2 by a person's decision")):
            self.add(RUNS, metric, self.one("SELECT count(*) FROM migration.change WHERE action = %s", (action,)))
        self.numbers("farmer")
        self.numbers("household")
        scores = dict(self.rows("SELECT q.compute_status, count(*) FROM g2p_completion_score_computation_queue q "
                                "JOIN migration.migrated_record m ON m.gen2_id = q.internal_record_id GROUP BY 1"))
        self.add(RUNS, "Completion scores done", scores.get("COMPLETED", 0), sum(scores.values()))
        self.add(RUNS, "Completion scores waiting", scores.get("PENDING", 0) + scores.get("PROCESSING", 0))
        self.zero(RUNS, "Completion scores failed", scores.get("FAILED", 0))

    def numbers(self, kind):
        """Farmer and household numbers: copied from Gen1, generated by Gen2, waiting or failed."""
        kinds = ("farmer",) if kind == "farmer" else ("household", "solo_household")
        got = dict(self.rows(f"""
            SELECT CASE
              WHEN p.legacy_number IS NOT NULL AND r.functional_record_id = p.legacy_number THEN 'copied'
              WHEN coalesce(r.functional_record_id, '') <> '' AND r.functional_record_id NOT LIKE 'TEMP-%%' THEN 'generated'
              WHEN EXISTS (SELECT 1 FROM g2p_functional_id_generation_queue q WHERE q.internal_record_id = r.internal_record_id
                            AND q.id_allocation_status = 'FAILED') THEN 'failed'
              WHEN EXISTS (SELECT 1 FROM g2p_functional_id_generation_queue q
                            WHERE q.internal_record_id = r.internal_record_id) THEN 'waiting'
              -- a farmer without a number in Gen1 is given none: the migration does not ask Gen2 for one
              WHEN m.kind = 'farmer' AND p.legacy_number IS NULL THEN 'none in Gen1'
              ELSE 'not queued' END, count(*)
              FROM migration.migrated_record m JOIN {self.tables[kind]} r ON r.internal_record_id = m.gen2_id
              LEFT JOIN h_person p ON m.kind = 'farmer' AND p.farmer_id = m.odoo_id
             WHERE m.kind = ANY(%s) AND NOT r.in_intake GROUP BY 1""", (list(kinds),)))
        total = sum(got.values())
        name = kind.capitalize()
        if kind == "farmer":
            # a draft farmer in the farmer intake form has no number until its submission is approved in Gen2
            waiting = self.one(f"SELECT count(*) FROM migration.migrated_record m JOIN {self.tables[kind]} r "
                               "ON r.internal_record_id = m.gen2_id WHERE m.kind = 'farmer' AND r.in_intake")
            self.add(RUNS, f"{name} drafts in the farmer intake form (no number until approved)", waiting, None,
                     record_type=kind)
            self.add(RUNS, f"{name} numbers copied from Gen1", got.get("copied", 0), total, record_type=kind)
            self.add(RUNS, f"{name} numbers: none in Gen1, none given", got.get("none in Gen1", 0), total,
                     record_type=kind)
        self.add(RUNS, f"{name} numbers generated by Gen2", got.get("generated", 0), total, record_type=kind)
        self.add(RUNS, f"{name} numbers waiting", got.get("waiting", 0), total, record_type=kind)
        self.zero(RUNS, f"{name} numbers not queued", got.get("not queued", 0), total, record_type=kind)
        self.zero(RUNS, f"{name} numbers failed", got.get("failed", 0), total, record_type=kind)

    # -- did the data arrive --------------------------------------------------------------------

    def quality(self):
        self.verified()
        self.fields()
        self.issues()
        self.structure()
        self.required()
        self.shared()
        self.record_history()
        self.record_files()
        for value, n in self.rows(f"""
                SELECT coalesce(p.state, '(none)') || ' -> ' || CASE WHEN r.in_intake
                       THEN coalesce(s.approval_status, '(none)') || ' (farmer intake form)'
                       ELSE coalesce(r.record_status, '(none)') END, count(*)
                  FROM migration.migrated_record m JOIN {self.tables['farmer']} r ON r.internal_record_id = m.gen2_id
                  -- in the farmer intake form, what counts is the submission's status (a draft PENDING, a rejected
                  -- farmer REJECTED), not its rows'
                  LEFT JOIN public.g2p_intake_form_farmers i ON r.in_intake AND i.internal_record_id = r.internal_record_id
                  LEFT JOIN public.g2p_intake_form_submissions s ON s.submission_id = i.submission_id
                  JOIN h_person p ON p.farmer_id = m.odoo_id WHERE m.kind = 'farmer' GROUP BY 1 ORDER BY 1"""):
            self.add(QUALITY, "Gen1 status to Gen2 status", n, record_type="farmer", split_by="Gen1 -> Gen2",
                     split_value=value)
        for kind, table in self.tables.items():
            n = self.one(f"SELECT count(*) FROM {table} r WHERE {self.mine('r')} AND {self.edited(kind, 'r')}")
            self.add(QUALITY, "Edited in Gen2 since (not compared)", n, record_type=kind)

    def verified(self):
        """What verify.py found, if it ran over everything since the last load."""
        have = None
        if self.one("SELECT to_regclass('migration_report.snapshot') IS NOT NULL") and not self.status:
            have = self.rows("""
                SELECT s.snapshot_id FROM migration_report.snapshot s WHERE s.taken_by = 'verify'
                   AND s.taken_at > (SELECT max(coalesce(finished_at, started_at)) FROM migration.run WHERE mode <> 'finalize')
                 ORDER BY s.snapshot_id DESC LIMIT 1""")
        found = {} if not have else {(r[1], r[0]): r[2:] for r in self.rows(
            "SELECT metric, record_type, count, total, result FROM migration_report.measure WHERE snapshot_id = %s "
            "AND area = %s", (have[0][0], VERIFY))}
        values = found.get(("Values", "every migrated column holds the expected value"))
        if values:
            self.all_of(QUALITY, "Values matching Gen1 (verify)", values[0], values[1], blocking=True)
        else:
            self.add(QUALITY, "Values matching Gen1 (verify)", result=NOT_CHECKED, target="100%", blocking=True)
        codes = [v for (group, _), v in found.items() if group == "Master Data" and v[0] is not None and v[1] is not None]
        if codes:
            self.all_of(QUALITY, "Loaded codes and locations still in Master Data (verify)", sum(c[0] for c in codes),
                        sum(c[1] for c in codes))
        else:
            self.add(QUALITY, "Loaded codes and locations still in Master Data (verify)", result=NOT_CHECKED, target="100%")

    def fields(self):
        """For the fields that go to one column: filled in Gen1, filled in Gen2. Over the loaded
        records that neither side has changed since."""
        # a member record carries its person's details (their Farmer record's, when they are a farmer)
        gen1 = {"farmer": ("res.partner", "res_partner"), "member": ("res.partner", "res_partner"),
                "phone": ("g2p.phone.number", "g2p_phone_number"),
                "land": ("g2p.land.information", "g2p_land_information"),
                "crop": ("g2p.crop.information", "g2p_crop_information"),
                "livestock": ("g2p.livestock.information", "g2p_livestock_information"),
                # a farmer's farm inputs and memberships are columns of the farmer
                "farm_inputs": ("res.partner", "res_partner"), "membership": ("res.partner", "res_partner")}
        # the last two Gen2 fills itself, also where Gen1 has nothing
        skip = {"link_internal_record_id", "created_at", "last_approved_at", "country_code", "functional_record_id",
                "record_status",
                # the migration works these out when Gen1 has no answer (mapping sheet, Farmer tab)
                "has_national_id", "is_farmer", "is_household_head"}
        with self.conn.cursor() as cur:
            cur.execute("SELECT table_name, column_name, data_type FROM information_schema.columns "
                        "WHERE table_schema = 'public' AND table_name = ANY(%s)", ([t for _, t in gen1.values()],))
            have = {(t, c): d for t, c, d in cur.fetchall()}
        for kind, (model, table) in gen1.items():
            register = KINDS[kind]
            columns = getattr(self.models, f"G2PRegister{register}").__table__.columns
            pairs = []
            for (m, name), entry in F.SOURCE.items():
                mine = [t.split(".")[1] for t in entry["targets"] if t.startswith(register + ".")]
                if m != model or entry["status"] != F.MIGRATED or not mine \
                        or ((table, name) not in have and (m, name) not in LINKED):
                    continue
                column = mine[0]
                if column in skip or column not in columns or len(F.sources_of(register, column)) > 1:
                    continue
                pairs.append((name, column))
            if not pairs:
                continue
            totals = collections.Counter()
            # a member is counted by its person: the membership's, or the person a lone household is for
            person = "coalesce(g.farmer_id, m.odoo_id)" if kind == "member" else "m.odoo_id"
            rows = self.rows(f"""
                SELECT {person}, m.gen2_id FROM migration.migrated_record m
                  LEFT JOIN h_gen1 g ON m.kind = 'member' AND g.kind = 'member' AND g.odoo_id = m.odoo_id
                  JOIN {self.tables[kind]} r ON r.internal_record_id = m.gen2_id AND NOT {self.edited(kind, 'r')}
                  JOIN migration.household_progress p ON p.household_key = m.household_key AND p.status = 'LOADED'
                 WHERE m.kind = ANY(%s) AND m.removed_run_id IS NULL""",
                             ([kind, "solo_member"] if kind == "member" else [kind],))
            plain = [name for name, _ in pairs if (table, name) in have]
            linked = [(name, *LINKED[(model, name)]) for name, _ in pairs if (table, name) not in have]
            with self.conn.cursor() as cur:  # Gen1's database, not the registry's
                present = []
                for name, link, owner in linked:
                    cur.execute("SELECT to_regclass(%s) IS NOT NULL", (f'public."{link}"',))
                    if cur.fetchone()[0]:
                        present.append((name, link, owner))
                    else:
                        self.log.warning("Gen1 has no table %s: %s is not counted", link, name)
            linked = present
            counted = {name for name in plain} | {name for name, _, _ in linked}
            pairs = [(name, column) for name, column in pairs if name in counted]
            if not pairs:
                continue
            left = [_filled(name, have[(table, name)]) for name in plain]
            right = [f"count(nullif(nullif(nullif(nullif(btrim(x.\"{c}\"::text), ''), 'null'), '[]'), '{{}}'))" for _, c in pairs]
            for i in range(0, len(rows), 20000):
                some = rows[i:i + 20000]
                with self.conn.cursor() as cur:
                    if plain:
                        cur.execute(f"SELECT {', '.join(left)} FROM {table} x WHERE x.id = ANY(%s)", ([r[0] for r in some],))
                        for name, n in zip(plain, cur.fetchone()):
                            totals[(name, 1)] += n
                    for name, link, owner in linked:  # the records that have at least one value
                        cur.execute(f'SELECT count(DISTINCT r."{owner}") FROM "{link}" r WHERE r."{owner}" = ANY(%s)',
                                    ([r[0] for r in some],))
                        totals[(name, 1)] += cur.fetchone()[0]
                got = self.rows(f"SELECT {', '.join(right)} FROM {self.tables[kind]} x WHERE x.internal_record_id = ANY(%s)",
                                ([r[1] for r in some],))[0]
                for (name, _), n in zip(pairs, got):
                    totals[(name, 2)] += n
            # the reasons of the records counted above only: not of one edited in Gen2, or never loaded,
            # which would hide a value lost elsewhere
            explained = collections.Counter()
            for field, n in self.rows("""
                    SELECT i.field, count(DISTINCT i.odoo_id) FROM migration.issue i
                     WHERE i.severity = 'dropped' AND i.status = 'OPEN' AND i.entity = ANY(%s) AND i.odoo_id = ANY(%s)
                     GROUP BY 1""", ([_ENTITY[kind], "farmer"] if kind == "member" else [_ENTITY[kind]],
                                     [str(r[0]) for r in rows])):
                explained[field] += n
            unexplained = 0
            for name, column in pairs:
                a, b = totals[(name, 1)], totals[(name, 2)]
                reasons = explained[name] + (explained[column] if column != name else 0)
                lost = max(0, a - b - reasons)
                unexplained += lost
                if a or b:
                    self.add(QUALITY, "Values that arrived", b, a, AMBER if lost else INFO, record_type=kind,
                             split_by="Field", split_value=f"{name} -> {column}")
            self.zero(QUALITY, "Values lost without a reason", unexplained, record_type=kind)

    def record_history(self):
        """Gen1's record history, in Gen2, counted here from farmer profile's audit database and from the
        registry: not from what history.py said. Nothing is measured until history.py has run (it comes after
        the load): every check is NOT CHECKED then. Once it has, a check that fails is RED."""
        have = self.one("SELECT to_regclass('migration.history_version') IS NOT NULL "
                        "AND to_regclass('migration.gen1_change_log') IS NOT NULL")
        ran = have and self.one("SELECT EXISTS (SELECT 1 FROM migration.history_version) "
                                "OR EXISTS (SELECT 1 FROM migration.gen1_change_log)")
        audit = self.audit() if ran else None
        archived = [(metric, gen1) for metric, gen1, _ in HISTORY_ARCHIVED]
        if not ran or audit is None:
            for metric, _ in archived:
                self.add(QUALITY, metric, result=NOT_CHECKED, target="100%", blocking=True)
        if not ran:
            self.add(QUALITY, HISTORY_REQUESTS, result=NOT_CHECKED, target="100%", blocking=True)
            for metric in HISTORY_ZERO:
                self.add(QUALITY, metric, result=NOT_CHECKED, target="0", blocking=True)
            for kind in KINDS:
                self.add(QUALITY, HISTORY_VERSIONS, 0, record_type=kind)
            self.log.warning("history.py has not run: the record history is not checked")
            return
        try:
            if audit is not None:
                for (metric, gen1), (_, _, mine) in zip(archived, HISTORY_ARCHIVED):
                    self.all_of(QUALITY, metric, self.one(f"SELECT count(*) FROM migration.{mine}"),
                                H.one(audit, f"SELECT count(*) FROM {gen1}"), blocking=True)
        finally:
            if audit is not None:
                audit.close()
        in_gen1 = H.one(self.conn, "SELECT count(*) FROM res_partner_change_request") \
            if H.table_exists(self.conn, "public", "res_partner_change_request") else 0
        self.all_of(QUALITY, HISTORY_REQUESTS, self.one("SELECT count(*) FROM migration.gen1_change_request"), in_gen1,
                    blocking=True)
        try:
            problems, counts = H.check(self.raw, H.registers(self.raw))
        except H.SetupError as exc:
            self.log.warning("%s: the record history is not checked", exc)
            for metric in HISTORY_ZERO[2:]:
                self.add(QUALITY, metric, result=NOT_CHECKED, target="0", blocking=True)
            problems, counts = None, {}
        # every line of a loaded household's archived changes was made something of (history.check's own list is cut
        # at 1000, which is not a count)
        self.zero(QUALITY, HISTORY_ZERO[0], self.one("""
            SELECT count(DISTINCT ln.gen1_line_id) FROM migration.gen1_change_log_line ln
              JOIN migration.gen1_change_log lg ON lg.gen1_log_id = ln.gen1_log_id
              JOIN migration.migrated_record m ON m.gen2_id = lg.gen2_id
              JOIN migration.household_progress p ON p.household_key = m.household_key AND p.status = 'LOADED'
             WHERE lg.status = 'linked' AND ln.used IS NULL"""), blocking=True)
        self.zero(QUALITY, HISTORY_ZERO[1], self.one("""
            SELECT count(*) FROM migration.gen1_change_log c WHERE c.status = 'linked' AND NOT EXISTS
              (SELECT 1 FROM migration.migrated_record m WHERE m.gen2_id = c.gen2_id)"""), blocking=True)
        kind_of = {r: k for k, r in KINDS.items()}
        by = collections.Counter()
        for part, what, _, detail in problems or ():
            if part != "version":
                continue
            metric = HISTORY_ZERO[2] if detail.startswith("no history") else HISTORY_ZERO[3] \
                if detail == "history_row_missing" else HISTORY_ZERO[4]
            by[(metric, what)] += 1
        for metric in HISTORY_ZERO[2:] if problems is not None else ():
            self.zero(QUALITY, metric, sum(n for (m, _), n in by.items() if m == metric), blocking=True)
            for (m, register), n in sorted(by.items()):
                if m == metric:
                    self.add(QUALITY, metric, n, record_type=kind_of[register], split_by="Register", split_value=register)
        for register, kind in ((r, k) for k, r in KINDS.items()):
            # not counted when the registry's history tables could not be read
            self.add(QUALITY, HISTORY_VERSIONS, counts.get(f"versions {register}", None if problems is None else 0),
                     record_type=kind)

    def audit(self):
        """A connection to farmer profile's audit database, or None (and why, in the log)."""
        if not os.environ.get("AUDIT_DSN"):
            self.log.warning("AUDIT_DSN is not set: Gen1's change log is not counted")
            return None
        try:
            conn = db.connect(os.environ["AUDIT_DSN"])
            conn.set_session(readonly=True)
            H.require_audit(conn)
            return conn
        except (psycopg2.Error, H.SetupError) as exc:
            self.log.warning("the audit database cannot be read (%s): Gen1's change log is not counted", type(exc).__name__)
            return None

    def issues(self):
        """What the migration left out or moved, by its reason: the reasons are its own words, and
        those that hold a value are cut before it."""
        for entity, field, n in self.rows(
                "SELECT entity, field, count(*) FROM migration.issue WHERE status = 'OPEN' AND severity = 'dropped' "
                "AND reason LIKE 'not in Master Data%%' GROUP BY 1, 2 ORDER BY 3 DESC") or [("", "(none)", 0)]:
            self.add(QUALITY, "Left empty: not in Master Data", n, record_type=entity, split_by="Field", split_value=field)
        for entity, field, n in self.rows(
                "SELECT entity, field, count(*) FROM migration.issue WHERE status = 'OPEN' AND severity = 'dropped' "
                "AND reason = 'no registry code for this value' GROUP BY 1, 2 ORDER BY 3 DESC") or [("", "(none)", 0)]:
            self.add(QUALITY, "Left empty: no Gen2 code for the value", n, record_type=entity, split_by="Field", split_value=field)
        # one measure over all of them, and how many of each field: the values to add to Master Data. Added as
        # Other on purpose, so it has no target and does not lower the result
        other = self.rows("SELECT entity, field, count(*) FROM migration.issue WHERE status = 'OPEN' AND reason LIKE %s "
                          "GROUP BY 1, 2 ORDER BY 3 DESC", (ADDED_AS_OTHER + "%",))
        metric = "Added as Other: Gen2 has no code for the value"
        self.add(QUALITY, metric, sum(n for _, _, n in other))
        for entity, field, n in other:
            self.add(QUALITY, metric, n, record_type=entity, split_by="Field", split_value=field)
        # the free-text answers of additional_g2p_info (what an enumerator typed beside "Other") that have no
        # place in Gen2, by question: left out, and reported
        typed = self.rows("SELECT field, count(*) FROM migration.issue WHERE status = 'OPEN' AND severity = 'dropped' "
                          "AND entity = 'farmer' AND (field = 'additional_g2p_info' OR field LIKE %s) "
                          "GROUP BY 1 ORDER BY 2 DESC, 1", ("additional_g2p_info.%",))
        metric = "Typed answers left out: Gen2 has no place for them"
        self.zero(QUALITY, metric, sum(n for _, n in typed))
        for field, n in typed:
            self.add(QUALITY, metric, n, record_type="farmer", split_by="Question",
                     split_value=field.split(".", 1)[1] if "." in field else "(the whole answer: not readable)")
        # a cooperative or union name typed beside a list answer that is not "Other": the pick is the name, on purpose
        self.add(QUALITY, "Typed cooperative or union names left out on purpose", self.one(
            "SELECT count(*) FROM migration.issue WHERE status = 'OPEN' AND severity = 'dropped' "
            "AND entity = 'membership' AND field LIKE %s", ("additional_g2p_info.%",)), record_type="membership")
        count = lambda where, *p: self.one(  # noqa: E731
            "SELECT count(*) FROM migration.issue WHERE status = 'OPEN' AND " + where, p or None)
        for metric, where in (
                ("Locations placed at a higher level", "field = 'location' AND severity = 'check'"),
                ("Locations left empty", "field IN ('location', 'land_kebele') AND severity = 'dropped'")):
            for entity in ("farmer", "household", *(("land",) if "empty" in metric else ())):
                self.add(QUALITY, metric, count(where + " AND entity = %s", entity), record_type=entity)
        for metric, where, params in (
                ("Phone numbers left out: not readable", "entity = 'phone' AND reason LIKE %s", ("not a readable%",)),
                ("Phone numbers merged: the farmer has it already", "entity = 'phone' AND reason LIKE %s", ("the farmer has%",)),
                ("Map shapes left out", "field = 'polygon_data' AND severity = 'dropped'", ()),
                ("Lands and crops left out: not a farmer", "entity IN ('land', 'crop') AND severity = 'skipped' "
                 "AND reason = %s", (NOT_A_FARMER,)),
                (f"Lands over {LARGE_PARCEL_HA} ha, kept as they are", "field = 'total_land_area' AND severity = 'check'", ())):
            self.add(QUALITY, metric, count(where, *params))

    def structure(self):
        from . import verification as V
        checks = V.Checks()
        V.structure_checks(self.one, self.models, checks, self.mine)
        for c in checks.rows:
            self.zero(QUALITY, RULES[c["check"]], c["found"], blocking=True)
        # the Gen1 row each record came from (legacy_id); a household made for a lone farmer has no Gen1 row
        for kind, mnemonic in (("farmer", "Farmer"), ("household", "Household")):
            if "legacy_id" not in getattr(self.models, f"G2PRegister{mnemonic}").__table__.columns:
                continue  # a registry that has no such column yet
            n = self.one(f"SELECT count(*) FROM {self.tables[kind]} r WHERE {self.mine('r')} "
                         "AND nullif(btrim(r.legacy_id), '') IS NULL AND NOT EXISTS (SELECT 1 FROM migration.migrated_record m "
                         "WHERE m.gen2_id = r.internal_record_id AND m.kind = 'solo_household')")
            self.zero(QUALITY, NO_LEGACY_ID, n, blocking=True, record_type=kind)

    def required(self):
        """Gen2's required fields (its own form settings) that are empty on migrated records."""
        register_of = dict(self.rows("SELECT register_id, register_mnemonic FROM g2p_register_definitions"))
        kind_of = {r: k for k, r in KINDS.items()}
        seen = set()
        for register_id, column in self.rows("""
                SELECT DISTINCT CASE WHEN w->>'widget-data-path' LIKE '%%.%%' THEN split_part(w->>'widget-data-path', '.', 1)
                            ELSE s.section_register_id END, regexp_replace(w->>'widget-data-path', '^.*[.]', '')
                  FROM g2p_register_sections s, jsonb_path_query(s.section_ui_schema::jsonb, 'strict $.**') w
                 WHERE jsonb_typeof(w) = 'object' AND w->>'widget-required' = 'true' AND w ? 'widget-data-path'"""):
            register = register_of.get(register_id)
            if register not in kind_of or (register, column) in seen:
                continue
            if column not in getattr(self.models, f"G2PRegister{register}").__table__.columns:
                continue
            seen.add((register, column))
            empty, total = self.rows(f"SELECT count(*) FILTER (WHERE nullif(btrim(\"{column}\"::text), '') IS NULL), count(*) "
                                     f"FROM {self.tables[kind_of[register]]} r WHERE {self.mine('r')}")[0]
            self.add(QUALITY, "Required by Gen2's forms, and empty", empty, total, record_type=kind_of[register],
                     split_by="Field", split_value=column)
        if not seen:
            self.add(QUALITY, "Required by Gen2's forms, and empty", 0, split_by="Field", split_value="(none required)")

    def shared(self):
        t = self.tables["farmer"]
        fayda = "nullif(replace({}.foundational_id, ' ', ''), '')"  # the registry's own comparison
        a, b = fayda.format("a"), fayda.format("b")
        live = "record_status <> 'ARCHIVED'"
        with_other = self.one(f"""
            SELECT coalesce(sum(n), 0) FROM (SELECT count(*) AS n FROM {t} a WHERE {self.mine('a')} AND a.{live}
               AND {a} IS NOT NULL GROUP BY {a} HAVING count(*) > 1) x""")
        self.zero(QUALITY, "Farmers sharing a Fayda ID with another migrated farmer", int(with_other), record_type="farmer")
        in_gen2 = self.one(f"""
            SELECT count(*) FROM {t} a WHERE {self.mine('a')} AND a.{live} AND {a} IN
               (SELECT {b} FROM {t} b WHERE NOT {self.mine('b')} AND NOT b.in_intake AND b.{live} AND {b} IS NOT NULL)""")
        self.zero(QUALITY, "Farmers sharing a Fayda ID with a farmer already in Gen2", in_gen2, record_type="farmer")
        for column, name in (("rid", "an RID"), ("odk_farmer_id", "an ODK farmer ID")):
            n = self.one(f"""
                SELECT coalesce(sum(n), 0) FROM (SELECT count(*) AS n FROM {t} a WHERE {self.mine('a')}
                   AND coalesce({column}, '') <> '' GROUP BY {column} HAVING count(*) > 1) x""")
            self.add(QUALITY, f"Farmers sharing {name} with another migrated farmer", int(n), record_type="farmer")

    # -- can every record be traced -------------------------------------------------------------

    def ids(self):
        for kind, table in self.tables.items():
            # what the migration would have made of Gen1's records, and is in Gen2
            n, all_ = self.rows(f"""
                SELECT count(m.gen2_id), count(*) FROM (SELECT gen2_id FROM h_gen1 WHERE kind = %s
                        UNION ALL SELECT gen2_id FROM h_made WHERE kind = %s) g
                  JOIN {table} r ON r.internal_record_id = g.gen2_id
                  LEFT JOIN migration.migrated_record m ON m.gen2_id = g.gen2_id""", (kind, kind))[0]
            self.all_of(IDS, "Migrated records with both IDs saved", n, all_, blocking=True, record_type=kind)
        t = self.tables["farmer"]
        base = (f"FROM migration.migrated_record m JOIN h_person p ON p.farmer_id = m.odoo_id JOIN {t} r "
                "ON r.internal_record_id = m.gen2_id JOIN migration.household_progress h ON h.household_key = m.household_key "
                f"WHERE m.kind = 'farmer' AND h.status = 'LOADED' AND NOT {self.edited('farmer', 'r')}")
        for metric, gen1, same_as, blocking in (
                ("Gen1 Farmer IDs that arrived unchanged", "p.legacy_number", "= r.functional_record_id", True),
                ("RIDs that arrived", "p.rid", "= r.rid", False),
                ("ODK farmer IDs that arrived", "p.odk", "= r.odk_farmer_id", False),
                ("Mavuno Farmer IDs that arrived", "p.mavuno", "= r.pula_id", False),
                ("PSUT IDs that arrived", "p.psut", "= r.psut", True)):
            same = f"{gen1} {same_as}"
            # a draft farmer (in the farmer intake form) does not keep its Farmer ID: it is no part of this count
            only = " AND NOT r.in_intake" if metric == "Gen1 Farmer IDs that arrived unchanged" else ""
            same, all_ = self.rows(f"SELECT count(*) FILTER (WHERE {same}), count({gen1}) {base}{only}")[0]
            self.all_of(IDS, metric, same, all_, blocking=blocking, record_type="farmer")
        self.fayda_ids(base)
        other = self.one(f"SELECT coalesce(sum(p.other_ids), 0) {base}")
        self.add(IDS, "Gen1 IDs not carried: their type has no Gen2 column", int(other), record_type="farmer")
        # a person who is not a farmer has only a household member record: no RID, farmer ODK or Mavuno column
        lost = self.one("SELECT count(*) FROM migration.issue WHERE status = 'OPEN' AND entity = 'household_member' "
                        "AND field = 'reg_ids' AND severity = 'dropped'")
        self.add(IDS, "Gen1 IDs not carried: the person is not a farmer, and their member record has no column for the type",
                 lost, record_type="member")
        shape = f"^{farmer_ids.PREFIX}[0-9]{{{farmer_ids.DIGITS}}}$"
        odd, all_ = self.rows(f"SELECT count(*) FILTER (WHERE p.legacy_number !~ %s), count(p.legacy_number) {base} "
                              "AND NOT r.in_intake",
                              (shape,))[0]
        self.add(IDS, "Gen1 Farmer IDs not FR- and 10 digits, carried over as they are", odd, all_, record_type="farmer")
        same, all_ = self.rows(f"""
            SELECT count(*) FILTER (WHERE l.land_id = r.land_id), count(*) FROM migration.migrated_record m
              JOIN h_land l ON l.odoo_id = m.odoo_id JOIN {self.tables['land']} r ON r.internal_record_id = m.gen2_id
              JOIN migration.household_progress h ON h.household_key = m.household_key
             WHERE m.kind = 'land' AND h.status = 'LOADED' AND NOT {self.edited('land', 'r')}""")[0]
        self.all_of(IDS, "Land IDs that arrived", same, all_, record_type="land")

    def fayda_ids(self, farmers):
        """Gen1's Fayda IDs (FAN) and FINs (UID), for the farmers and for the household members. Gen2 takes a FAN of 16
        digits as the Fayda ID and a FIN of 12 in its own field (the migration's rule, written again here so that this is
        a check): one that is valid must have arrived, and one that is not is left out, which stays red until it is put
        right in Gen1 or signed off. farmers: the FROM and WHERE of the migrated farmers."""
        fan, fin = f"CASE WHEN p.fan ~ '{FAN_SHAPE}' THEN p.fan END", f"CASE WHEN p.uid ~ '{FIN_SHAPE}' THEN p.uid END"
        # a household member carries their person's IDs; a person with no farmer record is a member only
        members = ("FROM migration.migrated_record m LEFT JOIN h_gen1 g ON m.kind = 'member' AND g.kind = 'member' "
                   "AND g.odoo_id = m.odoo_id JOIN h_person p ON p.farmer_id = coalesce(g.farmer_id, m.odoo_id) "
                   f"JOIN {self.tables['member']} r ON r.internal_record_id = m.gen2_id "
                   "JOIN migration.household_progress h ON h.household_key = m.household_key "
                   "WHERE m.kind IN ('member', 'solo_member') AND m.removed_run_id IS NULL AND h.status = 'LOADED' "
                   f"AND NOT {self.edited('member', 'r')}")
        for kind, base in (("farmer", farmers), ("member", members)):
            same, all_ = self.rows(f"SELECT count(*) FILTER (WHERE replace(r.foundational_id, ' ', '') = {fan}), "
                                   f"count({fan}) {base}")[0]
            self.all_of(IDS, "Fayda IDs (FAN) that arrived", same, all_, blocking=True, record_type=kind)
            # a registry from before has no field for the FIN: none is expected there, and they are counted
            if "fin" in getattr(self.models, f"G2PRegister{KINDS[kind]}").__table__.columns:
                (same, all_), no_field = self.rows(f"SELECT count(*) FILTER (WHERE r.fin = {fin}), count({fin}) {base}")[0], 0
            else:
                same, all_, no_field = 0, 0, self.one(f"SELECT count({fin}) {base}")
            self.all_of(IDS, "FINs (UID) that arrived", same, all_, blocking=True, record_type=kind)
            self.add(IDS, "FINs (UID) not carried: Gen2 has no field for them", no_field, record_type=kind)
            bad, held = self.rows(
                f"SELECT count(*) FILTER (WHERE p.uid !~ '{FIN_SHAPE}') + count(*) FILTER (WHERE p.fan !~ '{FAN_SHAPE}'), "
                f"count(p.uid) + count(p.fan) {base}")[0]
            self.zero(IDS, "Gen1 Fayda IDs left out: not 16 digits (FAN) or 12 (FIN)", int(bad), int(held), blocking=True,
                      record_type=kind)

    def migrated(self, kind, ids):
        """Of Gen1's records (Odoo ids), those the migration has in Gen2."""
        found = set()
        for i in range(0, len(ids), 20000):
            found.update(r[0] for r in self.rows(
                "SELECT odoo_id FROM migration.migrated_record WHERE kind = %s AND removed_run_id IS NULL "
                "AND odoo_id = ANY(%s)", (kind, ids[i:i + 20000])))
        return found

    def record_files(self):
        """Gen1's photos and documents against Gen2's, counted here: of the farmers (lands) the migration has,
        how many have a photo (a certificate, a document) in Gen1, and how many have it in Gen2. Not from the
        tools' maps, which only say which are left out on purpose. Gen2 counts only a link to a document row
        that is there. Nothing is measured until the tool has run (it comes after the load): NOT CHECKED then."""
        def ran(table):
            return self.one("SELECT to_regclass('public.g2p_registry_documents') IS NOT NULL "
                            f"AND to_regclass('migration.{table}') IS NOT NULL") \
                and self.one(f"SELECT EXISTS (SELECT 1 FROM migration.{table})")
        if ran("photo_map") and H.table_exists(self.conn, "public", "ir_attachment"):
            self.photos()
        else:
            self.add(QUALITY, PHOTOS, result=NOT_CHECKED, target="100%", blocking=True, record_type="farmer")
            self.add(QUALITY, PHOTOS_BY_DECISION, 0, record_type="farmer")
            self.log.warning("gen1-photos-to-garage has not run (or Gen1 has no ir_attachment): the photos are not checked")
        if ran("document_map") and H.table_exists(self.conn, "public", "storage_file"):
            self.documents()
        else:
            for kind in ("land", "farmer"):
                self.add(QUALITY, DOCUMENTS, result=NOT_CHECKED, target="100%", blocking=True, record_type=kind)
                self.add(QUALITY, DOCUMENTS_NOT_IMAGES, 0, record_type=kind)
            self.log.warning("minio-to-garage has not run (or Gen1 has no storage_file): the documents are not checked")

    def photos(self):
        with self.conn.cursor() as cur:  # a farmer's image_1920 attachment that holds data: no bytes are read
            cur.execute("SELECT DISTINCT a.res_id FROM ir_attachment a WHERE a.res_model = 'res.partner' "
                        "AND a.res_field = 'image_1920' AND (a.store_fname IS NOT NULL OR a.db_datas IS NOT NULL)")
            ids = [r[0] for r in cur.fetchall()]
        expected = got = decided = 0
        for i in range(0, len(ids), 20000):
            e, g, d = self.rows(f"""
                SELECT count(*), count(d.document_id),
                       count(*) FILTER (WHERE d.document_id IS NULL AND pm.status = 'no_gen2_photo')
                  FROM migration.migrated_record m JOIN {self.tables['farmer']} f ON f.internal_record_id = m.gen2_id
                  LEFT JOIN public.g2p_registry_documents d ON d.document_id = f.record_image_document_id
                  LEFT JOIN migration.photo_map pm ON pm.partner_id = m.odoo_id
                 WHERE m.kind = 'farmer' AND m.removed_run_id IS NULL AND m.odoo_id = ANY(%s)""", (ids[i:i + 20000],))[0]
            expected, got, decided = expected + e, got + g, decided + d
        self.all_of(QUALITY, PHOTOS, got, expected - decided, blocking=True, record_type="farmer")
        self.add(QUALITY, PHOTOS_BY_DECISION, decided, record_type="farmer")

    def documents(self):
        """Land certificates (the land's certificate_storage_id) and farmers' documents (their section documents):
        files that are active, not to be deleted, and an image. A file that is not an image stays in Gen1."""
        keep = f"f.active AND NOT coalesce(f.to_delete, false) AND {IMAGE}"
        left = f"f.active AND NOT coalesce(f.to_delete, false) AND NOT ({IMAGE})"
        with self.conn.cursor() as cur:
            cur.execute(f"SELECT l.id, {keep} FROM g2p_land_information l JOIN storage_file f ON f.id = l.land_certificate "
                        f"WHERE f.active AND NOT coalesce(f.to_delete, false)")
            lands = cur.fetchall()
            cur.execute(f"SELECT f.registrant_id, {keep} FROM storage_file f WHERE f.registrant_id IS NOT NULL "
                        "AND f.active AND NOT coalesce(f.to_delete, false)")
            files = cur.fetchall()
        mine = self.migrated("land", [i for i, _ in lands])
        wanted = [i for i, image in lands if image and i in mine]
        got = 0
        for i in range(0, len(wanted), 20000):
            got += self.one(f"""
                SELECT count(*) FROM migration.migrated_record m JOIN {self.tables['land']} l ON l.internal_record_id = m.gen2_id
                  JOIN public.g2p_registry_documents d ON d.document_id = l.certificate_storage_id
                 WHERE m.kind = 'land' AND m.removed_run_id IS NULL AND m.odoo_id = ANY(%s)""", (wanted[i:i + 20000],))
        self.all_of(QUALITY, DOCUMENTS, got, len(wanted), blocking=True, record_type="land")
        self.add(QUALITY, DOCUMENTS_NOT_IMAGES, sum(1 for i, image in lands if not image and i in mine), record_type="land")
        owners = self.migrated("farmer", sorted({i for i, _ in files}))
        wanted = sorted({i for i, image in files if image and i in owners})
        total = sum(1 for i, image in files if image and i in owners)
        got = 0
        for i in range(0, len(wanted), 20000):
            got += self.one(f"""
                SELECT count(*) FROM migration.migrated_record m
                  JOIN public.g2p_register_section_documents sd ON sd.internal_record_id = m.gen2_id
                  JOIN public.g2p_registry_documents d ON d.document_id = sd.document_id
                 WHERE m.kind = 'farmer' AND m.removed_run_id IS NULL AND m.odoo_id = ANY(%s)""", (wanted[i:i + 20000],))
            # a draft farmer's are on its submission in the farmer intake form (until it is approved in Gen2)
            got += self.one("""
                SELECT count(*) FROM migration.migrated_record m
                  JOIN public.g2p_intake_form_farmers f ON f.internal_record_id = m.gen2_id
                  JOIN public.g2p_intake_section_documents sd ON sd.submission_id = f.submission_id
                  JOIN public.g2p_registry_documents d ON d.document_id = sd.document_id
                 WHERE m.kind = 'farmer' AND m.removed_run_id IS NULL AND m.odoo_id = ANY(%s)
                   AND NOT EXISTS (SELECT 1 FROM public.g2p_register_farmers rf WHERE rf.internal_record_id = m.gen2_id)""",
                             (wanted[i:i + 20000],))
        self.all_of(QUALITY, DOCUMENTS, got, total, blocking=True, record_type="farmer")
        self.add(QUALITY, DOCUMENTS_NOT_IMAGES, sum(1 for i, image in files if not image and i in owners), record_type="farmer")

    def summary(self):
        """The migration in a few numbers for someone who reads nothing else: of Gen1's farmers (and households), how
        many are in Gen2 completely, with something left out for a recorded reason, or not at all. Completely: no
        value of the farmer or of their records (phones, lands, crops, livestock, member, farm inputs, membership)
        was left out. A value lost without a reason is not in this count: it is the check 'Values lost without a
        reason' (Quality), which should be 0."""
        self.cur.execute("""
            CREATE TEMP TABLE h_partial ON COMMIT DROP AS
            SELECT DISTINCT g.farmer_id FROM migration.issue i
              JOIN h_gen1 g ON g.kind = CASE i.entity WHEN 'household_member' THEN 'farmer' ELSE i.entity END
                           AND g.odoo_id::text = i.odoo_id
             WHERE i.status = 'OPEN' AND i.severity = 'dropped' AND g.farmer_id IS NOT NULL;
            CREATE TEMP TABLE h_partial_key ON COMMIT DROP AS
            SELECT u.key FROM h_farmer_unit u JOIN h_partial p ON p.farmer_id = u.farmer_id
            UNION SELECT u.key FROM h_household_unit u JOIN migration.issue i ON i.entity = 'household'
                       AND i.odoo_id = u.household_id::text AND i.status = 'OPEN' AND i.severity = 'dropped'""")
        for kind, name, partial in (("farmer", "Farmers", "c.odoo_id IN (SELECT farmer_id FROM h_partial)"),
                                    ("household", "Households", "c.key IN (SELECT key FROM h_partial_key)")):
            groups = {grp: (n, p) for grp, n, p in self.rows(
                f"SELECT c.grp, count(*), count(*) FILTER (WHERE {partial}) FROM h_class c WHERE c.kind = %s GROUP BY 1", (kind,))}
            # what Gen1 has now: not the records out of scope, nor those set inactive since
            universe = sum(n for grp, (n, _) in groups.items() if grp not in ("out_of_scope", "removed", "still_active"))
            loaded, with_reason = groups.get("loaded", (0, 0))
            self.add(SUMMARY, f"{name} in Gen1", universe, record_type=kind)
            self.add(SUMMARY, f"{name} migrated fully", loaded - with_reason, universe, record_type=kind)
            self.add(SUMMARY, f"{name} migrated partially", with_reason, universe, record_type=kind)
            self.add(SUMMARY, f"{name} not migrated", universe - loaded, universe, record_type=kind)
            for grp in ("failed", "not_added", "left_out", "not_reached", "unexplained"):
                if groups.get(grp, (0, 0))[0]:
                    self.add(SUMMARY, f"{name} not migrated", groups[grp][0], universe, record_type=kind,
                             split_by="Why", split_value=GROUPS[grp])
            if kind == "farmer":
                # why: the reasons, by the farmers that have one (a farmer with two values left out for one reason counts once)
                reasons = self.rows("""
                    SELECT i.entity || '.' || i.field || ': ' || split_part(i.reason, ':', 1), count(DISTINCT g.farmer_id)
                      FROM migration.issue i
                      JOIN h_gen1 g ON g.kind = CASE i.entity WHEN 'household_member' THEN 'farmer' ELSE i.entity END
                                   AND g.odoo_id::text = i.odoo_id
                      JOIN h_class c ON c.kind = 'farmer' AND c.odoo_id = g.farmer_id AND c.grp = 'loaded'
                     WHERE i.status = 'OPEN' AND i.severity = 'dropped' AND g.farmer_id IS NOT NULL
                     GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 12""")
                self.add(SUMMARY, "Why farmers are migrated partially", with_reason, record_type=kind)
                for reason, n in reasons:
                    self.add(SUMMARY, "Why farmers are migrated partially", n, with_reason, record_type=kind,
                             split_by="Reason", split_value=reason)
        self.summary_where()

    def summary_where(self):
        """Where the migrated farmers are (the register, or the farmer intake form as drafts), who is not a farmer,
        and the households the migration does not reach: for the Summary sheet."""
        where = dict(self.rows(f"""
            SELECT r.in_intake, count(*) FROM h_class c JOIN migration.migrated_record m
                ON m.kind = 'farmer' AND m.odoo_id = c.odoo_id AND m.removed_run_id IS NULL
              JOIN {self.tables['farmer']} r ON r.internal_record_id = m.gen2_id
             WHERE c.kind = 'farmer' AND c.grp = 'loaded' GROUP BY 1"""))
        in_register, drafts = where.get(False, 0), where.get(True, 0)
        with_number = self.one(f"""
            SELECT count(*) FROM h_class c JOIN migration.migrated_record m
                ON m.kind = 'farmer' AND m.odoo_id = c.odoo_id AND m.removed_run_id IS NULL
              JOIN {self.tables['farmer']} r ON r.internal_record_id = m.gen2_id AND r.in_intake
              JOIN h_person p ON p.farmer_id = c.farmer_id AND p.legacy_number IS NOT NULL
             WHERE c.kind = 'farmer' AND c.grp = 'loaded'""")
        self.add(SUMMARY, FARMERS_IN_REGISTER, in_register, in_register + drafts, record_type="farmer")
        self.add(SUMMARY, FARMER_DRAFTS, drafts, in_register + drafts, record_type="farmer")
        self.add(SUMMARY, DRAFTS_WITH_NUMBER, with_number, drafts, record_type="farmer")
        not_farmers = self.one("SELECT count(*) FROM h_class WHERE kind = 'farmer' AND grp = 'out_of_scope' AND why = %s",
                               (NOT_A_FARMER_WHY,))
        self.add(SUMMARY, NOT_FARMERS, not_farmers, record_type="farmer")
        # households the migration does not reach (it starts from registrants): nobody in them, or nobody a registrant
        with self.conn.cursor() as cur:
            cur.execute("""
                SELECT count(*) FILTER (WHERE people = 0), count(*) FILTER (WHERE people > 0 AND NOT any_registrant)
                  FROM (SELECT g.id, count(p.id) AS people, coalesce(bool_or(p.is_registrant), false) AS any_registrant
                          FROM res_partner g
                          LEFT JOIN g2p_group_membership m ON m."group" = g.id AND NOT coalesce(m.is_ended, false)
                          LEFT JOIN res_partner p ON p.id = m.individual AND NOT p.is_group AND p.active
                         WHERE g.is_group AND g.active GROUP BY g.id) x""")
            empty, no_registrant = cur.fetchone()
        self.conn.rollback()
        self.add(SUMMARY, HOUSEHOLDS_EMPTY, empty, record_type="household")
        self.add(SUMMARY, HOUSEHOLDS_NO_REGISTRANT, no_registrant, record_type="household")
        self.add(SUMMARY, HOUSEHOLDS_NO_HEAD, self.no_head, record_type="household")

    def numbers_reserved(self):
        """Gen1's numbers and Gen2's ID generator (farmer_ids.py): none can be given to someone else."""
        owners = farmer_ids.numbers(farmer_ids.people(self.conn))
        self.cur.execute("CREATE TEMP TABLE h_number (number text, odoo_id bigint) ON COMMIT DROP")
        self.cur.copy_expert("COPY h_number FROM STDIN", io.StringIO(copy_data(
            (n, o) for n, people in owners.items() for o in people)))
        self.cur.execute("ANALYZE h_number")
        metric = "Gen1 numbers not reserved in Gen2's ID generator"
        try:
            pool = farmer_ids.pool_connection()
            try:
                absent = farmer_ids.missing(pool, owners)
            finally:
                pool.close()
            self.zero(IDS, metric, len(absent), len(owners), blocking=True, record_type="farmer")
        except farmer_ids.PoolUnavailable as exc:
            self.log.warning("%s: '%s' is not checked", exc, metric)
            self.add(IDS, metric, None, len(owners), NOT_CHECKED, target="0", blocking=True, record_type="farmer")
        t = self.tables["farmer"]
        waiting = self.one(f"""
            SELECT count(DISTINCT r.internal_record_id) FROM {t} r JOIN g2p_functional_id_generation_queue q
                ON q.internal_record_id = r.internal_record_id
             WHERE {self.mine('r')} AND coalesce(r.functional_record_id, '') <> '' AND r.functional_record_id NOT LIKE 'TEMP-%'
               AND q.id_allocation_status IN ('PENDING', 'PROCESSING')""")
        self.zero(IDS, "Farmers with a number, waiting in Gen2's queue for another", waiting, blocking=True,
                  record_type="farmer")
        # a Gen1 number on a Gen2 farmer who is not the Gen1 person it belongs to
        prefix = len(farmer_ids.PREFIX) + 1
        other = self.one(f"""
            SELECT count(*) FROM {t} r JOIN (SELECT DISTINCT number FROM h_number) n
                ON r.functional_record_id = '{farmer_ids.PREFIX}' || n.number
             WHERE NOT EXISTS (SELECT 1 FROM migration.migrated_record m JOIN h_number o ON o.odoo_id = m.odoo_id
                                WHERE m.kind = 'farmer' AND m.gen2_id = r.internal_record_id
                                  AND o.number = substr(r.functional_record_id, {prefix}))""")
        self.zero(IDS, "Gen1 numbers that another farmer has in Gen2", other, blocking=True, record_type="farmer")
        # the register's, not the intake form's: a submission staff are working on in Gen2 is no farmer yet
        theirs = self.one(f"SELECT count(*) FROM {t} r WHERE NOT {self.mine('r')} AND NOT r.in_intake")
        self.zero(IDS, "Farmers in Gen2 the migration did not load", theirs, bad=RED, record_type="farmer")


def verify_said(engine, run_id):
    """What verify.py concluded, if it ran over everything since the last load: (failed checks, checks), else None."""
    with engine.connect() as conn:
        row = conn.exec_driver_sql("""
            SELECT count(*) FILTER (WHERE m.result = 'RED'), count(*) FROM migration_report.measure m
             WHERE m.snapshot_id = (SELECT max(snapshot_id) FROM migration_report.snapshot WHERE taken_by = 'verify'
               AND taken_at > (SELECT max(coalesce(finished_at, started_at)) FROM migration.run WHERE mode <> 'finalize'))""").first()
    return tuple(row) if row and row[1] else None


def take(engine, source_dsn, models, log, taken_by, status=None) -> dict:
    """Measure, store and return: {"measures", "overall", "run_id", "history"}."""
    ensure(engine)
    conn = db.connect(source_dsn)
    conn.set_session(readonly=True, isolation_level="REPEATABLE READ")
    raw = engine.raw_connection()
    try:
        raw.rollback()
        raw.cursor().execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ")
        health = Health(raw, conn, models, log, status)
        measures = health.measure()
        run_id = health.run_id
    finally:
        with contextlib.suppress(Exception):
            raw.rollback()  # only temporary tables were written
        raw.close()
        conn.close()
    overall = worst(measures)
    save(engine, taken_by, run_id, measures, overall)
    return {"measures": measures, "overall": overall, "run_id": run_id, "history": history(engine),
            "verify": None if status else verify_said(engine, run_id)}
