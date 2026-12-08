#!/usr/bin/env bash
# End-to-end test of photos_to_garage.py: a made-up Gen1 database, Garage v2.1.0, all in containers.
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
# Git Bash on Windows
export MSYS_NO_PATHCONV=1
host() { if command -v cygpath >/dev/null; then cygpath -m "$1"; else echo "$1"; fi; }
NET=fpphoto-test
GARAGE_IMG=dxflrs/garage:v2.1.0
PG_IMG=postgres:16
PY_IMG=python:3.12-slim
cleanup() { docker rm -f fpphoto-db fpphoto-garage fpphoto-py >/dev/null 2>&1 || true; docker network rm $NET >/dev/null 2>&1 || true; }
trap cleanup EXIT
cleanup
docker network create $NET >/dev/null

# --- Gen1's database
docker run -d --name fpphoto-db --network $NET -e POSTGRES_USER=odoo -e POSTGRES_PASSWORD=odoo -e POSTGRES_DB=gen1 $PG_IMG >/dev/null

# --- Garage, region us-east-1, bucket documents
CONF=$(mktemp)
cat > "$CONF" <<EOF
metadata_dir = "/var/lib/garage/meta"
data_dir = "/var/lib/garage/data"
db_engine = "lmdb"
replication_factor = 1
rpc_bind_addr = "[::]:3901"
rpc_public_addr = "127.0.0.1:3901"
rpc_secret = "$(openssl rand -hex 32)"
[s3_api]
s3_region = "us-east-1"
api_bind_addr = "[::]:3900"
root_domain = ".s3.garage.localhost"
[admin]
api_bind_addr = "[::]:3903"
admin_token = "$(openssl rand -base64 32)"
EOF
docker create --name fpphoto-garage --network $NET $GARAGE_IMG >/dev/null
docker cp "$(host "$CONF")" fpphoto-garage:/etc/garage.toml >/dev/null; rm -f "$CONF"
docker start fpphoto-garage >/dev/null
sleep 4
G() { docker exec fpphoto-garage /garage "$@"; }
NODE=$(G status 2>/dev/null | awk '/^[0-9a-f]{16}/{print $1; exit}')
G layout assign -z dc1 -c 1G "$NODE" >/dev/null
G layout apply --version 1 >/dev/null
G bucket create documents >/dev/null
KEY_OUT=$(G key create photo-migration)
KID=$(echo "$KEY_OUT" | awk -F': *' '/Key ID/{print $2}' | tr -d ' ')
KSK=$(echo "$KEY_OUT" | awk -F': *' '/Secret key/{print $2}' | tr -d ' ')
G bucket allow --read --write documents --key photo-migration >/dev/null

# --- the script, in a Python container
docker run -d --name fpphoto-py --network $NET -w /app \
  -e SOURCE_DSN="host=fpphoto-db dbname=gen1 user=odoo password=odoo" \
  -e TARGET_DSN="postgresql+psycopg2://odoo:odoo@fpphoto-db/gen2" \
  -e GARAGE_ENDPOINT=http://fpphoto-garage:3900 -e GARAGE_ACCESS_KEY_ID="$KID" -e GARAGE_SECRET_ACCESS_KEY="$KSK" \
  $PY_IMG sleep infinity >/dev/null
docker exec fpphoto-py mkdir -p /app
docker cp "$(host "$HERE/photos_to_garage.py")" fpphoto-py:/app/ >/dev/null
docker cp "$(host "$HERE/gen1_photos")" fpphoto-py:/app/ >/dev/null
docker cp "$(host "$HERE/requirements.txt")" fpphoto-py:/app/ >/dev/null
# link creates migration.photo_map from the repository's schema file (/app/../deploy)
docker exec fpphoto-py mkdir -p /deploy
docker cp "$(host "$HERE/../deploy/migration-schema.sql")" fpphoto-py:/deploy/ >/dev/null
docker exec fpphoto-py pip install --quiet --disable-pip-version-check --root-user-action=ignore -r /app/requirements.txt
until docker exec fpphoto-db pg_isready -U odoo -d gen1 >/dev/null 2>&1; do sleep 1; done; sleep 2
docker exec fpphoto-db createdb -U odoo gen2

docker exec -i fpphoto-py python - <<'EOF'
import base64, hashlib, json, os, subprocess, sys
from pathlib import Path
import boto3, psycopg2
from botocore.config import Config

res = []
def ok(name, cond):
    res.append(bool(cond)); print(("PASS: " if cond else "FAIL: ") + name, flush=True)

def script(*args):
    r = subprocess.run([sys.executable, "photos_to_garage.py", *args], capture_output=True, text=True)
    if r.returncode not in (0, 1):
        print(r.stdout, r.stderr)
    return r.returncode, r.stdout + r.stderr

import io
from PIL import Image
def make(fmt, w, h, mode="RGB"):
    im = Image.frombytes(mode, (w, h), os.urandom(w * h * len(mode)))  # noise: does not compress
    out = io.BytesIO(); im.save(out, fmt); return out.getvalue()
JPG = make("JPEG", 1920, 1440)       # larger than Gen2 allows, in pixels and bytes
PNG = make("PNG", 500, 700, "RGBA")  # with transparency
WEBP = make("WEBP", 300, 400)
GIF = b"GIF89a" + b"\x00" * 30      # looks like an image, cannot be opened
sha1 = lambda b: hashlib.sha1(b).hexdigest()

# --- Gen1
db = psycopg2.connect(os.environ["SOURCE_DSN"]); db.autocommit = True
c = db.cursor()
c.execute("""CREATE TABLE res_partner (id int PRIMARY KEY, farmer_id varchar, is_registrant bool, is_group bool, active bool);
             CREATE TABLE ir_attachment (id serial PRIMARY KEY, res_model varchar, res_field varchar, res_id int,
               mimetype varchar, checksum varchar, store_fname varchar, db_datas bytea, write_date timestamp DEFAULT now())""")
farmers = [(101, "FR-101", True, False, True), (102, "FR-102", True, False, True), (103, "FR-103", True, False, True),
           (104, None, True, False, True), (105, None, True, False, True), (106, None, True, False, True),
           (107, None, True, False, False),   # archived
           (108, None, True, True, True),     # a group
           (109, None, True, False, True),    # no photo
           (110, None, True, False, True)]    # an image Pillow cannot open
c.executemany("INSERT INTO res_partner VALUES (%s,%s,%s,%s,%s)", farmers)
B64 = base64.b64encode(PNG)
fs_name = "ab/" + sha1(WEBP)
att = [(101, "image_1920", "image/jpeg", sha1(JPG), None, JPG),        # raw bytes in the database
       (101, "image_128", "image/jpeg", sha1(b"small"), None, b"small"),  # Odoo's resized copy
       (102, "image_1920", "image/png", sha1(B64), None, B64),        # base64 text in the database
       (103, "image_1920", "image/webp", sha1(WEBP), fs_name, None),  # in the filestore
       (104, "image_1920", "image/jpeg", "0" * 40, None, JPG),        # damaged: checksum differs
       (105, "image_1920", "image/jpeg", sha1(b"%PDF-1.4 x"), None, b"%PDF-1.4 x"),  # not an image
       (106, "image_1920", "image/jpeg", "f" * 40, "ff/gone", None),  # file not in the filestore
       (107, "image_1920", "image/jpeg", sha1(JPG), None, JPG),
       (108, "image_1920", "image/jpeg", sha1(JPG), None, JPG),
       (110, "image_1920", "image/gif", sha1(GIF), None, GIF)]
c.executemany("""INSERT INTO ir_attachment (res_model, res_id, res_field, mimetype, checksum, store_fname, db_datas)
                 VALUES ('res.partner', %s, %s, %s, %s, %s, %s)""", att)
fs = Path("/filestore"); (fs / "ab").mkdir(parents=True); (fs / fs_name).write_bytes(WEBP)

want = {101: (JPG, "jpg", "image/jpeg"), 102: (PNG, "png", "image/png"), 103: (WEBP, "webp", "image/webp")}

# --- export
code, out = script("export", "--out", "/out", "--filestore", "/filestore")
run = sorted(Path("/out").iterdir())[-1]
ok("export reports the issues (exit 1)", code == 1)
import csv
man = {int(r["partner_id"]): r for r in csv.DictReader((run / "manifest.csv").open())}
ok("exports the 3 good photos, and the original of the one that cannot be shrunk", sorted(man) == [101, 102, 103, 110])
ok("farmer 110: the original is archived byte for byte, with no Gen2 photo",
   (run / man[110]["original_file"]).read_bytes() == GIF and man[110]["original_key"] == "farmer-profile/photo-original/110.gif"
   and man[110]["object_key"] == "" and man[110]["file"] == "" and man[110]["size"] == "0")
shrunk = {}
for pid, (data, ext, ctype) in want.items():
    f = run / man[pid]["original_file"]
    ok(f"farmer {pid}: the original is kept exactly ({ext}, {ctype})",
       f.read_bytes() == data and f.suffix == "." + ext and man[pid]["original_content_type"] == ctype)
    shrunk[pid] = (run / man[pid]["file"]).read_bytes()
    im = Image.open(io.BytesIO(shrunk[pid]))
    ok(f"farmer {pid}: Gen2 photo is a JPEG, <= 750 px, <= 100 KB, as the manifest says",
       im.format == "JPEG" and max(im.size) <= 750 and len(shrunk[pid]) <= 100 * 1024
       and (im.width, im.height) == (int(man[pid]["width"]), int(man[pid]["height"]))
       and man[pid]["object_key"] == f"farmer-profile/photo/{pid}.jpg"
       and man[pid]["original_key"] == f"farmer-profile/photo-original/{pid}.{ext}")
ok("framing is kept (no crop): 1920x1440 -> same 4:3", abs(int(man[101]["width"]) / int(man[101]["height"]) - 4 / 3) < 0.01)
ok("base64 photo marked decoded, filestore photo marked as such",
   man[102]["was_base64"] == "True" and man[103]["stored_in"] == "filestore" and man[101]["stored_in"] == "db")
iss = {int(r["partner_id"]): r["issue"] for r in csv.DictReader((run / "issues.csv").open())}
ok("damaged, non-image and missing photos are reported", iss == {104: "checksum_mismatch", 105: "not_an_image", 106: "no_data", 110: "cannot_shrink"})
s = json.loads((run / "summary.json").read_text())["export"]
ok("summary counts 8 farmers in scope, 4 originals exported, 3 Gen2 photos",
   s["farmers_in_scope"] == 8 and s["exported"] == 4 and s["gen2_photos"] == 3 and s["with_photo_row"] == 7)

# --- upload
code, out = script("upload", "--run", str(run))
ok("upload is clean (exit 0)", code == 0)
s3 = boto3.client("s3", endpoint_url=os.environ["GARAGE_ENDPOINT"], region_name="us-east-1",
                  aws_access_key_id=os.environ["GARAGE_ACCESS_KEY_ID"], aws_secret_access_key=os.environ["GARAGE_SECRET_ACCESS_KEY"],
                  config=Config(s3={"addressing_style": "path"}))
for pid, (data, ext, ctype) in want.items():
    o = s3.get_object(Bucket="documents", Key=f"farmer-profile/photo/{pid}.jpg")
    ok(f"farmer {pid}: Garage has the Gen2 photo byte for byte, image/jpeg, with no public caching",
       o["Body"].read() == shrunk[pid] and o["ContentType"] == "image/jpeg" and "CacheControl" not in o)
    o = s3.get_object(Bucket="documents", Key=f"farmer-profile/photo-original/{pid}.{ext}")
    ok(f"farmer {pid}: Garage has the original byte for byte, {ctype}", o["Body"].read() == data and o["ContentType"] == ctype)
keys = sorted(o["Key"] for o in s3.list_objects_v2(Bucket="documents").get("Contents", []))
o = s3.get_object(Bucket="documents", Key="farmer-profile/photo-original/110.gif")
ok("farmer 110: Garage has the original, and no Gen2 photo", o["Body"].read() == GIF)
ok("nothing else in Garage", keys == sorted([f"farmer-profile/photo/{p}.jpg" for p in want] +
                                            [f"farmer-profile/photo-original/{p}.{e}" for p, (_, e, _) in want.items()] +
                                            ["farmer-profile/photo-original/110.gif"]))
code, _ = script("upload", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["upload"]
ok("rerun uploads nothing (7 already there)", code == 0 and s["already"] == 7 and s["uploaded"] == 0)
code, out = script("check", "--run", str(run))
ok("check passes", code == 0 and "Check passed" in out)

# --- damage in Garage
s3.put_object(Bucket="documents", Key="farmer-profile/photo/101.jpg", Body=b"changed")
s3.delete_object(Bucket="documents", Key="farmer-profile/photo-original/102.png")
code, _ = script("check", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["check"]
ok("check finds the changed and the missing one", code == 1 and s["different"] == 1 and s["missing"] == 1)
code, _ = script("upload", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["upload"]
ok("upload adds the missing one, leaves the different one", code == 1 and s["uploaded"] == 1 and s["different"] == 1)
ok("the different one is not replaced", s3.get_object(Bucket="documents", Key="farmer-profile/photo/101.jpg")["Body"].read() == b"changed")
code, _ = script("upload", "--run", str(run), "--overwrite")
s = json.loads((run / "summary.json").read_text())["upload"]
ok("--overwrite replaces it", code == 0 and s["replaced"] == 1)
code, _ = script("check", "--run", str(run))
ok("final check passes", code == 0)

# --- one step, some farmers
code, _ = script("run", "--out", "/out2", "--ids", "102", "103", "--filestore", "/filestore")
run2 = sorted(Path("/out2").iterdir())[-1]
s = json.loads((run2 / "summary.json").read_text())
ok("run --ids does export + upload of those only", code == 0 and s["export"]["exported"] == 2 and s["upload"]["already"] == 4)

# --- link: Gen2 (the tables and columns link uses, as the registry defines them: g2p_registry_documents has
# no unique key on document_store_id, so link's own key_taken check is what keeps two documents off one key)
g2 = psycopg2.connect("host=fpphoto-db dbname=gen2 user=odoo password=odoo"); g2.autocommit = True
q = g2.cursor()
def val(sql, *args):
    q.execute(sql, args); r = q.fetchone(); return r[0] if r else None
q.execute("""CREATE TABLE g2p_registry_documents (document_id varchar PRIMARY KEY, document_store_id varchar NOT NULL,
               bucket varchar(12) NOT NULL, source_filename varchar NOT NULL, created_by varchar NOT NULL, created_at timestamp NOT NULL);
             CREATE TABLE g2p_register_farmers (internal_record_id varchar PRIMARY KEY, functional_record_id varchar,
               record_image_document_id varchar);
             CREATE TABLE g2p_intake_form_farmers (submission_id varchar, internal_record_id varchar, functional_record_id varchar,
               record_image_document_id varchar, PRIMARY KEY (submission_id, internal_record_id));
             CREATE SCHEMA migration;
             CREATE TABLE migration.migrated_record (kind text, odoo_id bigint, gen2_id text UNIQUE, household_key text,
               PRIMARY KEY (kind, odoo_id));""")
from gen1_photos.manifest import gen2_ids
F = {pid: gen2_ids(pid)[0] for pid in (101, 102, 103, 104, 110)}
D = {pid: gen2_ids(pid)[1] for pid in (101, 102, 103, 110)}
# 102 is not migrated yet; 103 got a photo in Gen2 after the migration
q.execute("INSERT INTO g2p_registry_documents VALUES ('gen2-own', 'a1b2c3', 'documents', 'photo.jpg', 'staff', now())")
for pid in (101, 103, 104, 110):
    q.execute("INSERT INTO g2p_register_farmers VALUES (%s, %s, %s)", (F[pid], f"FR-{pid}", "gen2-own" if pid == 103 else None))
    q.execute("INSERT INTO migration.migrated_record VALUES ('farmer', %s, %s, %s)", (pid, F[pid], f"solo-{pid}"))
STATE = """SELECT md5(string_agg(x, '|' ORDER BY x)) FROM (SELECT d::text AS x FROM g2p_registry_documents d
           UNION ALL SELECT f::text FROM g2p_register_farmers f UNION ALL SELECT i::text FROM g2p_intake_form_farmers i) s"""
before = val(STATE)

code, out = script("link", "--run", str(run), "--dry-run")
ok("link --dry-run lists what is to resolve (exit 1) and writes nothing",
   code == 1 and val(STATE) == before and val("SELECT to_regclass('migration.photo_map')") is None
   and json.loads((run / "summary.json").read_text())["link-plan"]["linked"] == 1)

code, out = script("link", "--run", str(run))
pm = lambda pid: val("SELECT status FROM migration.photo_map WHERE partner_id = %s", pid)
ok("link creates migration.photo_map, and reports the farmer not migrated (exit 1)",
   code == 1 and val("SELECT to_regclass('migration.photo_map')") == "migration.photo_map")
ok("farmer 101: the photo is a Gen2 document, and the farmer's record_image_document_id",
   val("SELECT record_image_document_id FROM g2p_register_farmers WHERE internal_record_id = %s", F[101]) == D[101]
   and val("SELECT document_store_id || ' ' || bucket || ' ' || source_filename || ' ' || created_by "
           "FROM g2p_registry_documents WHERE document_id = %s", D[101])
   == "farmer-profile/photo/101.jpg documents 101.jpg farmer-profile-migration"
   and pm(101) == "linked")
ok("the document's created_at is when Gen1 last wrote the photo",
   str(val("SELECT created_at FROM g2p_registry_documents WHERE document_id = %s", D[101]))[:19]
   == man[101]["odoo_write_date"].replace("T", " ")[:19])
ok("farmer 103: the photo set in Gen2 is kept, and no document is added",
   val("SELECT record_image_document_id FROM g2p_register_farmers WHERE internal_record_id = %s", F[103]) == "gen2-own"
   and val("SELECT count(*) FROM g2p_registry_documents WHERE document_id = %s", D[103]) == 0 and pm(103) == "kept_gen2")
ok("farmer 110 (cannot_shrink): no photo, listed",
   val("SELECT record_image_document_id FROM g2p_register_farmers WHERE internal_record_id = %s", F[110]) is None
   and pm(110) == "no_gen2_photo")
ok("102 not migrated, 104-106 not exported: listed in photo_map",
   pm(102) == "not_migrated" and pm(104) == pm(105) == pm(106) == "not_exported")
ok("the photo map keeps the original's key too",
   val("SELECT original_key FROM migration.photo_map WHERE partner_id = 101") == "farmer-profile/photo-original/101.jpg")

# 102 was a draft in Gen1: its farmer is in the farmer intake form (no Farmer ID), not in the register
q.execute("INSERT INTO g2p_intake_form_farmers VALUES ('00000000-0000-0000-0000-000000000102', %s, NULL, NULL)", (F[102],))
q.execute("INSERT INTO migration.migrated_record VALUES ('farmer', 102, %s, 'solo-102')", (F[102],))
code, out = script("link", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["link"]
ok("once 102 is migrated, link is clean (exit 0): 2 linked, 1 kept, 1 without a Gen2 photo, 3 not exported",
   code == 0 and s["linked"] == 2 and s["kept_gen2"] == 1 and s["no_gen2_photo"] == 1 and s["not_exported"] == 3
   and s["to_resolve"] == 0 and pm(102) == "linked")
state = val(STATE)
code, _ = script("link", "--run", str(run))
ok("a rerun changes nothing in Gen2", code == 0 and val(STATE) == state)
ok("farmer 102, a draft in the intake form: the photo is linked there, and the register has no such farmer",
   val("SELECT record_image_document_id FROM g2p_intake_form_farmers WHERE internal_record_id = %s", F[102]) == D[102]
   and val("SELECT count(*) FROM g2p_register_farmers WHERE internal_record_id = %s", F[102]) == 0)

code, out = script("verify", "--run", str(run))
s = json.loads((run / "summary.json").read_text())["verify"]
ok("verify passes: 2 linked, 1 kept, 1 without a Gen2 photo",
   code == 0 and "Verify passed" in out and (s["linked"], s["kept_gen2"], s["no_gen2_photo"], s["failed"]) == (2, 1, 1, 0))

# --- damage in Gen2 and Garage, found by verify, repaired by link and upload
q.execute("UPDATE g2p_register_farmers SET record_image_document_id = NULL WHERE internal_record_id = %s", (F[101],))
s3.delete_object(Bucket="documents", Key="farmer-profile/photo/102.jpg")
q.execute("INSERT INTO g2p_registry_documents VALUES ('stray', 'farmer-profile/photo/999.jpg', 'documents', '999.jpg', 'x', now())")
code, _ = script("verify", "--run", str(run))
rep = {r["partner_id"]: r for r in csv.DictReader((run / json.loads((run / "summary.json").read_text())["verify"]["report"]).open())}
ok("verify finds the lost link, the missing object and the stray document",
   code == 1 and "record_image_document_id is empty" in rep["101"]["problems"]
   and "not in Garage" in rep["102"]["problems"] and rep[""]["gen2_document_id"] == "stray")
q.execute("DELETE FROM g2p_registry_documents WHERE document_id = 'stray'")
code, _ = script("link", "--run", str(run))
ok("link puts the lost link back, and does not link the photo missing in Garage",
   code == 1 and pm(101) == "linked" and pm(102) == "missing")
script("upload", "--run", str(run)); code, _ = script("link", "--run", str(run))
code2, _ = script("verify", "--run", str(run))
ok("after upload, link and verify are clean again", code == 0 and code2 == 0)

# --- another Gen2 document on the photo's key: link's own check, as the registry has no unique key to stop it
photo_of = lambda pid: val("SELECT record_image_document_id FROM g2p_register_farmers WHERE internal_record_id = %s", F[pid])
q.execute("UPDATE g2p_register_farmers SET record_image_document_id = NULL WHERE internal_record_id = %s", (F[101],))
q.execute("DELETE FROM g2p_registry_documents WHERE document_id = %s", (D[101],))
q.execute("INSERT INTO g2p_registry_documents VALUES ('squatter', 'farmer-profile/photo/101.jpg', 'documents', '101.jpg', 'staff', now())")
code, _ = script("link", "--run", str(run))
ok("link does not link a photo whose key another Gen2 document uses (key_taken, exit 1)",
   code == 1 and pm(101) == "key_taken" and photo_of(101) is None
   and val("SELECT count(*) FROM g2p_registry_documents WHERE document_store_id = 'farmer-profile/photo/101.jpg'") == 1)
q.execute("DELETE FROM g2p_registry_documents WHERE document_id = 'squatter'")
code, _ = script("link", "--run", str(run))
ok("once the key is free, link links it (exit 0)", code == 0 and pm(101) == "linked" and photo_of(101) == D[101])

# --- later runs with no Gen2 photo for farmer 101: Gen2 still shows the photo linked from the first run, so
# photo_map keeps its linked row and verify of the first run still passes
import shutil
def later_run(name, change, issue=None):
    later = Path("/out") / name; shutil.copytree(run, later, ignore=shutil.ignore_patterns("photos"))
    rows = [change(r) for r in csv.DictReader((later / "manifest.csv").open())]
    with (later / "manifest.csv").open("w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=HEADER); w.writeheader(); w.writerows(r for r in rows if r)
    if issue:
        with (later / "issues.csv").open("a", newline="") as f:
            csv.writer(f).writerow(issue)
    return later
from gen1_photos.manifest import HEADER
no_photo = lambda r: {**r, **(dict(object_key="", file="", content_type="", size="0", md5="", sha256="", width="0",
                                    height="0") if r["partner_id"] == "101" else {})}
for name, change, issue, status in (
        ("later-cannot-shrink", no_photo, None, "no_gen2_photo"),
        ("later-not-exported", lambda r: None if r["partner_id"] == "101" else r,
         (101, man[101]["farmer_id"], man[101]["attachment_id"], "checksum_mismatch", "stored 0, read 1"), "not_exported")):
    later = later_run(name, change, issue)
    code, _ = script("link", "--run", str(later))
    rep = {r["partner_id"]: r for r in csv.DictReader((later / json.loads((later / "summary.json").read_text())["link"]["report"]).open())}
    code2, _ = script("verify", "--run", str(run))
    ok(f"a later run where 101 is {status} (exit 0) keeps photo_map's linked row, and verify of the first run passes",
       code == 0 and rep["101"]["status"] == status and pm(101) == "linked" and photo_of(101) == D[101]
       and val("SELECT garage_key FROM migration.photo_map WHERE partner_id = 101") == "farmer-profile/photo/101.jpg"
       and code2 == 0)

r = subprocess.run([sys.executable, "photos_to_garage.py", "link", "--run", str(run)], capture_output=True, text=True,
                   env={**os.environ, "GARAGE_BUCKET": "photos"})
ok("link refuses a bucket Gen2 does not read photos from (exit 2)", r.returncode == 2 and "documents" in r.stderr)
r = subprocess.run([sys.executable, "photos_to_garage.py", "verify", "--run", str(run)], capture_output=True, text=True,
                   env={**os.environ, "GARAGE_BUCKET": "photos"})
ok("verify refuses it too (exit 2)", r.returncode == 2 and "documents" in r.stderr)

print(f"\n{sum(res)}/{len(res)} checks passed")
sys.exit(0 if all(res) else 1)
EOF
