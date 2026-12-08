"""Link: each Gen2 photo in Garage -> a Gen2 document -> the farmer's record_image_document_id.

Gen2 keeps a farmer's photo the same way whichever way it came in (the staff portal's
photo widget, the ODK import, the sample loader): one g2p_registry_documents row in the
documents bucket, and the farmer's record_image_document_id = that row's document_id.
This step writes those two, for each photo of a run's manifest, and records what it did
in migration.photo_map. It writes nothing else in Gen2, and Garage is only read.

  link      decide, then write (safe to run again; --dry-run writes nothing)
  verify    every manifest photo against Gen2 and Garage: the farmer's link, the document
            row, the object's size and MD5
"""
import csv
import os
import time
from datetime import datetime
from pathlib import Path

from . import die, log
from .garage import connect as garage_connect, listing
from .manifest import gen2_ids, prefixes, read_manifest, save_summary, write_csv

# Gen2 reads a farmer's photo from this bucket only: core's DocumentBucket names the physical
# bucket, and the DCI response sends a photo's bytes only from it (dci_photo.py)
GEN2_BUCKET = "documents"
DCI_MAX_BYTES = 2 * 1024 * 1024  # dci_photo.py: a larger photo goes out as null
MIGRATED_BY = "farmer-profile-migration"  # farmer_profile/transform.py
BATCH = 1000

LINKED = "linked"
# Not linked by decision; listed in the report, and they do not fail the step
OUT_OF_SCOPE = {
    "no_gen2_photo": "only the original is archived (cannot_shrink): the farmer gets no photo",
    "not_exported": "the export could not read this photo (issues.csv): nothing in Garage to link",
    "kept_gen2": "the Gen2 farmer already has another photo, set in Gen2: kept, not replaced",
}
# Every other status is still to resolve
TO_RESOLVE = {
    "not_migrated": "the farmer is not in Gen2 (migration.migrated_record / g2p_register_farmers / g2p_intake_form_farmers)",
    "id_mismatch": "migration.migrated_record gives another Gen2 id than the manifest",
    "missing": "the Gen2 photo is not in Garage: run upload",
    "differs": "the object in Garage is not the manifest's (size or MD5)",
    "key_taken": "another Gen2 document already uses this object key",
    "doc_differs": "a Gen2 document with this id points at another object",
}
STATUSES = [LINKED, *OUT_OF_SCOPE, *TO_RESOLVE]

MAP_COLUMNS = ["partner_id", "farmer_id", "gen1_attachment_id", "gen2_internal_record_id", "functional_record_id",
               "gen2_document_id", "garage_bucket", "garage_key", "size", "md5", "content_type",
               "original_key", "original_size", "original_md5", "status", "note", "photo_run"]
SCHEMA_SQL = Path(__file__).resolve().parents[2] / "deploy" / "migration-schema.sql"


# -- Gen2's database -------------------------------------------------------------------------

def connect_gen2(readonly):
    import psycopg2
    dsn = os.environ.get("TARGET_DSN") or die("TARGET_DSN is not set (the Gen2 registry database)")
    dsn = dsn.replace("postgresql+psycopg2://", "postgresql://").replace("postgres+psycopg2://", "postgres://")
    try:
        conn = psycopg2.connect(dsn)
    except psycopg2.Error as e:
        die(f"Gen2 database: {str(e).strip()}")
    conn.set_session(readonly=readonly)
    return conn


def table_exists(cur, schema, table):
    cur.execute("SELECT 1 FROM information_schema.tables WHERE table_schema = %s AND table_name = %s", (schema, table))
    return cur.fetchone() is not None


def ensure_schema(conn):
    """Create migration.photo_map from deploy/migration-schema.sql when it is missing, as migrate.py and
    map_documents.py create their tables. The file is safe to run again; without the right, a DBA runs it."""
    import psycopg2
    with conn.cursor() as cur:
        if table_exists(cur, "migration", "photo_map"):
            return
    try:
        sql = SCHEMA_SQL.read_text(encoding="utf-8")
    except OSError:
        die(f"migration.photo_map is missing, and {SCHEMA_SQL} cannot be read: run from a checkout of the "
            "repository, or have a DBA run deploy/migration-schema.sql")
    try:
        with conn, conn.cursor() as cur:
            cur.execute(sql)
    except psycopg2.errors.InsufficientPrivilege as e:
        die(f"migration.photo_map is missing, and this user may not create it ({str(e).strip()}): "
            "have a DBA run deploy/migration-schema.sql")


def gen2_state(cur, partner_ids, farmer_ids, doc_ids, keys, lock=False):
    """What Gen2 has for these photos: Odoo id -> migrated Gen2 id; Gen2 farmer -> (FR- id, photo);
    document id -> (key, bucket); key -> document id. With lock, the farmers' rows are held until
    the transaction ends, so a photo set in Gen2 meanwhile is seen, and kept."""
    cur.execute("SELECT odoo_id, gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = ANY(%s)",
                (partner_ids,))
    migrated = dict(cur.fetchall())
    cur.execute("SELECT internal_record_id, functional_record_id, record_image_document_id FROM g2p_register_farmers "
                "WHERE internal_record_id = ANY(%s)" + (" FOR UPDATE" if lock else ""), (farmer_ids,))
    farmers = {r[0]: (r[1], r[2]) for r in cur.fetchall()}
    # a draft farmer is in the farmer intake form, with the same internal_record_id, until its submission is approved
    cur.execute("SELECT internal_record_id, functional_record_id, record_image_document_id FROM g2p_intake_form_farmers "
                "WHERE internal_record_id = ANY(%s)" + (" FOR UPDATE" if lock else ""), (farmer_ids,))
    for r in cur.fetchall():
        farmers.setdefault(r[0], (r[1], r[2]))
    cur.execute("SELECT document_id, document_store_id, bucket FROM g2p_registry_documents "
                "WHERE document_id = ANY(%s) OR document_store_id = ANY(%s)", (doc_ids, keys))
    docs, by_key = {}, {}
    for doc_id, key, bucket in cur.fetchall():
        docs[doc_id] = (key, bucket)
        by_key[key] = doc_id
    return migrated, farmers, docs, by_key


# -- what to do with each photo ------------------------------------------------------------------

def map_row(p, run_name):
    """A photo_map row from a manifest row, before its status is known."""
    return {"partner_id": p.partner_id, "farmer_id": p.farmer_id, "gen1_attachment_id": p.attachment_id,
            "gen2_internal_record_id": p.gen2_farmer_id, "functional_record_id": None,
            "gen2_document_id": p.document_id, "garage_bucket": GEN2_BUCKET, "garage_key": p.object_key or None,
            "size": p.size if p.object_key else None, "md5": p.md5 or None, "content_type": p.content_type or None,
            "original_key": p.original_key, "original_size": p.original_size, "original_md5": p.original_md5,
            "status": None, "note": None, "photo_run": run_name,
            "_created_at": p.odoo_write_date or None}


def decide(row, garage, migrated, farmers, docs, by_key):
    """Set row's status and note; return what to write: (insert the document, set the farmer's photo)."""
    def status(s, note=None):
        row.update(status=s, note=note or OUT_OF_SCOPE.get(s) or TO_RESOLVE.get(s))
        return False, False

    pid, farmer, doc, key = row["partner_id"], row["gen2_internal_record_id"], row["gen2_document_id"], row["garage_key"]
    if not key:
        return status("no_gen2_photo")
    gen2 = migrated.get(pid)
    if gen2 is None:
        return status("not_migrated", "the farmer is not in migration.migrated_record")
    if gen2 != farmer:
        return status("id_mismatch", f"migration.migrated_record gives {gen2}, the manifest {farmer}")
    if farmer not in farmers:
        return status("not_migrated", "the farmer is in migration.migrated_record, not in g2p_register_farmers or g2p_intake_form_farmers")
    fr, photo = farmers[farmer]
    row["functional_record_id"] = fr
    # Before the Garage and document checks: a photo set in Gen2 is kept whatever state this one is in
    if photo and photo != doc:
        return status("kept_gen2", f"the Gen2 farmer's photo is document {photo}: kept, not replaced")
    found = garage.get(key)
    if found is None:
        return status("missing")
    if found != (row["size"], row["md5"]):
        return status("differs", f"Garage has {found[0]} bytes, md5 {found[1]}; the manifest {row['size']}, {row['md5']}")
    if doc in docs and docs[doc] != (key, GEN2_BUCKET):
        return status("doc_differs", f"Gen2 document {doc} points at {docs[doc][1]}/{docs[doc][0]}")
    if by_key.get(key, doc) != doc:
        return status("key_taken", f"Gen2 document {by_key[key]} already uses {key}")
    row.update(status=LINKED, note=None)
    return doc not in docs, photo != doc


def from_issues(run: Path, in_manifest, run_name):
    """photo_map rows for the photos the export could not read (cannot_shrink is in the manifest)."""
    path = run / "issues.csv"
    if not path.is_file():
        return []
    out = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            pid = int(r["partner_id"])
            if pid in in_manifest or r["issue"] == "cannot_shrink":
                continue
            farmer, doc = gen2_ids(pid)
            out.append({"partner_id": pid, "farmer_id": r["farmer_id"], "gen1_attachment_id": int(r["attachment_id"]),
                        "gen2_internal_record_id": farmer, "functional_record_id": None, "gen2_document_id": None,
                        "garage_bucket": None, "garage_key": None, "size": None, "md5": None, "content_type": None,
                        "original_key": None, "original_size": None, "original_md5": None, "status": "not_exported",
                        "note": f"{r['issue']}: {r['detail']}", "photo_run": run_name})
    return out


# -- writing ----------------------------------------------------------------------------------------

def write_batch(cur, rows, actions, run_id):
    """In the caller's transaction: the document rows, the farmers' photos, and every row's photo_map row."""
    from psycopg2.extras import execute_values
    new_docs = [(r["gen2_document_id"], r["garage_key"], GEN2_BUCKET, r["garage_key"].rsplit("/", 1)[-1],
                 MIGRATED_BY, r["_created_at"]) for r, (insert, _) in zip(rows, actions) if insert]
    if new_docs:
        execute_values(cur, """
            INSERT INTO g2p_registry_documents (document_id, document_store_id, bucket, source_filename, created_by, created_at)
            SELECT d.id, d.key, d.bucket, d.name, d.by, COALESCE(d.at::timestamp, now() AT TIME ZONE 'utc')
              FROM (VALUES %s) AS d(id, key, bucket, name, by, at)
            ON CONFLICT (document_id) DO NOTHING""", new_docs)
    links = [(r["gen2_internal_record_id"], r["gen2_document_id"]) for r, (_, link) in zip(rows, actions) if link]
    # the register's farmers, and the draft farmers of the farmer intake form (an id is in one of them, or both when
    # its submission was approved: the register's farmer is the one that counts)
    for table in ("g2p_register_farmers", "g2p_intake_form_farmers"):
        if links:
            execute_values(cur, f"""
                UPDATE {table} AS f SET record_image_document_id = v.doc
                  FROM (VALUES %s) AS v(id, doc)
                 WHERE f.internal_record_id = v.id AND f.record_image_document_id IS NULL""", links)
    execute_values(cur, f"""
        INSERT INTO migration.photo_map ({", ".join(MAP_COLUMNS)}, run_id) VALUES %s
        ON CONFLICT (partner_id) DO UPDATE SET
        {", ".join(f"{c} = EXCLUDED.{c}" for c in MAP_COLUMNS if c != "partner_id")},
        run_id = EXCLUDED.run_id, updated_at = clock_timestamp()
        -- a later export with no Gen2 photo (it could not read or shrink it) leaves the record of the
        -- photo Gen2 still shows: the object an earlier run uploaded is still under the same key
        WHERE NOT (migration.photo_map.status = 'linked' AND EXCLUDED.status IN ('not_exported', 'no_gen2_photo'))""",
                   [tuple(r[c] for c in MAP_COLUMNS) + (run_id,) for r in rows])


def gen2_garage(workers):
    """Garage's client and bucket, for link and verify: only the bucket Gen2 reads photos from."""
    if os.environ.get("GARAGE_BUCKET", GEN2_BUCKET) != GEN2_BUCKET:
        die(f"GARAGE_BUCKET is {os.environ['GARAGE_BUCKET']}: Gen2 shows and shares a farmer's photo only from "
            f"the {GEN2_BUCKET} bucket")
    return garage_connect(workers)


def link(a, run: Path) -> int:
    started = time.monotonic()
    s3, bucket = gen2_garage(a.workers)
    garage = listing(s3, bucket)
    photos = read_manifest(run)
    conn = connect_gen2(readonly=a.dry_run)
    with conn.cursor() as cur:
        if not table_exists(cur, "migration", "migrated_record"):
            die("migration.migrated_record is not in the Gen2 database: run the database migration first")
    if not a.dry_run:
        ensure_schema(conn)
    run_id = f"{datetime.now():%Y%m%d-%H%M%S}"
    rows = []
    for start in range(0, len(photos), BATCH):
        batch = [map_row(p, run.name) for p in photos[start:start + BATCH]]
        with conn, conn.cursor() as cur:
            state = gen2_state(cur, [r["partner_id"] for r in batch], [r["gen2_internal_record_id"] for r in batch],
                               [r["gen2_document_id"] for r in batch], [r["garage_key"] for r in batch if r["garage_key"]],
                               lock=not a.dry_run)
            actions = [decide(r, garage, *state) for r in batch]
            if not a.dry_run:
                write_batch(cur, batch, actions, run_id)
        rows += batch
        if len(rows) % 50000 < BATCH:
            log(f"{'planned' if a.dry_run else 'linked'} {len(rows)}")
    extra = from_issues(run, {p.partner_id for p in photos}, run.name)
    if extra and not a.dry_run:
        with conn, conn.cursor() as cur:
            for start in range(0, len(extra), BATCH):
                write_batch(cur, extra[start:start + BATCH], [(False, False)] * len(extra[start:start + BATCH]), run_id)
    conn.close()
    rows += extra

    name = f"link{'-plan' if a.dry_run else ''}-{run_id}.csv"
    write_csv(run / name, [[r[c] for c in MAP_COLUMNS] for r in rows], MAP_COLUMNS)
    counts = {s: sum(r["status"] == s for r in rows) for s in STATUSES}
    save_summary(run, "link-plan" if a.dry_run else "link", {
        "photos": len(rows), **{s: n for s, n in counts.items() if n},
        "to_resolve": sum(counts[s] for s in TO_RESOLVE), "report": name,
        "seconds": round(time.monotonic() - started, 1)})
    if a.dry_run:
        log(f"Nothing was written. 'link' would link {counts[LINKED]} photos.")
    return 1 if any(counts[s] for s in TO_RESOLVE) else 0


# -- verify --------------------------------------------------------------------------------------------

VERIFY_HEADER = ["partner_id", "gen2_internal_record_id", "gen2_document_id", "garage_key", "result", "problems"]


def verify(a, run: Path) -> int:
    """Every manifest photo with a Gen2 photo: the farmer points at its document (or kept Gen2's own,
    as photo_map says), the document points at the object in the documents bucket, and Garage has
    the object with the manifest's size and MD5. Also lists photo documents no manifest row names."""
    s3, bucket = gen2_garage(a.workers)
    garage = listing(s3, bucket)
    photos = read_manifest(run)
    conn = connect_gen2(readonly=True)
    out = []
    with conn, conn.cursor() as cur:
        has_map = table_exists(cur, "migration", "photo_map")
        for start in range(0, len(photos), BATCH):
            batch = photos[start:start + BATCH]
            _, farmers, docs, _ = gen2_state(cur, [p.partner_id for p in batch], [p.gen2_farmer_id for p in batch],
                                             [p.document_id for p in batch], [p.object_key for p in batch if p.object_key])
            status = {}
            if has_map:
                cur.execute("SELECT partner_id, status FROM migration.photo_map WHERE partner_id = ANY(%s)",
                            ([p.partner_id for p in batch],))
                status = dict(cur.fetchall())
            for p in batch:
                out.append(verify_one(p, farmers, docs, garage, status.get(p.partner_id), has_map))
        prefix = prefixes()[0]
        cur.execute("SELECT document_id, document_store_id FROM g2p_registry_documents WHERE document_store_id LIKE %s",
                    (prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%",))
        found = cur.fetchall()
        # A photo linked from another run (link of a run with --ids, say) is in photo_map
        named = {p.document_id for p in photos}
        if has_map:
            cur.execute("SELECT gen2_document_id FROM migration.photo_map WHERE gen2_document_id IS NOT NULL")
            named |= {r[0] for r in cur.fetchall()}
        stray = [(d, k) for d, k in found if d not in named]
    conn.close()
    out += [{"partner_id": "", "gen2_internal_record_id": "", "gen2_document_id": d, "garage_key": k, "result": "FAIL",
             "problems": "a Gen2 document under the photo prefix that neither the manifest nor photo_map names"}
            for d, k in stray]

    name = f"verify-{datetime.now():%Y%m%d-%H%M%S}.csv"
    write_csv(run / name, [[r[c] for c in VERIFY_HEADER] for r in out], VERIFY_HEADER)
    counts = {k: sum(r["result"] == k for r in out) for k in ("PASS", "KEPT", "NO_PHOTO", "FAIL")}
    save_summary(run, "verify", {"photos": len(photos), "linked": counts["PASS"], "kept_gen2": counts["KEPT"],
                                 "no_gen2_photo": counts["NO_PHOTO"], "failed": counts["FAIL"],
                                 "stray_documents": len(stray), "report": name})
    if not counts["FAIL"]:
        log("Verify passed: every Gen2 photo in the manifest is the farmer's photo in Gen2, and in Garage as exported.")
    return 1 if counts["FAIL"] else 0


def verify_one(p, farmers, docs, garage, status, has_map):
    row = {"partner_id": p.partner_id, "gen2_internal_record_id": p.gen2_farmer_id, "gen2_document_id": p.document_id,
           "garage_key": p.object_key}
    if not p.object_key:
        return {**row, "result": "NO_PHOTO", "problems": "only the original is archived (cannot_shrink)"}
    problems = []
    if p.gen2_farmer_id not in farmers:
        problems.append("no Gen2 farmer with this internal_record_id")
    photo = farmers.get(p.gen2_farmer_id, (None, None))[1]
    kept = status == "kept_gen2" and photo and photo != p.document_id
    if p.gen2_farmer_id in farmers and not kept and photo != p.document_id:
        problems.append(f"record_image_document_id is {photo or 'empty'}")
    if not kept:
        doc = docs.get(p.document_id)
        if doc is None:
            problems.append("no g2p_registry_documents row")
        elif doc != (p.object_key, GEN2_BUCKET):
            problems.append(f"the Gen2 document points at {doc[1]}/{doc[0]}")
    found = garage.get(p.object_key)
    if found is None:
        problems.append("the object is not in Garage")
    elif found != (p.size, p.md5):
        problems.append(f"Garage has {found[0]} bytes, md5 {found[1]}; the manifest {p.size}, {p.md5}")
    if p.size > DCI_MAX_BYTES:
        problems.append(f"{p.size} bytes: over the 2 MB the DCI response sends")
    if has_map and status != LINKED and not kept:
        problems.append(f"migration.photo_map status {status or 'missing'}")
    return {**row, "result": "FAIL" if problems else ("KEPT" if kept else "PASS"), "problems": "; ".join(problems)}
