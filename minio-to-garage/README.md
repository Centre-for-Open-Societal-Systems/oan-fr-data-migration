# fp-garage-move

Move the farmer profile documents (land certificate images, bucket `documents`)
from MinIO (172.16.16.231) to Garage, link each one to its Gen2 record, and check
that nothing was lost.

It runs in two parts:

- **Part A, copy** (`move_to_garage.sh`): copies the bucket to Garage under the
  same keys, and compares every file. It never deletes anything and never changes
  MinIO (except `copyback`, which is for a rollback and never replaces a newer file in MinIO).
- **Part B, record mapping** (`map_documents.py`): after the database migration,
  registers each copied file as a Gen2 document under its MinIO key, links it to
  its land or farmer, and keeps the old MinIO reference (the Gen1 `storage_file`
  id) in a document map, so every document can be validated against its record.

## Files

| File | What it is |
|---|---|
| `move_to_garage.sh` | Part A: the copy script (rclone wrapper) |
| `map_documents.py` | Part B: document map, Gen2 links, type fix, validation, evidence |
| `rclone.conf.example` | The two storage connections, without keys (both parts use them) |
| `.env.example` | Part B's database settings |
| `test_local.sh` | Tests Part A against MinIO and Garage in containers (2,000 test files) |
| `test_map_documents.sh` | Tests Part B against Postgres, MinIO and Garage in containers |
| `test_gen2_client.sh`, `test_fp_clients.py` | Test that the Gen2 registry, the farmer profile (Odoo) and the ODK import service work with Garage |

## Set up (on the Garage server)

1. Install rclone 1.59 or later (the official binary; the Ubuntu package can be too old).
2. `cp rclone.conf.example rclone.conf`, fill in the keys, `chmod 600 rclone.conf`.
3. For Part B: Python 3.10 or later with `boto3` and `psycopg2`;
   `cp .env.example .env`, fill in, `chmod 600 .env`.

`rclone.conf`, `.env` and `logs/` are git-ignored: keys never go into the repo.

## Part A: copy

```
./move_to_garage.sh size            # files and bytes in MinIO and Garage
./move_to_garage.sh list            # every MinIO object: key, size, date, type (the baseline)
./move_to_garage.sh copy            # copy every document (safe to stop and run again)
./move_to_garage.sh check           # compare every file: name, size, MD5
./move_to_garage.sh catchup 48      # copy only files added in the last 48 hours
./move_to_garage.sh copyback 24     # ROLLBACK ONLY: files added to Garage in the last 24 h back to MinIO
```

Order during the move: `size` and `list` (baseline) → `copy` (off-hours) → `check`
(must show 0 missing, 0 different) → `catchup` once a day until the switch → on
switch day: `catchup`, switch the farmer profile to Garage, `catchup` again, final `check`.

`copyback` asks for `yes` first (or `YES=1`). It copies the files added to Garage in
the last HOURS that MinIO does not have, and the ones written again in Garage under
the same key after the switch (rclone `--update`: only when Garage's version is
newer). It never replaces a file that is newer in MinIO, and never deletes.

The copy never replaces a file that is newer in Garage (rclone `--update`), so the
`catchup` after the switch cannot overwrite a document the farmer profile has
already written to Garage. Before the switch this changes nothing: Garage only has
what was copied from MinIO. After the switch, the final `check` lists such a file
as different; that is expected, and the Garage version is the one to keep.

Options (environment): `BWLIMIT=50M` to slow the copy if MinIO gets slow for users,
`TRANSFERS` / `CHECKERS` (default 32 / 64), `BUCKET` (default `documents`).

## Part B: record mapping

Runs after the database migration (it reads `migration.migrated_record`) and after
the copy. Gen1 and MinIO are only read.

```
python map_documents.py plan              # the document map, with a status per reference; writes nothing
python map_documents.py apply             # register and link the rows with status ok (safe to run again)
python map_documents.py fix-types         # each linked Garage object gets the type Gen1 recorded, where it differs
python map_documents.py validate          # every linked document against its record; --sample 100 for DM-10
python map_documents.py evidence FR-...   # one farmer from Gen1 to Gen2: the evidence report for sign-off
```

Order: `plan` → resolve what it lists → `apply` → `fix-types` → `validate`
(must pass) → `evidence` for the sample farmer.

`validate` passes only when every Gen1 reference in scope is linked and correct:
each linked document points at its object in Garage, under the right record and in
its slot, with Gen1's size and SHA-1. `inactive`, `not_migrated` and `orphan` are out of
scope by decision; every other status that is not `ok` fails it until it is resolved
and `apply` is run again. It prints the three groups: linked and checked, out of
scope, still to resolve (`to-resolve.csv`).

**Every document is copied, and linked when it has an owner in Gen2 (decided 11 Dec 2026)**,
whatever its type: PDFs too. A file whose farmer or land was not migrated (`not_migrated`, in
`no-owner.csv`) and one no Gen1 record names (`orphan`) are copied and not linked: that does
not fail `validate`. If the owner is migrated later, run `apply` again.

`plan` and `validate` print the files that are not images by type (`Not images, by type:
application/pdf 3`), and list in `review.csv` those Gen2 would not take from an upload (not an
image or a PDF, over 5 MB, or empty): open one in Gen2 to see that it shows. A file Gen1 saved
without a type (none, or `application/octet-stream`) is judged by its first bytes: a JPEG, PNG,
WebP or PDF gets that type, set in Garage by `fix-types`.

`fix-types` keeps each object's metadata, rclone's saved file date included, so a
later `catchup`, `--update` or `copyback` still compares the file's own date.

A farmer's file keeps the slot it was linked to on every later run. Only a file
never linked takes a slot: the first free one of its category. So a file's slot
does not move when another file's status changes (a catchup brings a missing
file, a file is archived in Gen1).

What `apply` writes in Gen2, and nothing else:

| Gen1 | Gen2 |
|---|---|
| `storage_file` (id, `relative_path`, name, creator, date) | `g2p_registry_documents`: `document_id` = UUID5 of the file id, `document_store_id` = the MinIO key, bucket `documents` |
| `g2p_land_information.land_certificate` | `g2p_register_lands.certificate_storage_id`, or `g2p_intake_form_lands` for a draft farmer (and `certificate_provided` = true, as the database migration and Gen2 set it for a land with a file) |
| `storage_file.registrant_id` (the farmer's documents) | `g2p_register_section_documents`, or for a draft farmer (in the farmer intake form) `g2p_intake_section_documents` on its submission; section `farmer_documents`: tag *Land Certificate* to slots `land_document_1..5`, other files to `other_document_1..5` |
| — | `migration.document_map`: one row per Gen1 reference, with the old and new reference |

`migration.document_map` is defined in `deploy/migration-schema.sql`, with the database
migration's tables. `apply` creates it from that file when it is missing, if its user may;
otherwise a DBA runs the file once (running it again is safe).

A Gen2 land that already has another certificate is not changed: the row is
reported (`kept_gen2`). Slots held by documents added in Gen2 are left alone.

Statuses in the document map:

| Status | Meaning | Linked |
|---|---|---|
| `ok` | In Garage, same size as Gen1 | Yes |
| `missing_in_minio` | Gen1 has the file, MinIO does not: list for ATI | No |
| `missing` | In MinIO, not in Garage: run `catchup` | No |
| `differs` | Size in Garage differs from Gen1 | No |
| `not_migrated` | No owner: the land or farmer is not in `migrated_record` | No |
| `inactive` | Archived or marked for deletion in Gen1 | No |
| `over_slots` | No free slot left in the file's category (Gen2 shows 5 per category) | No |
| `orphan` | A MinIO object no Gen1 file names (in `orphans.csv`) | No |

Each run writes a folder under `logs/`: `document-map.csv`, `to-resolve.csv`,
`orphans.csv`, `review.csv`; `validate.csv`, `no-owner.csv` and `not-in-map.csv`; `fix-types.csv`; and the
evidence report `logs/<time>-evidence-<FR id>.txt`.

Exit code (both parts): 0 = clean, 1 = something missing, different or to resolve, 2 = setup error.

## Region

Garage must use `s3_region = "us-east-1"`: the Gen2 registry's storage client
(minio-py) only works with that region against Garage. The farmer profile's
storage backend region changes from eu-west-2 to us-east-1 at the switch
(back to eu-west-2 on rollback). `test_gen2_client.sh` shows this.

## Tests

Need Docker. Images are pinned: `minio/minio:RELEASE.2025-04-22T22-12-26Z`,
`dxflrs/garage:v2.1.0`, `rclone/rclone:1.68.2`, `postgres:16`. Docker Hub no
longer serves the MinIO release: `MINIO_IMG=minio/minio:latest` uses another.

```
./test_local.sh                     # Part A: 19 checks
PYTHON=<python with boto3 and psycopg2> ./test_map_documents.sh   # Part B: 48 checks
PYTHON=<python with minio==7.2.15> \
FP_PYTHONS="<python with boto3==1.15.18> <python with boto3==1.35.36>" \
REGION=us-east-1 ./test_gen2_client.sh
```

All clean up their containers when they finish.
