"""Farmer numbers: Gen1's are kept, and Gen2's ID generator never gives one out again.

A farmer migrated with a Farmer ID keeps it (FR- and 10 digits, transform.py). Gen2 gives
numbers to the others from the pool of its ID generator: a table of numbers made in
advance, AVAILABLE or TAKEN (id_pool_farmer, in the generator's own database, IDGEN_DSN).
The generator makes its numbers at random, so it can make one that is a Gen1 number. So
the number of every Gen1 Farmer ID is marked TAKEN there before farmers are loaded: the
generator then never gives it out. The generator has no call for this, so the table is
written directly.

Only the numbers of Gen1's Farmer IDs are reserved, archived people's included: those are
the numbers a load can make a Gen2 Farmer ID. A person's unique_id alone is not reserved.
Gen1 computes the Farmer ID (FR- + unique_id) only for a person marked as a farmer, so a
person who is not a farmer is migrated without one, and Gen2 gives them a number of its own
(finalize.py). A migrated record keeps its Gen2 number on every later run (delta.py KEEP),
even if Gen1 makes the person a farmer, so their unique_id never becomes a Gen2 Farmer ID
and reserving it would keep nobody from a clash. The one person it could reach is someone
loaded for the first time after being made a farmer in Gen1 (archived as a non-farmer,
then restored): by then they have a Farmer ID, so the next --reserve-ids reserves it, and
check() and the health report flag it if Gen2 has given the number to someone else.

Every person's unique_id is still read, to check the Farmer IDs: one whose number is
another person's unique_id in Gen1 is reported (owners()).

A Farmer ID is carried over as Gen1 has it, spaces around it left out, whatever its shape:
it can be on cards and in other systems. One that is not FR- and 10 digits is reported, not
held back. Its number is reserved when it has 10 digits however it is written (fr-, a space,
no FR-): a Gen2 number with those digits would read as the same Farmer ID.

  check()     Gen1's Farmer IDs that are repeated, someone else's in Gen2, or not FR- + unique_id (read only)
  reserve()   the number of every Gen1 Farmer ID marked TAKEN in the pool
  missing()   of some numbers, those the pool does not have as TAKEN
"""
import collections
import io
import os
import re

import psycopg2

DIGITS = 10
PREFIX = "FR-"
POOL = "id_pool_farmer"
SETTING = "IDGEN_DSN"
_FARMER_ID = re.compile(rf"^{PREFIX}([0-9]{{{DIGITS}}})$")
_NUMBER = re.compile(rf"^[0-9]{{{DIGITS}}}$")
# The number in a Farmer ID written otherwise: fr-0123456789, FR 0123456789, 0123456789
_DIGITS = re.compile(rf"^(?:FR)?[\s_-]*([0-9]{{{DIGITS}}})$", re.IGNORECASE)

# What check() finds wrong with a Gen1 Farmer ID. These hold the load back: resolve them in Gen1 first.
NOT_UNIQUE_ID = f"not {PREFIX} and the person's unique_id"
REPEATED = "another person in Gen1 has the same number"
IN_GEN2 = "another farmer in Gen2 has this Farmer ID"
PROBLEMS = (NOT_UNIQUE_ID, REPEATED, IN_GEN2)
SPACES = " \t\r\n"  # left out around a Farmer ID


def trimmed_sql(column) -> str:
    """The SQL for a Farmer ID as the load carries it over (clean()), NULL when empty."""
    return f"nullif(btrim({column}, E' \\t\\r\\n'), '')"


# What it only reports: carried over as it is
ODD_FORMAT = f"not {PREFIX} and {DIGITS} digits: carried over as it is"
NOTES = (ODD_FORMAT,)
CSV_COLUMNS = ["odoo_id", "farmer_id", "unique_id", "archived", "is_farmer", "problem", "holds_back_the_load"]


class PoolUnavailable(Exception):
    """The ID generator's database is not given, or cannot be read."""


def configured() -> bool:
    return bool(os.environ.get(SETTING, "").strip())


def pool_connection():
    if not configured():
        raise PoolUnavailable(f"{SETTING} is not set: the migration cannot see the ID generator's pool")
    try:
        conn = psycopg2.connect(os.environ[SETTING])
    except psycopg2.Error as exc:
        raise PoolUnavailable(f"the ID generator's database could not be reached: {str(exc).strip()}") from exc
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass(%s)", (POOL,))
        if cur.fetchone()[0] is None:
            conn.close()
            raise PoolUnavailable(f"the ID generator's database has no table {POOL}: is {SETTING} the right database?")
    conn.rollback()
    return conn


# -- Gen1 -------------------------------------------------------------------------------

def people(conn) -> list[dict]:
    """Every person in Gen1 with a number or a Farmer ID, archived ones included."""
    with conn.cursor() as cur:
        cur.execute(f"""
            SELECT p.id, {trimmed_sql('p.farmer_id')}, {trimmed_sql('p.unique_id')}, NOT p.active, p.is_farmer
              FROM res_partner p
             WHERE NOT p.is_group AND coalesce({trimmed_sql('p.farmer_id')}, {trimmed_sql('p.unique_id')}) IS NOT NULL
             ORDER BY p.id""")
        return [dict(zip(("odoo_id", "farmer_id", "unique_id", "archived", "is_farmer"), row)) for row in cur.fetchall()]


def number_of(farmer_id) -> str | None:
    """FR-0123456789 -> 0123456789; None when it is not a Farmer ID."""
    m = _FARMER_ID.match(farmer_id or "")
    return m.group(1) if m else None


def digits_of(farmer_id) -> str | None:
    """The number of a Farmer ID, however it is written: FR-0123456789, fr-0123456789, 0123456789 -> 0123456789."""
    m = _DIGITS.match((farmer_id or "").strip(SPACES))
    return m.group(1) if m else None


def clean(farmer_id) -> str | None:
    """As the load carries it over: as Gen1 has it, without spaces around it."""
    return (farmer_id or "").strip(SPACES) or None


def numbers(rows) -> dict:
    """number -> the Odoo ids of the people whose Farmer ID has it: the numbers to reserve.
    Not a unique_id alone: it never becomes a Gen2 Farmer ID (the module's docstring says why)."""
    out = collections.defaultdict(set)
    for p in rows:
        n = digits_of(p["farmer_id"])
        if n:
            out[n].add(p["odoo_id"])
    return dict(out)


def owners(rows) -> dict:
    """number -> the Odoo ids of the people who have it, from their Farmer ID and their unique_id:
    to find a Farmer ID whose number is another person's in Gen1. Not what is reserved (numbers())."""
    out = collections.defaultdict(set)
    for p in rows:
        for n in (digits_of(p["farmer_id"]), p["unique_id"] if _NUMBER.match(p["unique_id"] or "") else None):
            if n:
                out[n].add(p["odoo_id"])
    return dict(out)


def check(conn, engine, models) -> tuple[list[dict], collections.Counter]:
    """Gen1's Farmer IDs that would not arrive as they should: (rows for farmer-ids.csv, problem -> count).
    Read only, on both sides."""
    from .transform import record_id
    rows = people(conn)
    conn.rollback()
    owned = owners(rows)
    with_id = {p["farmer_id"]: p["odoo_id"] for p in rows if p["farmer_id"]}
    in_gen2 = {}
    table = models.G2PRegisterFarmer.__tablename__
    ids = list(with_id)
    with engine.connect() as tconn:
        for i in range(0, len(ids), 10000):
            for fid, rid in tconn.exec_driver_sql(
                    f"SELECT functional_record_id, internal_record_id FROM {table} WHERE functional_record_id = ANY(%s)",
                    (ids[i:i + 10000],)):
                in_gen2[fid] = rid
    same_id = collections.Counter(p["farmer_id"] for p in rows if p["farmer_id"])
    out, counts = [], collections.Counter()
    for p in rows:
        if not p["farmer_id"]:
            continue
        number = digits_of(p["farmer_id"])
        found = []
        if number_of(p["farmer_id"]) is None:
            found.append(ODD_FORMAT)
        if number and p["unique_id"] and number != p["unique_id"]:
            found.append(NOT_UNIQUE_ID)
        if same_id[p["farmer_id"]] > 1 or (number and len(owned.get(number, ())) > 1):
            found.append(REPEATED)
        if p["farmer_id"] in in_gen2 and in_gen2[p["farmer_id"]] != record_id("farmer", p["odoo_id"]):
            found.append(IN_GEN2)
        for problem in found:
            counts[problem] += 1
            out.append({**p, "problem": problem, "holds_back_the_load": "yes" if problem in PROBLEMS else "no"})
    counts["Gen1 people with a number"] = len(rows)
    counts["Gen1 numbers to reserve"] = len(numbers(rows))
    return out, counts


# -- the pool -----------------------------------------------------------------------------

def _staged(cur, values):
    cur.execute("CREATE TEMP TABLE IF NOT EXISTS mig_numbers (id_value varchar(32) PRIMARY KEY) ON COMMIT DROP")
    cur.execute("TRUNCATE mig_numbers")
    cur.copy_expert("COPY mig_numbers FROM STDIN", io.StringIO("".join(v + "\n" for v in sorted(set(values)))))


def reserve(pool, values, dry_run=False) -> dict:
    """Every number marked TAKEN, in one transaction: added when the pool does not have it,
    changed when it is AVAILABLE, left as it is when it is TAKEN. Never deletes. Safe to run again."""
    cur = pool.cursor()
    try:
        _staged(cur, values)
        cur.execute(f"SELECT count(*) FILTER (WHERE p.id_value IS NULL), count(*) FILTER (WHERE p.status = 'AVAILABLE'), "
                    f"count(*) FILTER (WHERE p.status = 'TAKEN'), count(*) FILTER (WHERE p.status NOT IN "
                    f"('AVAILABLE', 'TAKEN')) FROM mig_numbers n LEFT JOIN {POOL} p ON p.id_value = n.id_value")
        added, available, taken, other = cur.fetchone()
        # FOR UPDATE: a number the generator is handing out at this moment waits for it
        cur.execute(f"SELECT 1 FROM {POOL} p JOIN mig_numbers n ON n.id_value = p.id_value WHERE p.status <> 'TAKEN' "
                    "FOR UPDATE OF p")
        cur.execute(f"""INSERT INTO {POOL} (id_value, status, issued_at)
            SELECT id_value, 'TAKEN', now() FROM mig_numbers
            ON CONFLICT (id_value) DO UPDATE SET status = 'TAKEN', issued_at = coalesce({POOL}.issued_at, now())
             WHERE {POOL}.status <> 'TAKEN'""")
        pool.rollback() if dry_run else pool.commit()
    except Exception:
        pool.rollback()
        raise
    return {"numbers": len(set(values)), "added as TAKEN": added, "AVAILABLE, now TAKEN": available,
            "already TAKEN": taken, "another status, now TAKEN": other}


def missing(pool, values) -> set:
    """Of these numbers, the ones the pool does not have as TAKEN. Read only."""
    if not values:
        return set()
    cur = pool.cursor()
    try:
        _staged(cur, values)
        cur.execute(f"SELECT n.id_value FROM mig_numbers n LEFT JOIN {POOL} p ON p.id_value = n.id_value "
                    "WHERE p.status IS DISTINCT FROM 'TAKEN'")
        return {r[0] for r in cur.fetchall()}
    finally:
        pool.rollback()


def processing(engine) -> int:
    """Number requests Gen2's beat job has passed on, and its workers have not finished."""
    with engine.connect() as conn:
        return conn.exec_driver_sql("SELECT count(*) FROM g2p_functional_id_generation_queue "
                                    "WHERE id_allocation_status = 'PROCESSING'").scalar()


def loaded_numbers(conn, farmer_ids) -> dict:
    """number -> Odoo id, of these farmers' Farmer IDs: what a load would bring."""
    with conn.cursor() as cur:
        cur.execute(f"SELECT id, {trimmed_sql('farmer_id')} FROM res_partner WHERE id = ANY(%s) "
                    f"AND {trimmed_sql('farmer_id')} IS NOT NULL",
                    (list(farmer_ids),))
        rows = cur.fetchall()
    conn.rollback()
    return {digits_of(fid): pid for pid, fid in rows if digits_of(fid)}
