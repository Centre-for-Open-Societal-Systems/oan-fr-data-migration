"""Bringing farmer profile's changes into records that are already migrated.

A household that changed in farmer profile is prepared again, as a first load
prepares it (transform, then the registry's hooks), and its rows are written
over the registry's by their record id. Only what the migration fills is
written: the functional id (a farmer's Farmer ID too: Gen2's to give), when
the record was created, and what the registry's own workers fill in stay as
they are (fieldmap says which column is which). A row is updated only when one
of its values differs; each value that differs is recorded in migration.change.

Records the household no longer has are not touched here: tracking marks them
orphaned, and remove() sets them INACTIVE at the end of a complete --all run,
unless another household has them by then.

Neither is done to a household the registry has edited since (tracking.edited):
that is a conflict, for a person to decide.

A draft farmer is in Gen2's farmer intake form, not its register (transform.route). A change to it
rewrites its submission, when nobody has touched the submission in Gen2. A draft farmer profile has
approved since it was loaded moves to the register, when nobody has touched its submission in Gen2:
the submission is deleted and its records are added to the register, as a first load would have
written them (take_submissions). Where a farmer is otherwise no longer where it was loaded (back to
draft), or its submission was changed or approved in Gen2, draft_problems() says so and the
household is a conflict.
"""
import functools
import importlib
import io

from sqlalchemy import types as sa_types
from sqlalchemy.dialects import postgresql

from . import fieldmap as F
from . import load
from .tracking import REGISTERS as _REGISTERS

# Never written over: the registry's ids, and when the record was made
KEEP = {"internal_record_id", "functional_record_id", "created_at"}
# Written over, not listed as changes: they follow from the others. Who created and who last
# approved the record are farmer profile's users: a later approval there is brought too.
QUIET = {"search_text", "record_name", "last_approved_at", "last_approved_by", "created_by", "geo_code_hierarchy_json"}
# A person's IDs: a change is listed without the values, REDACTED in place of each one there is (issue 66).
# national_id_masked, which shows only the Fayda ID's last 4 digits, is listed as it is.
HIDDEN = {"foundational_id", "fin", "rid", "odk_farmer_id", "odk_member_id", "pula_id", "psut"}
REDACTED = "[redacted]"
REMOVED_REASON = "No longer in farmer profile (migration)"
# A draft approved in farmer profile since the load, whose submission nobody worked on in Gen2
MOVED = "approved in farmer profile since it was loaded: moved from the farmer intake form to the register"


def _models():
    return importlib.import_module("openg2p_registry_extensions.register_domain.models")


@functools.lru_cache(maxsize=None)
def _register_of(table) -> str:
    for mnemonic in F.WRITTEN:
        if getattr(_models(), f"G2PRegister{mnemonic}").__tablename__ == table:
            return mnemonic
    raise KeyError(table)


@functools.lru_cache(maxsize=None)
def plan(table) -> dict:
    """column -> how an update writes it: "set", "fill" (only when the migration has a value:
    a column farmer profile has no field for, which the registry may fill) or absent (never)."""
    register = _register_of(table)
    cls = getattr(_models(), f"G2PRegister{register}")
    out = {}
    for column in cls.__table__.columns:
        name = column.name
        if name in KEEP:
            continue
        if name == "record_status_reason":
            out[name] = "set"
            continue
        status, _ = F.target_status(register, name, F.sources_of(register, name))
        if status in (F.AFTER, F.T_NOT_YET):
            continue
        out[name] = "fill" if status == F.ABSENT else "set"
    return out


@functools.lru_cache(maxsize=None)
def _json(table) -> set:
    cls = getattr(_models(), f"G2PRegister{_register_of(table)}")
    return {c.name for c in cls.__table__.columns if isinstance(c.type, sa_types.JSON)}


def _q(name):
    return f'"{name}"'


def _text(alias, column, table):
    """A value as text, to compare: json compared as jsonb, which ignores spacing and key order."""
    return f"{alias}.{_q(column)}::jsonb::text" if column in _json(table) else f"{alias}.{_q(column)}::text"


def _new(column, how):
    return f"coalesce(s.{_q(column)}, t.{_q(column)})" if how == "fill" else f"s.{_q(column)}"


def write(cur, prepared: load.Prepared) -> list[tuple]:
    """In the caller's transaction: add the rows the registry does not have, and write the
    others over the registry's where they differ. Returns (action, gen2_id, field, old, new):
    ADDED, UPDATED, or ACTIVE_AGAIN / SET_INACTIVE for record_status (SET_INACTIVE also when it becomes
    ARCHIVED: the new value says which)."""
    out = []
    for table, (names, rows) in prepared.items():
        if not rows or table.startswith(load.INTAKE_PREFIX):
            continue
        cur.execute(load.staging_sql(table))
        cur.execute(f'TRUNCATE "mig_{table}"')
        cur.copy_expert(load.copy_sql(table, names), io.StringIO(load.copy_data(rows)))
        cur.execute(load.insert_sql(table, names) + " RETURNING internal_record_id")
        added = [r[0] for r in cur.fetchall()]
        out += [("ADDED", i, "", None, None) for i in added]
        how = {c: h for c, h in plan(table).items() if c in names}
        if not how:
            continue
        pairs = ", ".join(f"('{c}', {_text('t', c, table)}, ({_new(c, h)})"
                          + ("::jsonb::text)" if c in _json(table) else "::text)") for c, h in how.items())
        cur.execute(f"""
            SELECT s.internal_record_id, k.f, k.o, k.n
              FROM "mig_{table}" s JOIN {_q(table)} t ON t.internal_record_id = s.internal_record_id
             CROSS JOIN LATERAL (VALUES {pairs}) AS k(f, o, n)
             WHERE k.o IS DISTINCT FROM k.n AND NOT s.internal_record_id = ANY(%s)""", (added,))
        diffs = cur.fetchall()
        if not diffs:
            continue
        cur.execute(f"""
            UPDATE {_q(table)} AS t SET {", ".join(f"{_q(c)} = {_new(c, h)}" for c, h in how.items())}
              FROM "mig_{table}" s
             WHERE t.internal_record_id = s.internal_record_id AND t.internal_record_id = ANY(%s)""",
                    (sorted({d[0] for d in diffs}),))
        for gen2_id, field, old, new in diffs:
            if field == "record_status":
                out.append(("ACTIVE_AGAIN" if new == "ACTIVE" else "SET_INACTIVE", gen2_id, field, old, new))
            elif field in HIDDEN:
                out.append(("UPDATED", gen2_id, field, None if old is None else REDACTED,
                            None if new is None else REDACTED))
            elif field not in QUIET:
                out.append(("UPDATED", gen2_id, field, old, new))
    return out + write_intake(cur, prepared)


def write_moving(cur, prepared: load.Prepared, moving=()) -> list[tuple]:
    """write(), after the submissions of the drafts that move to the register are deleted (moving: (odoo_id,
    gen2_id, submission_id) from draft_problems); the photo and land certificates linked to them since the load
    are put on their register rows. One UPDATED (field submission) for each farmer that moved."""
    linked = take_submissions(cur, [s for _, _, s in moving])
    out = write(cur, prepared)
    _put_links(cur, linked)
    return out + [("UPDATED", gen2_id, "submission", None, MOVED) for _, gen2_id, _ in moving]


def _intake_tables(models) -> list[str]:
    """The intake form's tables, the children first (a submission is deleted after its rows)."""
    tables = [getattr(models, f"G2PIntakeForm{r}").__tablename__ for r in reversed(F.REGISTERS)]
    return tables + [load.SUBMISSIONS]


def untouched(row) -> bool:
    """A migrated submission nobody has worked on in Gen2: as the migration made it (a draft, not decided; or a
    rejected farmer's, submitted and REJECTED), and not saved since (the registry sets last_updated_at at every save
    and decision)."""
    draft_status, approval_status, first_created_at, last_updated_at = row
    return ((draft_status, approval_status) in (("DRAFT", "PENDING"), ("FINAL", "REJECTED"))
            and last_updated_at == first_created_at)


def _submission(cur, farmer_odoo_id):
    """A draft farmer's submission, held until the transaction ends: (draft_status, approval_status,
    first_created_at, last_updated_at), or None."""
    cur.execute(f"SELECT draft_status, approval_status, first_created_at, last_updated_at FROM "
                f"{_q(load.SUBMISSIONS)} WHERE submission_id = %s FOR UPDATE", (_submission_id(farmer_odoo_id),))
    return cur.fetchone()


def draft_problems(cur, models, prepared, records, moving=None) -> list[str]:
    """Why an update cannot bring this household's draft farmers: they are not where the update puts them,
    or their submission was worked on in Gen2. [] when it can. records: (kind, odoo_id, gen2_id) now in.
    moving, a list: a draft farmer profile approved since the load, whose submission nobody worked on in Gen2,
    is no problem: (odoo_id, gen2_id, submission_id) is added to it, for write_moving() to move it to the register.
    Without it, such a farmer is a problem as before."""
    farmers = [(odoo_id, gen2_id) for kind, odoo_id, gen2_id in records if kind == "farmer"]
    if not farmers:
        return []
    register = models.G2PRegisterFarmer.__tablename__
    intake = models.G2PIntakeFormFarmer.__tablename__
    ids = [g for _, g in farmers]
    where = {}
    for name, table in (("register", register), ("intake", intake)):
        cur.execute(f"SELECT internal_record_id FROM {_q(table)} WHERE internal_record_id = ANY(%s)", (ids,))
        where[name] = {r[0] for r in cur.fetchall()}
    to_register, to_intake = set(prepared.ids(register)), set(prepared.ids(intake))
    out = []
    for odoo_id, gen2_id in farmers:
        now = "intake" if gen2_id in to_intake else "register" if gen2_id in to_register else None
        in_register, in_intake = gen2_id in where["register"], gen2_id in where["intake"]
        if now == "intake" and in_register and in_intake:
            out.append(f"farmer {odoo_id} is a draft in farmer profile, and its submission was approved in Gen2")
        elif now == "intake" and in_register:
            out.append(f"farmer {odoo_id} was approved in farmer profile when it was loaded, and is a draft there now")
        elif now == "register" and in_intake and not in_register:
            row = _submission(cur, odoo_id)
            if moving is not None and row is not None and untouched(row):
                moving.append((odoo_id, gen2_id, _submission_id(odoo_id)))
            elif row is not None and not untouched(row):
                out.append(f"farmer {odoo_id} was a draft when it was loaded, and is approved in farmer profile now; "
                           f"its submission was worked on in Gen2 ({row[0]}, {row[1]}): it has to be decided there")
            else:
                out.append(f"farmer {odoo_id} was a draft when it was loaded, and is no longer one in farmer profile: "
                           "its submission in Gen2 has to be approved or rejected there")
        elif now == "intake" and in_intake:
            row = _submission(cur, odoo_id)
            if row is not None and not untouched(row):
                out.append(f"farmer {odoo_id}: its submission was worked on in Gen2 ({row[0]}, {row[1]})")
    return out


def _submission_id(farmer_odoo_id) -> str:
    from .transform import submission_id
    return submission_id(farmer_odoo_id)


@functools.lru_cache(maxsize=None)
def _filled_later(table) -> dict:
    """An intake table's columns that a later step fills, with their SQL types: a farmer's photo
    (gen1-photos-to-garage), a land's certificate (minio-to-garage)."""
    for register in F.REGISTERS:
        columns = getattr(_models(), f"G2PIntakeForm{register}").__table__
        if columns.name == table:
            return {c.name: c.type.compile(dialect=postgresql.dialect()) for c in columns.columns if c.name not in KEEP
                    and F.target_status(register, c.name, F.sources_of(register, c.name))[0] in (F.AFTER, F.T_NOT_YET)}
    return {}


def _register_table(intake_table) -> str:
    """The register table an intake form table's rows go to when the submission is approved."""
    models = _models()
    for register in F.REGISTERS:
        if getattr(models, f"G2PIntakeForm{register}").__tablename__ == intake_table:
            return getattr(models, f"G2PRegister{register}").__tablename__
    raise KeyError(intake_table)


def _links_of(cur, table, sids, to=None) -> list[tuple]:
    """The photo and land certificates linked to these submissions' rows of an intake table since the load:
    (the table to put them on, column, its type, the records' ids, their values), one per column that has any."""
    out = []
    for column, kind in _filled_later(table).items():
        cur.execute(f"SELECT internal_record_id::text, {_q(column)}::text FROM {_q(table)} "
                    f"WHERE submission_id::text = ANY(%s) AND {_q(column)} IS NOT NULL", (sids,))
        found = cur.fetchall()
        if found:
            out.append((to or table, column, kind, [r[0] for r in found], [r[1] for r in found]))
    return out


def _put_links(cur, linked):
    """Put the links _links_of() found back, on the rows of the same records that have none."""
    for table, column, kind, ids, values in linked:
        cur.execute(f"UPDATE {_q(table)} t SET {_q(column)} = k.value::{kind} FROM unnest(%s::text[], %s::text[]) "
                    f"AS k(id, value) WHERE t.internal_record_id::text = k.id AND t.{_q(column)} IS NULL", (ids, values))


def take_submissions(cur, sids) -> list[tuple]:
    """The submissions of drafts farmer profile approved since the load (draft_problems: nobody worked on them in
    Gen2), deleted with their rows, as Gen2 empties a submission into the register when it approves it; write()
    then adds the records to the register, with the same ids. Returns their links, for _put_links() to put on the
    register's rows."""
    sids = list(sids)
    if not sids:
        return []
    linked = []
    for table in _intake_tables(_models()):
        if table != load.SUBMISSIONS:
            linked += _links_of(cur, table, sids, _register_table(table))
        cur.execute(f"DELETE FROM {_q(table)} WHERE submission_id::text = ANY(%s)", (sids,))
    return linked


def write_intake(cur, prepared: load.Prepared) -> list[tuple]:
    """The draft farmers' submissions: the ones the registry has are rewritten (their rows deleted and made
    again; draft_problems said nobody has worked on them), the others added. The photo and the land certificates
    linked to them since the load are kept. Returns (action, gen2_id, field, old, new) as write() does: ADDED for
    the records of a new submission, one UPDATED for each farmer of a rewritten one."""
    if load.SUBMISSIONS not in prepared.tables or not prepared.tables[load.SUBMISSIONS][1]:
        return []
    models = _models()
    names, rows = prepared.tables[load.SUBMISSIONS]
    sids = [str(r[names.index("submission_id")]) for r in rows]
    cur.execute(f"SELECT submission_id::text FROM {_q(load.SUBMISSIONS)} WHERE submission_id::text = ANY(%s)", (sids,))
    existing = [r[0] for r in cur.fetchall()]
    linked = []  # (table, column, its type, the records' ids, their values)
    for table in _intake_tables(models):
        if existing:
            linked += _links_of(cur, table, existing)
            cur.execute(f"DELETE FROM {_q(table)} WHERE submission_id::text = ANY(%s)", (existing,))
    farmers = models.G2PIntakeFormFarmer.__tablename__
    out = []
    for table, (names, rows) in prepared.items():
        if not rows or not table.startswith(load.INTAKE_PREFIX):
            continue
        cur.execute(load.staging_sql(table))
        cur.execute(f'TRUNCATE "mig_{table}"')
        cur.copy_expert(load.copy_sql(table, names), io.StringIO(load.copy_data(rows)))
        if table == load.SUBMISSIONS:
            cur.execute(load.insert_sql(table, names))
            continue
        cur.execute(load.insert_sql(table, names) + " RETURNING internal_record_id, submission_id::text")
        for gen2_id, sid in cur.fetchall():
            if sid not in existing:
                out.append(("ADDED", gen2_id, "", None, None))
            elif table == farmers:
                out.append(("UPDATED", gen2_id, "submission", None, "rewritten from farmer profile"))
    _put_links(cur, linked)
    return out


def lock(cur, models, gen2_ids):
    """Hold the registry's rows of these records until the transaction ends: an edit made
    meanwhile waits, and is seen by the next run."""
    ids = list(gen2_ids)
    if not ids:
        return
    for table in sorted({getattr(models, f"G2PRegister{r}").__tablename__ for r in _REGISTERS.values()}):
        cur.execute(f"SELECT 1 FROM {_q(table)} WHERE internal_record_id = ANY(%s) FOR UPDATE", (ids,))


def set_inactive(cur, models, records) -> list[tuple]:
    """records: (kind, odoo_id, gen2_id). Set the ones still active INACTIVE. Returns
    (kind, odoo_id, gen2_id, old status) of those changed."""
    out = []
    by_table = {}
    for kind, odoo_id, gen2_id in records:
        by_table.setdefault(getattr(models, f"G2PRegister{_REGISTERS[kind]}").__tablename__, {})[gen2_id] = (kind, odoo_id)
    for table, ids in sorted(by_table.items()):
        cur.execute(f"""
            WITH old AS (SELECT internal_record_id, record_status FROM {_q(table)}
                          WHERE internal_record_id = ANY(%s) AND record_status IS DISTINCT FROM 'INACTIVE' FOR UPDATE)
            UPDATE {_q(table)} t SET record_status = 'INACTIVE', record_status_reason = %s
              FROM old WHERE t.internal_record_id = old.internal_record_id
            RETURNING t.internal_record_id, old.record_status""", (list(ids), REMOVED_REASON))
        out += [(*ids[gen2_id], gen2_id, old) for gen2_id, old in cur.fetchall()]
    return out
