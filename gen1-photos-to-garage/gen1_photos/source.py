"""Export: Gen1's photos (read only) -> image files + manifest.csv + issues.csv."""
import csv
import hashlib
import os
import time
from pathlib import Path

from . import die, log
from .image import shrink, to_image
from .manifest import HEADER, Photo, gen2_ids, object_key, prefixes, row_of, save_summary, write_csv

# Same farmers as farmer_profile/source.py
IN_SCOPE = "p.is_registrant AND NOT p.is_group"  # archived ones too: loaded ARCHIVED
# image_1920 is the original; image_1024..image_128 are Odoo's resized copies. A person with no original can take
# the 1024 copy instead (--resized-when-no-original), the largest Gen1 still has; the original wins when there is one.
ORIGINAL, RESIZED = "image_1920", "image_1024"
PHOTOS = """
SELECT DISTINCT ON (p.id) p.id, p.farmer_id, a.id, a.mimetype, a.checksum, a.store_fname, a.db_datas, a.write_date,
       a.res_field
  FROM res_partner p
  JOIN ir_attachment a ON a.res_model = 'res.partner' AND a.res_field = ANY(%s) AND a.res_id = p.id
 WHERE {scope}
 ORDER BY p.id, a.res_field = 'image_1920' DESC, a.id DESC
"""


def read_raw(db_datas, store_fname, filestore):
    """(bytes, where), or (None, why not)."""
    if db_datas is not None:
        return bytes(db_datas), "db"
    if store_fname and filestore and (filestore / store_fname).is_file():
        return (filestore / store_fname).read_bytes(), "filestore"
    if store_fname:
        return None, f"filestore {store_fname}" + ("" if filestore else " (no --filestore)")
    return None, "nothing stored"


def problem(raw, where, checksum, mimetype):
    """(issue, detail) if the stored value cannot be exported, else None."""
    if raw is None:
        return "no_data", where
    if not raw:
        return "empty", f"0 bytes in {where}"
    if checksum and hashlib.sha1(raw).hexdigest() != checksum:  # Odoo's SHA-1 of what it stored
        return "checksum_mismatch", f"stored {checksum}, read {hashlib.sha1(raw).hexdigest()}"
    return None


def export(a, run: Path, on_photo=None) -> int:
    """Streams the photos into files; on_photo(photo, gen2 bytes or None, original bytes) gets each one as it is written.
    exported counts the archived originals; gen2_photos those that also have a Gen2 photo."""
    import psycopg2

    dsn = os.environ.get("SOURCE_DSN") or die("SOURCE_DSN is not set")
    prefix, original_prefix = prefixes()
    filestore = Path(a.filestore) if a.filestore else None
    scope, params = IN_SCOPE, []
    if a.ids:
        scope += " AND p.id = ANY(%s)"
        params.append([int(i) for i in a.ids])
    sql = PHOTOS.format(scope=scope) + (" LIMIT %s" if a.limit else "")
    fields = [ORIGINAL, RESIZED] if getattr(a, "resized_when_no_original", False) else [ORIGINAL]

    try:
        conn = psycopg2.connect(dsn)
    except psycopg2.Error as e:
        die(f"source database: {e}")
    conn.set_session(readonly=True)
    with conn.cursor() as cur:
        cur.execute(f"SELECT count(*) FROM res_partner p WHERE {scope}", params)
        farmers = cur.fetchone()[0]

    started, n, size, issues = time.monotonic(), 0, 0, []
    counts = {"db": 0, "filestore": 0, "base64": 0, "gen2": 0}
    resized = []  # (partner id, farmer id, attachment id): Odoo's 1024 copy, as the farmer has no original
    made = set()
    with open(run / "manifest.csv", "w", newline="", encoding="utf-8") as mf, \
            conn.cursor(name="gen1_photos") as cur:  # server-side cursor: streams, never all in memory
        manifest = csv.writer(mf)
        manifest.writerow(HEADER)
        cur.itersize = 500
        cur.execute(sql, [fields] + params + ([a.limit] if a.limit else []))
        for pid, farmer_id, att_id, mimetype, checksum, store_fname, db_datas, write_date, field in cur:
            raw, where = read_raw(db_datas, store_fname, filestore)
            issue = problem(raw, where, checksum, mimetype)
            image = None if issue else to_image(raw)
            if not issue and not image:
                issue = "not_an_image", f"mimetype {mimetype}, starts {raw[:16].hex()}"
            if issue:
                issues.append((pid, farmer_id or "", att_id, *issue))
                continue

            original, ext, ctype, was_b64 = image
            small = shrink(original)
            if not small:  # the original is still archived; the farmer gets no Gen2 photo
                issues.append((pid, farmer_id or "", att_id, "cannot_shrink",
                                f"{ctype} cannot be opened as a raster image (Pillow): original archived, no Gen2 photo"))
            data, width, height = small or (None, 0, 0)
            key = object_key(prefix, pid, "jpg") if data else ""
            original_key = object_key(original_prefix, pid, ext)
            for k, content in ((key, data), (original_key, original)):
                if not k:
                    continue
                path = run / "photos" / k
                if path.parent not in made:
                    path.parent.mkdir(parents=True, exist_ok=True)
                    made.add(path.parent)
                path.write_bytes(content)
            photo = Photo(pid, farmer_id or "", att_id, *gen2_ids(pid), key, f"photos/{key}" if key else "",
                          "image/jpeg" if key else "", len(data) if key else 0,
                          hashlib.md5(data).hexdigest() if key else "", hashlib.sha256(data).hexdigest() if key else "",
                          where, was_b64, write_date.isoformat() if write_date else "",
                          original_key, f"photos/{original_key}", ctype, len(original),
                          hashlib.md5(original).hexdigest(), hashlib.sha256(original).hexdigest(), width, height)
            manifest.writerow(row_of(photo))
            if on_photo:
                on_photo(photo, data, original)
            n, size = n + 1, size + (len(data) if key else 0) + len(original)
            if field != ORIGINAL:
                resized.append((pid, farmer_id or "", att_id))
            counts[where] += 1
            counts["base64"] += was_b64
            counts["gen2"] += bool(key)
            if n % 5000 == 0:
                log(f"exported {n}")
    conn.close()

    write_csv(run / "issues.csv", issues, ["partner_id", "farmer_id", "attachment_id", "issue", "detail"])
    if resized:  # their archived "original" is Odoo's 1024 copy, the largest Gen1 has
        write_csv(run / "resized.csv", resized, ["partner_id", "farmer_id", "attachment_id"])
    save_summary(run, "export", {
        # a cannot_shrink farmer is both exported (its original) and in issues
        "farmers_in_scope": farmers, "with_photo_row": counts["gen2"] + len(issues), "exported": n,
        "gen2_photos": counts["gen2"], "bytes": size,
        "from_db": counts["db"], "from_filestore": counts["filestore"], "decoded_from_base64": counts["base64"],
        "from_resized_copy": len(resized),
        "issues": len(issues), "seconds": round(time.monotonic() - started, 1)})
    return 1 if issues else 0
