# gen1-photos-to-garage

Moves the farmer profile (Gen1) farmers' photos to Garage. Gen1 does not keep
the photos as files: Odoo stores each one as binary in its database
(`ir_attachment.db_datas`). This tool reads that binary, writes it back out as
the image file it was (`.jpg`, `.png`, `.webp`, ...), and uploads two files per
farmer to Garage: a small photo for Gen2 and the untouched original (see
"Two files per farmer"). Then it links each Gen2 photo to its farmer in Gen2
(see "Link").

It only reads Gen1 (a read-only connection) and never deletes anything in
Garage. In Gen2 it writes only the photo's document row, the farmer's
`record_image_document_id` and `migration.photo_map`.

## Layout

```
photos_to_garage.py         the command: run | export | upload | check | link | verify
gen1_photos/
  image.py                  what image a stored value holds (format, base64), and shrinking it
  source.py                 export: Gen1's database -> image files + manifest
  garage.py                 Garage: listing, parallel upload, check
  manifest.py               the run folder's files
  link.py                   link and verify: Garage -> Gen2 document -> the farmer's photo
tests/                      unit tests, test_export.py (export on a test database), test_local.sh (end to end)
deploy/job-production.yaml  example: the photos of Gen1 production, beside Odoo, reading its filestore
dev/                        local testing only:
  seed_sample_farmers.py    sample farmers with photos in a local farmer profile
  sample-images/            the photos it uses by default
  demo.sh                   seed + run + check + proof, in one command
  prove.py                  independent proof of a run (writes proof.html)
```

## Where Gen1 keeps a photo

`res.partner.image_1920` is an attachment field: the photo is a row in
`ir_attachment` with `res_model = 'res.partner'`, `res_field = 'image_1920'`
and `res_id` the farmer. The rows for `image_1024` down to `image_128` are
copies Odoo resized from it. They are not taken, with one exception:
`--resized-when-no-original` gives a person who has no `image_1920` Odoo's
`image_1024` copy instead, the largest Gen1 still has (listed in `resized.csv`;
off unless asked).

| Stored as | Where | What the tool does |
|---|---|---|
| Raw image bytes in the database (`ir_attachment.location=db`: Gen1 staging, registry-development) | `db_datas` | written to a file as they are |
| Base64 text in the database, with or without a `data:image/...;base64,` prefix | `db_datas` | decoded, then written |
| A file in Odoo's filestore (Odoo's default: **Gen1 production keeps every photo there**) | `store_fname` | read from `--filestore`, then written |

Measured in Gen1 production on 10 Dec 2026 (read only): every one of the
2.8 million photo rows (the original and Odoo's four copies) is in the
filestore, none in the database. 560,375 active people have an original:
14.3 GB in all. About 3,000 people have Odoo's copies but no original
(565,731 `image_1024` rows, 562,695 `image_1920`). So a production run needs
`--filestore` (see "Gen1 production" below).

Before writing anything, the tool checks each photo against Odoo's own
`checksum` (SHA-1). The format is taken from the file's first bytes, not from
the stored `mimetype`. That format gives the extension and the `Content-Type`
in Garage. A photo that fails a check is not exported. It is listed in
`issues.csv` as `checksum_mismatch`, `not_an_image`, `empty` or `no_data`.

The farmers are the ones the migration takes (`farmer_profile/source.py`):
registrants that are people, archived ones included (they are loaded ARCHIVED).

## Two files per farmer

Gen2 keeps one photo per farmer and shows it by scaling the whole file down to
120-160 px, so it expects small photos: its photo widget saves a JPEG of at
most 750 px and 100 KB, and the DCI lookup leaves out any photo over 2 MB.
Gen1's `image_1920` can be 1920 px and any size. So each farmer gets:

| Object | What | Used for |
|---|---|---|
| `<PHOTO_PREFIX><id>.jpg` | the Gen2 photo: JPEG, longest side at most 750 px, at most 100 KB | the farmer's `record_image_document_id`, by `link` |
| `<ORIGINAL_PREFIX><id>.<ext>` | the Gen1 original, byte for byte | the archive: not shown in Gen2, found through the manifest |

The Gen2 photo is made by scaling the original down in one go (no crop,
so a face that is not centred is not cut off; Gen2's own widget crops to 4:5).
It goes through these steps: apply the EXIF rotation, flatten any transparency
onto white, scale to 750 px at most, save as JPEG at quality 82, and lower the
quality (then the size) until it is at most 100 KB. Every Gen2 photo is encoded
again, even a JPEG that already fits, so it carries no EXIF or XMP data (GPS
position, camera, dates): the Gen2 photo is sent to other systems through DCI.
The original keeps its metadata, in the archive. An image Pillow cannot open (SVG, HEIC, a damaged file) is listed
in `issues.csv` as `cannot_shrink`. Its original is still archived, so nothing is
lost, but the farmer gets no Gen2 photo: its manifest row has an empty
`object_key`, and `link` leaves `record_image_document_id` empty.

Older photos (replaced before the migration) are only in Gen1's change log. They
belong to the history archive, not here.

## Set up

Python 3.10 or later:

```sh
pip install -r requirements.txt
```

Settings come from the environment. The names match the rest of the repository:

| Name | What |
|---|---|
| `SOURCE_DSN` | Gen1's database, libpq form. Best with a read-only user |
| `TARGET_DSN` | Gen2's registry database, for `link` and `verify` (libpq, `postgresql://` or `postgresql+psycopg2://`) |
| `GARAGE_ENDPOINT` | e.g. `http://<GARAGE_IP>:3900` |
| `GARAGE_ACCESS_KEY_ID`, `GARAGE_SECRET_ACCESS_KEY` | a Garage key with read and write on the bucket |
| `GARAGE_REGION` | default `us-east-1` (see `minio-to-garage/README.md`, "Region") |
| `GARAGE_BUCKET` | default `documents`, Gen2's documents bucket |
| `PHOTO_PREFIX` | key prefix of the Gen2 photos, default `farmer-profile/photo/` |
| `ORIGINAL_PREFIX` | key prefix of the originals, default `farmer-profile/photo-original/` |

## Use

```sh
python photos_to_garage.py run                          # export + upload every photo
python photos_to_garage.py run --ids 12 40              # only these Odoo partner ids
python photos_to_garage.py run --limit 100              # a first try
python photos_to_garage.py check --run out/photos-<date-time>
```

The two halves can also run on their own, for example to look at the files
before anything goes to Garage:

```sh
python photos_to_garage.py export                       # files + manifest only
python photos_to_garage.py upload --run out/photos-<date-time>
```

`--filestore <Odoo data dir>/filestore/<database>` is needed for photos kept in
the filestore, not in the database: every photo in Gen1 production. Without it,
such photos are listed as `no_data`. `--resized-when-no-original` takes Odoo's
1024 copy for a person with no original (see above). `--workers` (default 16)
sets the number of parallel uploads.

### Gen1 production

Gen1 production keeps its photos in Odoo's filestore, on the Odoo
deployment's data volume (`ati-fp-odoo`, namespace `prod`). The farmer profile
image keeps Odoo's data in `/bitnami/odoo/data`, so the filestore of the
database `socialregistrydb` is `<volume>/data/filestore/socialregistrydb`. The
tool reads it, never writes to it. Two ways to give it to the tool:

- **A Job beside Odoo** that mounts Odoo's volume read only:
  `deploy/job-production.yaml` is an example. Fill in the volume's claim name,
  which `kubectl -n prod get deploy ati-fp-odoo -o jsonpath='{.spec.template.spec.volumes}'`
  shows. If the volume can be mounted by one node only (ReadWriteOnce), the
  Job has to run on Odoo's node.
- **A copy of the filestore** on the machine that runs the tool (only the
  files the photo rows name are read).

Disk for the run folder: the originals (14.3 GB on 10 Dec 2026) plus at most
100 KB per farmer for the Gen2 photos, so up to about 70 GB for 560,000
farmers. See "Disk space and personal data" below.

### The run folder

Each `export` or `run` creates `out/photos-<date-time>/` (`--out` or
`REPORT_DIR` to change `out`):

| File | What |
|---|---|
| `photos/<object key>` | the image files, exactly as uploaded: the Gen2 photo and the original |
| `manifest.csv` | one row per photo: Odoo partner id, `farmer_id`, attachment id, `gen2_farmer_id`, `document_id`, the Gen2 photo's object key, content type, size, MD5, SHA-256, where it was stored, whether it was base64, the same for the original (`original_*`), and the Gen2 photo's width and height. `check` covers both files |
| `issues.csv` | the photos not exported, and why; and `cannot_shrink`: the original archived, with no Gen2 photo |
| `upload-<date-time>.csv`, `check-<date-time>.csv` | the result of each upload and check |
| `summary.json` | the counts of each step |

**Disk space and personal data.** `export` and `run` both write every photo to
the run folder before or while it is uploaded: each farmer's original and its
Gen2 photo (at most 100 KB). Before a full run, check that the disk has room for
the total size of the photos in Gen1 plus about 100 KB per farmer, for example:

```sql
SELECT pg_size_pretty(sum(a.file_size)), count(*)
  FROM ir_attachment a JOIN res_partner p ON p.id = a.res_id
 WHERE a.res_model = 'res.partner' AND a.res_field = 'image_1920'
   AND p.is_registrant AND NOT p.is_group;
```

The run folder holds every farmer's photo, so it is personal data: run it on a
machine and disk meant for that, give the folder the same access rules as the
databases, and delete `photos/` once `check` has passed (keep `manifest.csv`,
`issues.csv` and the summaries: `link`, `verify` and the sign-off use them).

`gen2_farmer_id` is the `internal_record_id` that `migrate.py` gives the
farmer: uuid5 of `farmer-profile/farmer/<odoo id>`. `document_id` is a fixed
id for the photo: uuid5 of `farmer-profile/photo/<odoo id>`. `link` uses
these two (see "Link").

### Speed

- `run` is one pass: each photo goes from the database to its file and is
  uploaded from memory straight away, in parallel (`--workers`, default 16).
  At most twice that many photos are held in memory at a time.
- The database is read through a server-side cursor, 500 rows at a time.
- What Garage already has comes from one listing (1,000 keys per request),
  not a request per photo.

### Safe to run again

- Object keys are fixed: `<PHOTO_PREFIX><Odoo partner id>.jpg` and `<ORIGINAL_PREFIX><Odoo partner id>.<ext>`.
- The shrunk photo is the same on every run with the same Pillow version. After a Pillow upgrade it may differ by a few bytes: `upload` then reports it as `different`.
- `upload` skips an object that is already in Garage with the same size and
  MD5. A stopped upload just needs to be run again.
- Every upload is sent with `Content-MD5`, so Garage refuses it if a byte
  changed on the way, and the ETag Garage returns is checked against the MD5.
- `upload` never replaces an object that differs. It reports the object as
  `different`. If the photo changed in Gen1 since the last run, export again
  and upload with `--overwrite`.

Exit code: 0 = clean, 1 = issues (see `issues.csv`, or the upload / check
CSV), 2 = setup error.

## Link

After the database migration (`migrate.py`) has loaded the farmers, and after
`check` has passed, `link` gives each farmer its Gen2 photo:

```sh
python photos_to_garage.py link --run out/photos-<date-time> --dry-run   # what it would do; writes nothing
python photos_to_garage.py link --run out/photos-<date-time>             # do it (safe to run again)
python photos_to_garage.py verify --run out/photos-<date-time>           # check it (must pass)
```

For each row of the run's `manifest.csv` that has a Gen2 photo, it writes in Gen2:

| Gen2 | Value |
|---|---|
| `g2p_registry_documents` | `document_id` = the manifest's `document_id`, `document_store_id` = the Gen2 photo's object key, bucket `documents`, `source_filename` = `<odoo id>.jpg`, `created_by` = `farmer-profile-migration`, `created_at` = when Gen1 last wrote the photo (`odoo_write_date`) |
| `g2p_register_farmers.record_image_document_id` (a draft farmer: `g2p_intake_form_farmers`) | that `document_id`, on the farmer whose `internal_record_id` is the manifest's `gen2_farmer_id` |
| `migration.photo_map` | one row per photo: the Gen1 attachment, the Gen2 farmer and document, the Gen2 photo and the original in Garage, and a status |

That is how Gen2 itself keeps a photo, whichever way it comes in: a photo
uploaded in the staff portal (the staff API's document route, bucket
`documents` by default) and one from the ODK import are each stored in the
`documents` bucket, with one `g2p_registry_documents` row, and the farmer's
`record_image_document_id` names that row. `farmer-registry`'s
`docker/db-seed/load_sample_data.py` goes through the staff API to the same
result. The staff portal shows the photo from `record_image_document_id`
(the API turns it into `record_image_url`), and the DCI response sends its
bytes to Crop and Livestock. The register's `has_image` flag is not read for
either, so it is left as it is. Writing the rows directly, as
`minio-to-garage/map_documents.py` does for the documents, avoids sending
every photo through the staff API a second time.

`link` takes the farmer's Gen2 id from `migration.migrated_record`, and checks
that it is the manifest's. It links a photo only when the object is in Garage
with the manifest's size and MD5, so a photo is never linked before it is
uploaded. It locks each batch of farmers while it writes, and never replaces
a photo that is already set in Gen2 (`kept_gen2`): a photo taken in Gen2
after the migration is newer. A rerun changes nothing that is already right,
and links what was not linked before. A later run that has no Gen2 photo for a
farmer already linked (`no_gen2_photo`, `not_exported`) leaves that farmer's
`linked` row in `migration.photo_map`: Gen2 still shows that photo. `migrate.py` never writes over
`record_image_document_id` when it brings later changes from farmer profile
(`farmer_profile/fieldmap.py` marks it as set after the load).

`migration.photo_map` is in `deploy/migration-schema.sql`. `link` creates it
from that file when it is missing, if its user may; otherwise a DBA runs the
file once (running it again is safe). The Garage bucket must be `documents` for `link` and `verify`
(`GARAGE_BUCKET`): Gen2 shows and shares a farmer's photo only from there.

Statuses in `migration.photo_map` and in the run's `link-<date-time>.csv`:

| Status | Meaning | Linked |
|---|---|---|
| `linked` | The farmer's `record_image_document_id` is this photo | Yes |
| `no_gen2_photo` | `cannot_shrink`: only the original is archived, the farmer has no photo | No, by decision |
| `not_exported` | The export could not read the photo (`issues.csv`): nothing in Garage | No, by decision |
| `kept_gen2` | The Gen2 farmer already has another photo, set in Gen2: kept, whatever state the migrated photo is in | No, by decision |
| `not_migrated` | The farmer is not in `migration.migrated_record`, `g2p_register_farmers` or (a draft farmer) `g2p_intake_form_farmers` | No: migrate it, then `link` again |
| `id_mismatch` | `migrated_record` gives another Gen2 id than the manifest | No: to look into |
| `missing` | The Gen2 photo is not in Garage | No: `upload`, then `link` again |
| `differs` | The object in Garage is not the manifest's (size or MD5) | No: export and upload again |
| `key_taken` | Another Gen2 document already uses the object key | No: to look into |
| `doc_differs` | A Gen2 document with this id points at another object | No: to look into |

`link` exits 1 while any photo has one of the last six statuses, and 0 when
every one is linked or out of scope by decision.

`verify` reads Gen2 and Garage only. For every manifest row with a Gen2 photo
it checks that the farmer's `record_image_document_id` is the photo's
`document_id` (or Gen2's own photo, for `kept_gen2`), that the document row
points at the object key in the bucket `documents`, that Garage has the object
with the manifest's size and MD5, that it is under the 2 MB the DCI response
sends, and that `photo_map` says `linked`. It also lists any Gen2 document
under `PHOTO_PREFIX` that neither the manifest nor `photo_map` names. It writes
`verify-<date-time>.csv` (`PASS`, `KEPT`, `NO_PHOTO`, `FAIL` per photo) and
exits 1 on any `FAIL`.

To find a farmer's photo and its original:

```sql
SELECT partner_id, farmer_id, functional_record_id, gen2_document_id, garage_key, original_key, status
  FROM migration.photo_map WHERE functional_record_id = 'FR-...';
```

## Tests

```sh
python -m pytest gen1-photos-to-garage/tests   # unit tests; test_export.py too when TEST_PG is set
./gen1-photos-to-garage/tests/test_local.sh     # end to end, Docker: 50 checks
```

`test_export.py` runs `export` on a test database it makes and drops
(`gen1_photos_test`, on the PostgreSQL that `TEST_PG` names, as `tests/db`
does): photos in the filestore and in the database, archived people, and
`--resized-when-no-original`.

`test_local.sh` uses `postgres:16`, `dxflrs/garage:v2.1.0` and
`python:3.12-slim`. It needs no real data, and it removes its containers when
it finishes. Its last part runs `link` and `verify` on a Gen2 database with
the tables and columns `link` uses.

### Trying it on a local farmer profile

With the farmer profile running locally (Odoo on `localhost:8069`, database in
the `fp-db` container) and Docker:

```sh
./dev/demo.sh               # with dev/sample-images
./dev/demo.sh DIR           # with the images in DIR
```

It seeds one sample farmer per image (`dev/seed_sample_farmers.py`), starts a
throwaway Garage, runs `photos_to_garage.py run` and `check`, then
`dev/prove.py`. The proof shares no code with the tool: PostgreSQL hashes each
stored photo itself, every object is downloaded back from Garage, opened as an
image and matched to the original file. The run folder, with `proof.html`,
is copied to `out/`.

The seeder sets `ir_attachment.location=db` first, so the photos are stored in
the database, as in Gen1 prod. The local stack has no ID generator, so it also
gives each farmer a 10-digit `unique_id`; Odoo then computes
`farmer_id = "FR-" + unique_id` itself.
