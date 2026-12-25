# Farmer Profile to Farmer Registry Migration

Moves the farmer profile registry (Odoo, `g2p_ati`) into the Farmer registry
(OpenG2P Registry 1.2, `farmer-registry`): farmers, households and their
members, phone numbers, lands and crops. The migration reads farmer profile's
database read-only and writes the registry's register tables directly through
the registry's own models. It does not go through the intake forms, which need
two approvals per record.

> **Safety model:** the source connection is explicitly read-only, target writes
> are transactional and idempotent, dry runs are rolled back, and an independent
> verification command compares migrated records with the source.

This repository holds only the migration. It runs on the registry that is
already deployed: its image is built on the registry's staff-api image, which
has the Farmer extension installed. All it takes is addresses: farmer
profile's database, the registry's database, and the Master Data Service.

| Program | What it does |
|---|---|
| `migrate.py` | Migrates in batches: Python prepares the rows, SQL loads them, or `--sql-out` writes them to a file to review and run with psql. Queues what the registry generates afterwards. Writes the log, summary and Excel report. |
| `verify.py` | Checks the registry against farmer profile and writes its own log and Excel report; exits 1 if a check fails |
| `health.py` | Measures the health of the migration: where every Gen1 record went, what is wrong, whether it can be traced. Writes `health-report.xlsx` |
| `history.py` | Brings farmer profile's record history into the registry, after `migrate.py`: versions, and farmer profile's change log archived. See [Record history](#record-history) |

The order to run them in, for the first load and for later ones: [Running the
migration, start to finish](#running-the-migration-start-to-finish).

## Quick start (local)

```sh
cd ~/farmer-registry-migration-db-to-db

./run.sh setup        # once: starts the local Master Data and an empty registry database
./run.sh dry-run      # migrate everything, then roll back: nothing is kept
./run.sh migrate      # migrate everything for real
./run.sh verify       # check the result
```

The other steps:

```sh
./run.sh sql          # write migration.sql instead of loading
./run.sh apply        # run the latest migration.sql on the registry database
./run.sh fresh        # reset + migrate + verify in one go
./run.sh health       # how healthy the migration is: health-report.xlsx
./run.sh status       # how far the migration is, and what is open
./run.sh summary      # show the latest migrate and verify summaries again
./run.sh report       # open the latest Excel report
./run.sh reset        # empty the registry database
./run.sh test         # run the tests
./run.sh help         # list all of these
```

- **Picking farmers:** every farmer is migrated unless you pick some, e.g.
  `./run.sh dry-run --limit 10` or `./run.sh migrate --ids 12 40`. Options of
  `migrate.py`, such as `--workers 2` or `--batch-size 200`, pass straight
  through.
- **No exports needed:** if `MDS_API_URL` isn't set, `run.sh` uses the local
  Master Data that `setup` starts. Settings in `.env` (see `.env.example`) are
  also read.
- **Latest run:** `apply` and `summary` pick the latest run folder for you.
- **Low-level runner:** `dev/py.sh` runs `migrate.py` or `verify.py` with any
  arguments, e.g. `dev/py.sh migrate --all --dry-run`.

What you need on the machine is under "Run it locally" below. For a server,
see "Deploy".

## Running the migration, start to finish

For a real environment (staging, production). Each step is one run of the
image: one Job with these `args` (`deploy/job.yaml`; delete the Job before the
next step), or `docker run ... <image> <args>` (see [Deploy](#deploy)).
Locally, see [On a laptop](#on-a-laptop) below.

The files are the exception: steps 2a and 6a copy and link the documents, land
certificates and farmer photos with their own tools, run where those tools are
set up, not as a Job of the image.

### Before the first run

- **The image**, built on the staff-api image the registry runs (see
  [Deploy](#deploy)).
- **The settings**: `SOURCE_DSN`, `TARGET_DSN`, the four `MDS_` settings and
  `AUDIT_DSN` (see [Deploy](#deploy) and `.env.example`).
- **Gen2 as the migration expects it**: no farmers of its own (see
  [Farmer IDs](#farmer-ids)).
- **The registry's scheduler.** Gen2 gives out household numbers from a scheduled
  job, `functional_id_allocation_beat_producer`, which runs in the registry's
  Celery beat deployment (`celeryBeat` in its Helm chart). Find its name and
  how many replicas it runs, to pause it and start it again:
  ```sh
  kubectl -n <namespace> get deploy | grep -i beat
  ```
- **The file tools**, for steps 2a and 6a:
  - documents and land certificates: `minio-to-garage/`, set up on the Garage
    server (rclone and its `rclone.conf`; for `map_documents.py`, Python with
    `boto3` and `psycopg2`, and its `.env`). See `minio-to-garage/README.md`.
  - farmer photos: `gen1-photos-to-garage/`, on a machine that reaches Gen1's
    and Gen2's databases and Garage, with disk room for every photo and the
    access rules of personal data. See `gen1-photos-to-garage/README.md`.
  - Both write to the Garage bucket `documents`: Gen2 shows a farmer's files
    only from there.

### While it runs

Every run, the first and the later ones, assumes these three. They are what
keeps the migration's locks out of anyone's way (issue 71):

- **Gen2 is closed to staff** from step 3 to step 8. A staff save during an
  update run can deadlock with it (then one of the two fails), and a draft
  farmer's submission a person is saving can be rewritten under them.
- **One step at a time**, in the order below: never two steps, or two of the
  tools (`migrate.py`, `verify.py`, `health.py`, `history.py`, the photo and
  document tools), at once. The photo linker and an update run lock the same
  farmers, and `health.py` measures a registry half loaded.
- **Farmer profile users are asked to stay out** while the steps run. Farmer
  profile stays up; `health.py` reads it in one long transaction, which keeps
  its database from cleaning up what changes meanwhile.

Should something hold a lock anyway, a statement waits `MIGRATION_LOCK_TIMEOUT`
(30 s), then fails. `migrate.py` tries the batch again after 2, 10 and 30 seconds
(`MIGRATION_RETRY_DELAYS`), then stops with exit code 1 and a
`lock timeout` at the end of its log: find who holds the lock, and run it again.
Each of the migration's connections has a name in `pg_stat_activity`
(`application_name`): `farmer-profile-migrate`, `-history`, `-health`,
`-verify`, and `farmer-profile-migration-lock` for the run lock:

```sql
SELECT pid, application_name, state, wait_event_type, pg_blocking_pids(pid), left(query, 80)
  FROM pg_stat_activity WHERE datname = current_database();
```

### The first load

| # | Step | Run | Go on when |
|---|---|---|---|
| 1 | Try it | `migrate.py --limit 100 --dry-run` | The report and its issues hold nothing unexpected. Nothing is kept |
| 2a | Copy the files to Garage | Documents and land certificates, on the Garage server: `./move_to_garage.sh size`, `list`, `copy`, `check`, then `catchup 48` once a day until the switch (see "The switch" below). Farmer photos: `photos_to_garage.py run` (with `--filestore`: Gen1 production keeps every photo in Odoo's filestore, see `gen1-photos-to-garage/README.md`, "Gen1 production"), then `check --run out/photos-<date-time>` | Both `check`s show nothing missing or different. Days before the window: nothing in Gen2 changes |
| 3 | Pause Gen2's number allocation | `kubectl -n <namespace> scale deploy/<beat deployment> --replicas=0`, then on the registry's database: `SELECT count(*) FROM g2p_functional_id_generation_queue WHERE id_allocation_status = 'PROCESSING';` | The count is 0. Every scheduled job of the registry waits until step 8 (scores, publishing, file imports): plan the window |
| 5 | Load | `migrate.py --all --no-completion-scores` (the scores are queued in step 8b, after the numbers; a small load can leave the option out) | Exit code 0. With 3, some households failed or are conflicts: see [Stopping, resuming and fixing](#stopping-resuming-and-fixing). With 1, it stopped: the end of its log says why. Run it again after a fix; what is in is skipped |
| 6 | Check the load | `verify.py`, then `health.py` | `verify.py` exits 0, and `health-report.xlsx` has nothing red (see `docs/quality-assessment/reading-the-reports.md`) |
| 6a | Link the files | Documents and land certificates: `map_documents.py plan`, resolve what it lists, `apply`, `fix-types`, `validate`. Farmer photos: `photos_to_garage.py link --run out/photos-<date-time> --dry-run`, then without `--dry-run`, then `verify --run ...`. The two don't depend on each other | `validate` and `verify` exit 0. `link` exits 0 too, or exits 1 only for farmers that are not to be migrated. Then `map_documents.py evidence <FR id>` for the sample farmer |
| 7 | Record history | `history.py plan`, `history.py apply`, `history.py validate` | `validate` exits 0, and `left-out.csv` is read (see [Record history](#record-history)) |
| 8 | Start the allocation again | For a large load, first raise the speed: round size 1,000 and 4 Celery worker pods (on production in the registry's Helm release, elsewhere `deploy/numbering-window.sh <namespace> raise`; see [`docs/production-run.md`](docs/production-run.md)); then `kubectl -n <namespace> scale deploy/<beat deployment> --replicas=<as before>` | No farmer or household has a `TEMP-` placeholder left: each farmer has a Gen2 Farmer ID (`FR-` and 10 digits), each household its number (`HH-`). Don't wait for the queue's status: Gen2 leaves many requests `PROCESSING` after giving the number. About an hour for production with these settings |
| 8b | Queue the completion scores | `migrate.py --finalize-only`, 15 minutes after the last `TEMP-` placeholder has gone (until then a number request Gen2 took may still be running, and the queueing refuses: run it again) | Exit code 0. Only the scores are queued: a record with its number is not queued again. Gen2 can open to staff; the scores are computed while it is used, about 15 hours for production |
| 9 | Check again | `health.py`, once no score row is `PENDING` and "Completion scores waiting" is 0 (it counts the scores computed, not the status Gen2 leaves) | Nothing red. Run health shows the numbers given out and the scores computed. Then put the speed settings back (`deploy/numbering-window.sh <namespace> restore`, or the Helm override removed) |

Steps 3 to 8 are one window: while allocation is paused, farmers and households
have a `TEMP-` placeholder in Gen2. There are no steps 2 and 4 any more (the Farmer ID
check and reservation): the Gen1 Farmer ID goes to `legacy_farmer_id` only, so
nothing is checked or reserved in Gen2's ID generator (see [Farmer IDs](#farmer-ids)).

Step 6a comes after the load because both tools find each record's Gen2 id in
`migration.migrated_record`, and before step 8 so that a farmer's files are in
place when the registry's workers start again. It writes only the document
rows, the records' links to them (`certificate_storage_id`, the farmer's
document slots, `record_image_document_id`), and `migration.document_map` and
`migration.photo_map`.

**The switch.** Farmer profile keeps writing documents to MinIO until it is
switched to Garage. On switch day: `catchup`, switch farmer profile to Garage,
`catchup` again, then a final `check` (see `minio-to-garage/README.md`). When
the switch falls relative to steps 3 to 8 is still to be agreed: a document
added in farmer profile after the last `catchup` stays in MinIO until the next
one.

### Later runs

While farmer profile is still used, the same steps bring its changes (see
[Changes in farmer profile after the migration](#changes-in-farmer-profile-after-the-migration)):

| # | Step | What differs |
|---|---|---|
| 2a | `./move_to_garage.sh catchup 48` (until the switch); `photos_to_garage.py run`, then `check` | Brings the documents and photos added or changed since. A photo changed in farmer profile is `different` in Garage: upload that run again with `--overwrite` |
| 3 | Pause Gen2's number allocation | |
| 5 | `migrate.py --all` | Updates what changed, sets what is gone inactive, and ends with exit code 3 when households are conflicts: settle them with `--resolve` or `--overwrite` |
| 6 | `verify.py`, `health.py` | |
| 6a | `map_documents.py apply`, `validate`; `photos_to_garage.py link`, `verify` on the new photo run | Links the files of new records and the new files. A file or photo already linked, or set in Gen2, is kept |
| 7 | `history.py apply`, then `history.py validate` | Turns the changes farmer profile logged since into versions |
| 8, 9 | Start the allocation again, `health.py` | |

### On a laptop

`./run.sh` runs the same programs on the local databases (see
[Quick start](#quick-start-local)). Steps 3 and 8 don't apply locally:

```sh
./run.sh migrate
./run.sh verify
./run.sh health
./run.sh history plan      # and apply, validate: needs AUDIT_DSN
```

## Files

### What's in this repository

```
run.sh                    the local commands: setup, dry-run, migrate, sql, apply, verify, ...
migrate.py                the migration: reads, transforms, checks, loads (or writes migration.sql), reports
verify.py                 the verification: checks the registry against farmer profile and Master Data
health.py                 the health report: run it after migrate and verify
history.py                farmer profile's record history: its change log archived, and versions in the registry
farmer_profile/           the migration's code
  source.py                 reads farmer profile (Odoo) read-only: which farmers, and all their data
  transform.py              Odoo rows -> registry rows; every value it can't carry over becomes an issue
  codes.py                  Odoo values -> registry codes (gender, crops, income, land, ...)
  geo.py                    Gen 1 location codes -> Master Data units (one to one), and their hierarchy
  masterdata.py             loads Master Data's code lists and locations; only values it has are kept
  load.py                   runs the registry's hooks in memory, then COPY + INSERT, or writes migration.sql
  finalize.py               queues the functional ids and completion scores the registry generates
  farmer_ids.py             A Gen1 Farmer ID as legacy_farmer_id keeps it
  fieldmap.py               what happens to every farmer profile field, where every registry column comes from
  inventory.py              counts, on both sides, how many records hold each field (for the report)
  report.py                 writes the Excel reports
  summary.py                writes summary.txt
  runlog.py                 the run folder and the log
  verification.py           the checks verify.py runs
  health.py, health_report.py  the health metrics, and their workbook
  tracking.py               the audit and progress tables: what a rerun resumes from
  history.py                the record history: archive, versions, checks
  gen1_log.py               farmer profile's change log: what each logged field is, and its values read
tests/                    tests (./run.sh test)
Dockerfile                the job image, built on the registry's own staff-api image
deploy/job.yaml           runs the image as a one-off Kubernetes Job
deploy/numbering-window.sh  raises Gen2's numbering speed for the window, and puts it back (test, staging)
deploy/migration-schema.sql  the audit and progress tables
deploy/migration-report-schema.sql  the health report's tables
docs/                     technical migration approach; production-run.md: time, batches and workers for production
.env.example              every setting, to copy to .env (.env is never committed)
dev/                      local helpers, used by run.sh
  py.sh                     runs migrate.py or verify.py in the registry's image
  env.sh                    shared settings: which registry, which pack, .env
  target-db.sh              a local, empty registry database (container fr-migration-target)
  create_schema.py          creates the registry's tables in it
  fake-mds.sh, fake_mds.py  a local stand-in for the Master Data Service (container fr-migration-mds)
  test.sh                   runs the tests in the registry's image
```

### What it creates

**A folder per run,** in `out/` locally (`/out` in the image). It's named
`<UTC time>-migrate` or `<UTC time>-verify`, and nothing is overwritten, so
the folders are the record of every run. `out/` is not committed.

| File | Run | Contents |
|---|---|---|
| `summary.txt` | both | The summary printed at the end of the run. For a migration: records read, added and already there; farmer profile fields per status, and how many hold data; registry columns per status, and how many are filled; what was queued after the load; the data that didn't reach the registry; the issues by kind. For a verification: the verdict and every check that didn't pass. |
| `migrate.log` / `verify.log` | both | The full log, also printed: settings (passwords masked), every batch with its counts and time, errors with their traceback, and the summary |
| `summary.json` | both | The same counts, for scripts |
| `migration-report.xlsx` | migrate | Sheets: Health, Summary, Failed households, Conflicts, Updated, Set inactive, Not compared, Issues summary, Issues, Runs, Batches, and the mapping (see "Reports" below) |
| `issues.csv` | migrate | Every issue, of every run so far: a household that failed or is a conflict, a value left out, a record not migrated, or something worth a look. A dry run lists its own only |
| `migration.sql` | migrate with `sql` / `--sql-out` | The load as one SQL transaction, to review and run with psql (`./run.sh apply` locally) |
| `health-report.xlsx` | health | The health metrics: Overview, Reconciliation, Run health, Quality, IDs, the splits, Trend. Counts only |
| `verify-report.xlsx` | verify | Sheets: Summary with the verdict, Checks, Columns (values compared per column), Differences |
| `differences.csv` | verify | Every value that differs (a person's ID as `[redacted]`, here and in the report) |

A person's IDs (Fayda ID, RID, ODK ack IDs, Mavuno Farmer ID, PSUT) are not
written into these files (issue 66): a change to one and a difference in one show
`[redacted]`, and a Fayda ID left out for its length is described by how many
digits it has. `national_id_masked` (twelve `*` and the last four digits) is
shown. Two files do hold them: `migration.sql`, which is the load itself, and
the evidence file `history.py` writes for one farmer on request.

**In the registry database,** written by `migrate` or `apply`, never by a dry
run, `sql` or `verify`:

- **The records:** households, farmers, household members, phone numbers,
  lands and crops in their `g2p_register_*` tables. Its id comes from its Odoo
  record, and `migration.migrated_record` lists it: that table, not
  `created_by`, is what says a record is the migration's. `created_by` is
  farmer profile's user who created the record, and `last_approved_by` /
  `last_approved_at` the user and time of the farmer's last approval there
  (`farmer-profile-migration` when farmer profile has no user, or the farmer
  was never approved).
- **Progress and issues:** the tables of the `migration` schema. See "Stopping, resuming
  and fixing" below.
- **Queued work for the registry's workers:** rows in
  `g2p_functional_id_generation_queue` (Farmer IDs and household numbers, which Gen2's ID worker gives;
  farmer profile's Farmer ID is kept in `legacy_farmer_id`) and
  `g2p_completion_score_computation_queue` (farmer completion scores).

Farmer profile is only ever read.

**Locally, in Docker,** set up by `./run.sh setup`:

| What | Name | For |
|---|---|---|
| Container | `fr-migration-target` | The local registry database (Postgres, port 55440). `./run.sh reset` empties it. |
| Container | `fr-migration-mds` | The local Master Data stand-in |
| Network | `fr-migration` | Joins them. The `fp-db` farmer profile container is attached to it. |
| Volume | `fr-migration-pydeps` | `openpyxl` and `pytest`, installed once |

To remove all of it:

```sh
docker rm -f fr-migration-target fr-migration-mds
docker network disconnect fr-migration fp-db
docker network rm fr-migration
docker volume rm fr-migration-pydeps
```

## Master Data decides what is migrated

Code lists and locations belong to the Master Data Service. The registry
validates coded values against it and builds location hierarchies from it. So
before a run writes anything, it loads every code list and every location from
the Master Data Service, through the registry's own client
(`openg2p_registry_core.helpers.master_data`). Then:

- **Coded values.** A value is migrated only if Master Data has it in that
  column's code list. Which code list a column uses comes from the registry's
  own form metadata (`g2p_register_sections`). A value Master Data doesn't have
  is left empty, and reported as `dropped: not in Master Data (<LIST>)`. A list
  column, such as income sources, keeps the values Master Data has and drops
  the rest.
- **Open text.** Land use, means of acquisition and soil fertility are open
  text in farmer profile. They are kept exactly as they are there: not
  checked against Master Data, and nothing is reported (`codes.OPEN_TEXT`).
- **Locations.** A location is migrated only if its Gen 1 code is a unit ID in Master Data (one to one),
  and its hierarchy is built from Master Data. If the kebele isn't there, the
  record is placed at its woreda, then zone, then region. A land's kebele that
  Master Data doesn't have is left empty.
- **Verify** checks every coded value and every location in the registry
  against Master Data again.

A record migrated while a value was missing keeps that field empty. A rerun
skips households that are already there, so if Master Data gains the value
later, the field isn't filled in.

The settings are the ones the chart's Jobs use:

| Setting | Value |
|---|---|
| `MDS_API_URL` | The Master Data Service, e.g. `http://commons-services-master-data-api` |
| `MDS_TOKEN_URL` | The Keycloak token endpoint |
| `MDS_CLIENT_ID` / `MDS_CLIENT_SECRET` | The registry's confidential client |

Without `MDS_API_URL`, a run refuses to start. The exception is `--pack-only`,
which checks against the country pack instead, for local tests only.
`dev/fake-mds.sh` starts a local stand-in that serves the pack, and it can
leave values out to show what happens to them:

```sh
dev/fake-mds.sh CROP_TEFF,ET04041110        # Master Data without teff and one kebele
./run.sh migrate
```

## Farmer IDs

The migration puts a farmer's Farmer ID from farmer profile in Gen2's
`legacy_farmer_id` only, a draft's too (decided 14 Dec 2026). Gen2's own Farmer
ID (`functional_record_id`, `FR-` and 10 digits) comes from Gen2's ID generator:
at the end of the load the migration queues every register farmer for one, in
bulk, as it queues every household for its number (OpenG2P's "generate a new ID"
in [Functional ID migration: direct import vs intake](https://docs.openg2p.org/products/registry/registry/developer-zone/functional-id-migration-direct-import-vs-intake)).
Until Gen2's ID worker has given it, the farmer shows a `TEMP-` placeholder. A
draft (a submission in the farmer intake form) gets its Farmer ID when the
submission is approved in Gen2. `unique_id` is not migrated: Gen2 has no column for it.

**Any shape.** The Gen1 Farmer ID is kept as farmer profile has it, whatever its
shape (8 digits, `fr-`, no `FR-`), because it can be on cards and in other
systems. Only spaces around it are left out. The health report counts the ones
that aren't `FR-` and 10 digits. One that is not `FR-` and the person's
`unique_id`, or that another person has too, holds nothing back.

**Nothing reserved.** The Gen1 Farmer ID is never used as Gen2's, so nothing is
checked or reserved in Gen2's ID generator, and the load doesn't need its
database. The queueing refuses when a record that has its number also has a
request Gen2 will still take (`PENDING`) or took in the last 15 minutes: the
allocation worker would write over it. A request Gen2 left `PROCESSING` after
giving the number, as it often does, holds nothing back.

### Numbering speed

Gen2's workers take 4 requests from each queue every 20 seconds by default: about
148,000 farmers and households would take 8 to 9 days, and their completion
scores (about 2.76 million) months. For the load window, raise the speed, then
put it back once the queues are empty (see
[`docs/production-run.md`](docs/production-run.md) for the measurements and the
options):

| Setting | Default | For a large load |
|---|---|---|
| Round size: `REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS` (Helm: `registry.celeryBeat.envVars`) | 4 | 1,000 |
| Celery worker pods (Helm: `registry.celeryWorker.replicaCount`), 4 processes each | 1 | 4 |
| Celery beat pods (`registry.celeryBeat.replicaCount`) | 1 | 1, always |

With these, production's numbers take about an hour and its completion scores
about 15 hours, queued after the numbers (step 8b). On production the registry
team sets them in its Helm release; on the test registry or staging,
`deploy/numbering-window.sh <namespace> raise 1000 4` and `restore`. The ID
generator's pool (refilled 5,000 at a time) keeps up without a change.

Watch the numbers with
`SELECT (SELECT count(*) FROM g2p_register_farmers WHERE functional_record_id LIKE 'TEMP-%') + (SELECT count(*) FROM g2p_register_households WHERE functional_record_id LIKE 'TEMP-%');`
(0 when every record has its number) and the requests with
`SELECT id_allocation_status, count(*) FROM g2p_functional_id_generation_queue GROUP BY 1;`. Gen2 leaves many
requests `PROCESSING` after giving the number (test run 23: 611 of 757): the placeholders, not the status, say when
it is done.
A request that failed 5 times is `FAILED`: fix the cause, then set it back with
`UPDATE g2p_functional_id_generation_queue SET id_allocation_status = 'PENDING', id_allocation_no_of_attempts = 0 WHERE id_allocation_status = 'FAILED';`.

**The registry needs `legacy_farmer_id`** (farmer-registry 1.0.2-develop.38 and
later). A load that writes refuses on a registry without it, before writing
anything: the Gen1 Farmer IDs would be lost.

The migration assumes Gen2 had no farmers of its own when the first load
started. A farmer in Gen2 that the migration didn't load is flagged in the
health report, not handled.

## Changes in farmer profile after the migration

If farmer profile is still used after the migration, **run the same command,
`migrate.py --all`, again** (for the Job: delete it and apply it again), with
Gen2's number allocation paused first, and
`history.py apply` after: [Later runs](#later-runs) has the steps. It
compares every household with what was migrated, and brings what changed. For
600,000 farmers that is estimated at about 15 minutes, scaled from a laptop test
(20,000 farmers compared in 29 seconds with 4 workers); expect more against
production over the network:

| In farmer profile since | In the registry |
|---|---|
| a new farmer or household | added |
| a value changed (name, phone type, land size, ...) | **written over** with farmer profile's |
| a new phone, land, crop or member | added to the household |
| a member left, moved or became head | memberships rebuilt: the old ones INACTIVE, the new ones added |
| deleted, a phone disabled, a land or crop removed | **set INACTIVE**, never deleted |
| archived | **set ARCHIVED** (its records too); restored: its status again |
| approved (a draft or rejected farmer) | active, with the time and user of the approval |
| rejected or set back to draft | **set INACTIVE**, with the reason |
| disabled, then enabled again | **set INACTIVE** with the reason, then its status again |

> **Farmer profile wins, unless the registry has edited the household.** A
> household that staff have changed in the registry since it was migrated is not
> touched, whatever changed in farmer profile: it is a **conflict**. The run lists
> it (sheet Conflicts) and ends with exit code 3. A person decides, for each
> household, which side to keep.

**Settling conflicts.** Both commands take one or more household keys (column
Household of the sheet Conflicts), separated by spaces. Neither runs over the
other households.

| Command | The registry | Later |
|---|---|---|
| `migrate.py --resolve household-12 solo-40` | **Kept as it is.** Nothing in it changes. Farmer profile's change is recorded as seen; records farmer profile no longer has stay active (`KEPT`) | The household stays edited: if farmer profile changes it again, it is a conflict again |
| `migrate.py --overwrite household-12 solo-40` | **Farmer profile's version is written over the registry's edits**, as for any update: values written over, records added, records farmer profile no longer has set inactive. Each value the registry had is kept in `migration.change` as `OVERWRITTEN`, with the value before | Edits made before the overwrite no longer count: farmer profile's next changes are brought. A new edit in the registry makes it a conflict again |

To make the change in the registry by hand, do it there, then `--resolve` the
household. Locally: `./run.sh resolve <household> ...` and `./run.sh overwrite
<household> ...`. Both take the run lock, like a migration, and are recorded in
`migration.run`. `--overwrite` can be tried with `--dry-run` first.

"Edited in the registry" means its history has a row for the record that the
migration did not write: the registry writes one for every approved change. A
change made in the registry's database directly, without history, is not seen.

What is kept on an update: the farmer and household numbers (`FR-`, `HH-`), when
the record was created, and what the registry's own workers fill in. Who
created it and who last approved it are farmer profile's, and brought like any
other value.

A registry migrated by a version before the record status, approval and Fayda
ID changes (issues #4, #5, #6, #7, #8 and #10) is brought up to date by the next `--all` run:
farmer profile's rows now carry who created and who approved them, so every
household shows as updated once, and households edited in the registry since as
conflicts. The
completion scores of updated farmers are queued to be computed again. Each
value written over, record added and record set inactive is in the table
`migration.change` and in the report's sheets Updated and Set inactive. A
change to a person's ID (`foundational_id`, `rid`, `odk_farmer_id`,
`odk_member_id`, `pula_id` or `psut`) is listed without the values: each one is
`[redacted]`, and an empty one stays empty, so an ID added, changed or removed
can still be told apart. `national_id_masked` (the Fayda ID's last 4 digits) is
listed as it is. Updates
write no record history themselves: run `history.py apply` after the delta, and
the changes farmer profile logged become versions (see [Record history](#record-history)).

Only an `--all` run sets records inactive: with `--ids` or `--limit`, a farmer
not asked for may simply not have been chosen. `--dry-run` shows what would
change, and keeps nothing. `--sql-out` only adds records: it refuses when
something is to be updated or set inactive.

Run `verify` and `health` after each such run. `verify` does not compare a
household the registry has edited (a warning, not a failure).

## Stopping, resuming and fixing

**The household is migrated whole or not at all:** the household, its members, and
their phones, lands and crops. A person in no household is one of their own.
Households that share a member go together. Batches are a matter of speed only.

**To go on after a stop, a crash or a fix, run the same command again.** What is
already in is skipped. Progress is written in the transaction that writes the
records, so the two can't disagree, whenever the run is killed.

| It ended with | What to do |
|---|---|
| Exit 0 | Everything loaded. Run `verify` |
| Exit 3: some households failed | The rest is in. Fix them in farmer profile (sheet "Failed households") and run again: only they are tried again |
| Exit 3: conflicts | The rest is in. See "Changes in farmer profile after the migration" below |
| Exit 1: stopped early | Read why at the top of the summary, then run again |
| Killed | Run again |
| "another migration run is active" | Only one run works at a time. Wait for it |

What happens to each household:

| On a run, it is | Then |
|---|---|
| new, or failed before | migrated |
| already in, the same in farmer profile | skipped, without preparing it again |
| already in, **changed** in farmer profile since | **updated in the registry**, unless the registry has edited it since: then a **conflict**, not touched |
| no longer in farmer profile (deleted, no longer in its household) | **set INACTIVE** at the end of an `--all` run, unless the registry has edited the household: a conflict |
| in the registry from before these tables existed | adopted, if all its records are there; reported if only some are |

Kinds of issue: `failed` (household left out), `conflict` (changed in both: not
touched), `changed` (in, but could not be compared with farmer profile), `skipped`
(a record not migrated), `dropped` (a value left out), `check` (migrated, worth a
look). Each is kept once, `OPEN` until a run finds it gone, then `RESOLVED`.

What stops a run: a database that stays away after three more tries, a table or
column that is missing, a worker process that dies twice, `--max-failures`
households failing in one run (100, in case they all have one cause), or
`SIGTERM`/Ctrl-C (it finishes its batch first). A database that is away never
marks a household as failed.

**Another source is refused.** The run remembers farmer profile's own
`database.uuid`. Another database may use the same Odoo ids for other people. If
it really is the same data, confirm with `--accept-source <uuid>`.

`database.uuid` is the ID Odoo gives a database when it is created. It is kept in
Odoo's settings table. To read it, on the farmer profile database:

```sql
SELECT value FROM ir_config_parameter WHERE key = 'database.uuid';
```

The first run saves it with every run. To see what the registry was migrated
from, on the registry database:

```sql
SELECT run_id, started_at, source_uuid FROM migration.run ORDER BY started_at;
```

A copy made with `pg_dump` and restored keeps the same `database.uuid`. One
made with Odoo's "duplicate database" gets a new one, and is refused until you
confirm it. The refusal message shows both IDs, and the `--accept-source`
command to run.

**The tables** are in the schema `migration` of the registry's database
(`deploy/migration-schema.sql`): `run`, `household_progress`, `migrated_record`,
`issue`, `change`, `document_map` for the documents step
(`minio-to-garage/map_documents.py`) and `photo_map` for the photos
(`gen1-photos-to-garage`, `link`). A run creates them, or brings an earlier
version's up to date, if it may; otherwise a DBA runs the file (running it
again is safe). They hold personal data: give them the access rules of the
register tables. A dry run doesn't write them.

`migrated_record` has every record that is in, with its id in farmer profile (Odoo)
and its id in the registry: farmers, households, members, phones, lands and crops,
and the household and member made for a farmer in none (`solo_household`,
`solo_member`, under the farmer's Odoo id). To find either from the other:

```sql
SELECT gen2_id FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 12;
SELECT kind, odoo_id FROM migration.migrated_record WHERE gen2_id = '<internal_record_id>';
```

What is open:

```sql
SELECT severity, entity, odoo_id, field, value, reason
  FROM migration.issue WHERE status = 'OPEN' ORDER BY severity;
```

`TARGET_DSN` must reach Postgres directly, not through PgBouncer in transaction
mode: the lock that allows one run at a time is a session lock.

**Not covered:** the same person as two records (twice in farmer profile, or in
the registry already through intake). The migration doesn't compare people.

## Record history

`history.py` brings farmer profile's record history into the registry, after
`migrate.py`. It reads farmer profile and its audit database (`AUDIT_DSN`, where
farmer profile's change log is), and writes only to the registry.

The two keep history differently:

| | Farmer profile (Gen1) | Farmer registry (Gen2) |
|---|---|---|
| Where | An audit database of its own: `g2p_change_log` (one row per change of one record: who, when, which request) and `g2p_change_log_line` (one row per field: old and new value) | One history table per register, e.g. `g2p_register_history_farmers` |
| One entry is | One field's change | A full copy of the record, as approved |

What it does:

| Records | In the registry's history |
|---|---|
| A farmer that was approved in farmer profile, with its household, members, phones, lands and crops | One version when the farmer was first approved (the **baseline**), then one version for each change after it that changed the record in the registry. The newest version is the record as it is now |
| A farmer that was never approved (rejected) | One version: the record as migrated (**version1**). Its changes are not versions |
| A draft farmer (in the farmer intake form) | None: it is not a register record yet |
| Every farmer profile change and update request | Kept unchanged in the registry's database (the **archive**): `migration.gen1_change_log`, `gen1_change_log_line`, `gen1_change_request` |

How a version is made:

- **Going back from today.** The record as farmer profile has it now is the
  newest state. Going back through the change log, newest first, each change's
  old values are put back: that is the record before the change.
- **The migration's own conversion.** Each earlier state goes through the same
  transform and registry hooks as `migrate.py`. So a version holds what the
  migration would have written then, with the same codes and locations.
- **One request, one version.** Changes made in one farmer profile request
  (`http_request_id`) are one version. Without a request id (scripts, bulk
  edits), one user's changes in the same minute are one version.
- **Who and when.** `approved_by` is the farmer profile user (`res_users.login`),
  and `approved_at` is when the change was made. `change_request_source`:
  `AGENT_PORTAL` for a portal user (a service provider's agent), `PARTNER` for
  the administrator and OdooBot (scripts, imports, scheduled jobs),
  `STAFF_PORTAL` for other staff. A farmer approved before the change log starts
  gets a baseline dated when the log starts (or when the record was created, if
  later), approved by `farmer-profile-migration`.
- **What stays as it is.** Every version keeps the record's id, who created it
  and when, and the farmer number the registry gave it.
- **Where it shows.** The Staff Portal counts and draws a version from its
  **change request**, so each change is written as one: an `APPROVED` change
  request (who and when from farmer profile, `source_partner_id`
  `farmer-profile-migration`) with its payload, and a history row that points to it.
  A change is written under each section whose fields it changed (a farmer's
  personal details, its socio-economic section, and so on: the fields each
  section draws are read from its UI schema). The **Summary** (the header card:
  the section that draws the record's name and its approval) never gets one, as
  with the registry's own edits, which write a version only of the section that
  changed; it shows the record's own creation and the version's approval. A
  change that touches no field of any section is not a version (nothing in the
  portal could show it): its lines are marked `no_section`, and the newest
  version is not compared with the record in the columns no section draws. A single-record
  section's payload holds all the section's fields; a list section (lands, phones,
  members, ...) holds the records the change touched, each with `edit_action`
  (`ADD` or `UPDATE`) and the farmer or household it belongs to. A version is
  dated by when the change was made, so the portal lists it on that day (the
  history row's date: the payload keeps the record's own creation date and user,
  which the Summary shows). The change request is named for the record
  (a farmer's first and last name, a household's head and number; the parent's
  for the records of a list) and its search text is that name, then the values
  the registry puts in it for the register (`SEARCH_KEYS` in `history.py`). The
  baseline and version1 are snapshots: no change request, written under the
  register's first section. Their date is listed in the portal's date dropdown,
  but choosing it shows no section or version: only the changes are versions. Running `history.py apply` again writes the changes
  again, so history written before this reaches change requests on the next run.
  The staff portal on `1.2.2-rc.625` needs the change request; newer platform
  builds read the history row. `history.py validate` reports a version with no
  change request, no payload, or a section that is not on the tab. `history.py
  plan` lists the sections.

Every history row the migration writes is in `migration.history_version`, with
the farmer profile changes it comes from. The delta (`migrate.py --all`) and
the health check do not count these rows as edits made in the registry.

What each farmer profile field line became is in `gen1_change_log_line.used`:

| `used` | Meaning |
|---|---|
| `version` | It is in a version |
| `no_gen2_change` | It changes nothing the registry keeps (e.g. a value that has no registry code) |
| `no_section` | It changed a column that no section of the registry draws (or only the Summary does), so there is no version for the portal to show |
| `no_gen2_field` | The registry has no column for it (review, sharing, Odoo's own fields) |
| `not_in_registry` | Its record was left out by the migration (e.g. a phone that is not a number) |
| `before_approval` | Made before the farmer was first approved |
| `not_approved` | The farmer was never approved |
| `not_a_change` | A read, not a change |
| `unparsed` | Its old value could not be read: the version before it keeps the newer value |
| `old_value_unknown` | A "fast" log, which does not record the old value, with no earlier change to take it from |

Photos: farmer profile logs each photo in five sizes. The largest
(`image_1920`) is kept once per distinct photo, in `migration.gen1_image`, and
the line holds its `sha256:`. The four smaller copies are not kept
(`values_kept = resized`). Photos are not versions: the registry's photo
document is moved separately.

```
python history.py plan              what there is and what would be done; writes nothing
python history.py apply             archive, update requests, then versions (safe to run again)
python history.py apply --only archive|requests|versions
python history.py apply --households household-12 solo-40
python history.py validate          the checks below; exit code 3 if one fails
python history.py evidence FR-...   one farmer's history, in the registry and in farmer profile
```

Locally: `./run.sh history plan` and so on.

**Order.** `migrate.py --all`, then `history.py plan`, `apply` and `validate`. Run
it before users edit records in the registry. A household is done whole, and
only when the registry has it as farmer profile has it now. Each run writes
`left-out.csv` with the households it left out, and why:

| Why | What to do |
|---|---|
| `gen1_changed` | Farmer profile changed it since it was migrated: run `migrate.py --all`, then `apply` again |
| `has_gen2_history` | It was edited in the registry before its history came: its history stays the registry's |
| `not_loaded (...)` | It is not in the registry (failed, conflict, removed) |
| `failed (...)` | Its history could not be built: the error says why |

After every later delta run, run `apply` again. The households that changed
get versions for their new changes, and nothing is written twice. A household
whose farmer was never approved gets a new version1 when the delta changes it.

`validate` checks:

- every record of a household that is in has at least one version;
- every version the migration wrote is in the history table, for its record;
- the newest version is the record as it is (unless the registry has a newer version of its own);
- the archive has every farmer profile change, field line and update request (counts against farmer profile);
- every field line of a household that is in says what it became (`used`).

Not brought:

- A phone, land, crop or membership deleted in farmer profile: it is not in the
  registry, and earlier versions of its farmer do not show it. Its changes stay
  in the archive.
- Changes by farmer profile users excluded from its change log
  (`users_to_exclude_ids`) were never logged. An earlier version can miss them.
- Odoo's chatter (`mail_message`) and its `request` model, as in the field map.

## Health report

`./run.sh health` says whether the migration is healthy, in numbers: after `migrate`
and `verify`. A load over every farmer (`--all`) that reaches its end also
measures it, into the Health sheet of `migration-report.xlsx`. A run over some
farmers (`--limit`, `--ids`) does not: the health is the whole migration's, and
measuring it takes as long after one household as after all. Run `health` then.

| Part | Answers |
|---|---|
| Reconciliation | Where did every Gen1 record go? Each is in one group: loaded, failed, not added, left out with a reason, out of scope, not reached, or **unexplained**. They add up to Gen1's records |
| Run health | Did the last run complete, what failed, do farmers and households have their numbers and scores? |
| Quality | Is a value lost without a reason, what was left empty, do links and heads hold, are IDs shared? |
| IDs | Has every record both IDs, did Gen1's IDs arrive? |
| Trend | The same numbers, snapshot by snapshot |

| Result | Meaning |
|---|---|
| `GREEN` | As it should be |
| `AMBER` | Needs a look, or is not finished |
| `RED` | Blocks sign-off: unexplained records, failed households, a last run that didn't complete, values that don't match Gen1, broken links, records without both IDs, Farmer IDs that changed |
| `NOT CHECKED` | Not measured yet, and never green. What `verify` finds counts until the next load, and only when it ran over every farmer |
| `INFO` | A number without a target |

It exits 0 when green or amber, 3 when red, 1 when it couldn't measure. Every sheet and
metric is explained in `docs/quality-assessment/reading-the-reports.md`.

**What it doesn't judge** is Gen1's own data: an age that is wrong in Gen1 and arrives
unchanged is a correct migration. Records edited in Gen2 since (the registry's history
has a row for them that the migration didn't write), and households changed in Gen1 since, are not compared.

The results are kept in the schema `migration_report` of the registry's database
(`snapshot`, `measure`; `deploy/migration-report-schema.sql`), e.g. for dashboards.
They and `health-report.xlsx` hold counts only: no names, numbers, IDs or error
messages. `migration-report.xlsx` still holds personal data.

## Reports

The files themselves are listed under "What it creates" above.

### The field report

The script itself works out every number in `summary.txt` and in the workbook from the two
databases. A dry run reports the same, counted from the rows it would have
written.

The workbook starts with what happened: Summary, Failed households, Changed in
Gen1, Issues and Runs. The last sheets are the mapping, which is the same in every
run but for the counts. They say what the migration covers, not how a run went.
The Summary lists only its exceptions: fields that hold data and don't reach Gen2.

- **Mapping - Gen1 fields** lists every field of the farmer profile models
  read. The list is read from Odoo's own field table, so it shows what the
  database has, not what the code expects. For each field it gives its status
  and Gen2 column, and how many of the migrated records hold a value.

  | Status | Meaning |
  |---|---|
  | Migrated | The value is carried to a Gen2 column |
  | Recomputed in Gen2 | Gen2 computes the value again from migrated data |
  | Not migrated yet | Gen2 has a column for it, but this migration doesn't write it yet |
  | No Gen2 column | Gen2 has nowhere to put it, so it can't be added |
  | Not carried: Odoo workflow | Review, change-request, consent or data-sharing state of the old system |
  | Odoo technical | Odoo's own bookkeeping |
  | Not reviewed | A field the field map doesn't know yet. It should be 0: when a new field appears, add it to the map |

- **Mapping - Gen2 columns** lists every column of the registers in scope, where its
  value comes from, and how many migrated records hold a value.

  | Status | Meaning |
  |---|---|
  | Filled from farmer profile | Taken from a farmer profile field |
  | Derived during migration | Computed by the migration, e.g. Ethiopian-calendar dates, land totals, locations |
  | Set by the registry | Filled by the registry's insert hooks, e.g. `record_name`, `search_text` |
  | Generated after the load | Generated by the registry's workers after the load (below) |
  | Not migrated yet | The column exists, but this migration doesn't write it yet |
  | Not in farmer profile | Farmer profile has no data for it, so it stays empty |

The statuses come from `farmer_profile/fieldmap.py`, which states what happens
to each field. `farmer_profile/transform.py` does the work, so keep the two in
step. `tests/test_fieldmap.py` checks that every Gen2 column the map names
exists.

### Generated after the load

When a record is approved, the registry queues work for its workers. At the
end of a run (not a dry run, and not one that stopped early), the migration
queues the same work for every migrated record that doesn't have it yet:

- **Functional ids, Household:** a row in
  `g2p_functional_id_generation_queue` and a `TEMP-` placeholder id, exactly
  as the registry's approval does. The ID worker then allocates the real id.
- **Functional ids, Farmer:** the same, a queue row and a `TEMP-` placeholder:
  the ID worker gives the Gen2 Farmer ID. Farmer profile's `farmer_id` is kept
  in `legacy_farmer_id`. A later run never writes a Farmer ID. The queueing
  refuses when a farmer that has a number also has a request Gen2 will still act
  on: the ID worker would write over the number (see "Farmer IDs").
- **Completion scores, Farmer:** one `g2p_completion_score_computation_queue`
  row per section, about 35 rows per farmer. Use `--no-completion-scores` to
  leave them out.

Record history (`g2p_register_history_*`) is written after the load by
`history.py`: see [Record history](#record-history).

## How it works

1. **Select.** `source.py` picks the people in scope: `res_partner` rows that
   are registrants and are not groups, archived ones included (they are loaded
   `ARCHIVED`). They are ordered by household. `units()` groups them into whole
   households, which are never split between batches.
2. **Read.** For each batch, it reads those farmers with every member of
   their households, their ids, income sources, phone numbers, lands, crops
   and enumerators.
3. **Transform.** `transform.py` turns the rows into register rows:
   - **Codes.** Odoo values go through the registry's code lists from the
     country pack (`openg2p-data`, at the commit the registry's db-seed pins:
     `OPENG2P_DATA_REF` in the Dockerfile).
   - **Locations.** Master Data's geography uses Gen 1's own codes as
     unit IDs, so a Gen 1 location code maps one to one: it is the unit ID, exactly as
     Gen 1 stores it (no padding, no `ET` prefix handling). It is used only when
     Master Data has that unit at that level. A location that has none falls back to
     the next level up, and this is reported.
   - **Issues.** A value that can't be carried over is left empty and recorded
     as an issue. Nothing is guessed.
4. **Finish the rows.** `load.prepare` makes each row the registry's own
   model object and runs the registry's insert hooks on it, in memory:
   `search_text`, `record_name`, and the extension's readable names. These
   are the hooks the registry runs when it saves a record, and they only read
   the record, so no database is needed. This is the slow part, so batches are
   prepared in parallel worker processes (`--workers`).
5. **Load with SQL.** One writer loads the batches in order. Each batch is
   `COPY`'d into a temporary table, then inserted with
   `INSERT … SELECT … ON CONFLICT (internal_record_id) DO NOTHING`, in one
   transaction per batch. This is how the SQL speed and the Python checks go
   together: everything is decided in Python, and only the finished rows go to
   SQL. With `--sql-out`, the same statements go to a file instead (below).
   - **Same result as the registry:** loaded rows match rows saved through the
     registry's models value for value. This was checked on all 4,966 rows of
     the local data, computed columns included.
   - **Record ids** are uuid5 of the Odoo record (`farmer-profile/<kind>/<odoo id>`).
     A record that is already there is left alone.
   - **Progress and issues** are written in the same transaction (`tracking.py`).
   - **A value the registry refuses** rolls the batch back. It is split in half
     until the household at fault is alone: the rest loads, and that one is
     recorded as failed.
6. **Finalize.** `finalize.py` queues the functional ids and completion
   scores described above.
7. **Report.** `inventory.py` counts the values on both sides, and `report.py`
   writes the workbook.

### Decisions in the transform

These are reported per record, so each can be revisited:

- **Crops, livestock and farm inputs.** They belong to the farmer, in Gen2 as
  in farmer profile, so a farmer with no land keeps their crops. Each
  `g2p.livestock.information` record is a Livestock record; its head count is
  kept as it is, 0 included. Each record keeps all distinct
  `LIVESTOCK_DISEASE` codes. Unknown diseases use `LIVESTOCK_DISEASE_OTHER_DISEASE`
  and are reported. Farm inputs are the farmer's answers on inputs,
  water, machinery, irrigation and finance: one FarmInputs record for a farmer
  who answered any of them, with the farmer's Odoo id. The answers farmer
  profile has on households (groups) are not migrated.
- **Memberships.** The farmer's answers on cooperative, cooperative union and
  farmer cluster are one MembershipDetails record for a farmer who answered
  any of the seven questions, with the farmer's Odoo id (a farmer who answered
  none has no record). The cooperative and the union are written as Gen1's
  code, which is their name and Master Data's `PRIMARY_COOPERATIVE` and
  `COOPERATIVE_UNION` code; Gen2 keeps them as text, so one that Master Data
  does not list is kept and reported. Gen1's lists end with `Other PC` and
  `Other CU`: a farmer who picked one typed the name, which farmer profile
  keeps in `additional_g2p_info`. Then the typed name is the name, as in
  Gen2's own form; if none was typed the name is left empty and reported. A
  typed name beside any other pick, or none, is reported and left out. The cluster role is Gen1's choice
  (`lead`, `deputy`, ...), which is the `FARMER_CLUSTER_ROLE` code. The primary
  commodity is Gen1's code, which is the `CROP_COMMODITY` code, except `malt`,
  which is `malt_barley`. A person who is not a farmer has no Farmer record
  to hang them on: their answers are reported and not migrated.
- **Households (decided 9 Dec 2026).** Only a farmer who is in a household in
  farmer profile, or is marked household head, has one in Gen2: a farmer in no
  household who is marked head gets a household of their own, as its head; one
  who is not marked head (no, or no answer) gets none, a Farmer record without
  a household (Gen2 asks for one when such a farmer is next registered, and a
  draft's submission needs one before it is approved). Someone who is not a
  farmer and in no household has nothing to be a member of: not migrated, and
  reported.
- **Phone numbers (decided 11 Dec 2026).** A number of 9 digits, after a 251 and
  a 0 it may start with (0712345678, 251912345678, 912345678), is written as +251
  and the 9 digits. Any other, such as a foreign number, is left out and reported.
- **Household head (decided 11 Dec 2026).** The head is the `Head` membership;
  if there isn't exactly one, the one member marked household head. A household
  without either is **not migrated**: its farmers are, without a household, and
  the people in it who are not farmers are not. Both are reported.
- **Names and language.** The name in Amharic (`*_amh`) goes to
  `first_name_amharic`, `father_name_amharic` and `grandfather_name_amharic`;
  the name in the farmer's own language (`*_other`) to `first_name_local`,
  `middle_name_local` and `last_name_local`, for farmers and household
  members alike. `primary_Language` is the farmer's language:
  `mother_tongue` and `language_spoken` (the language of the `*_local`
  names). `local_language` is left empty. A farmer whose `*_local` names
  Gen2's form would refuse for that language (Amharic or Tigrinya names not
  in Ge'ez script, or names without a language) is reported as "check".
- **IDs.** Each Gen1 ID type has its Gen2 column: FAN and UID (below), RID
  `rid`, the ODK ack ids `odk_farmer_id` and `odk_member_id`, Mavuno Farmer ID
  `pula_id`, and PSUT `psut` (free text up to 100 characters). Other types are reported as
  "dropped", naming the type, never the value. A person who is not a farmer has
  only a household member record, with columns for the Fayda ID and
  `odk_member_id`: their RID, ODK farmer ID, Mavuno Farmer ID or PSUT is reported the
  same way. A person with two different IDs
  of one type keeps the first, and is reported as "check".
- **Record status (decided 8 Dec 2026, issue 31).** Every Odoo state is migrated, kept in `legacy_state`.
  Gen2's register has no draft or rejected status, so only an approved farmer
  (or one approved with a change asked for since, `update_requested`) is
  `ACTIVE` there. A disabled farmer (the record, not a disability: as Gen2
  disables a record) is `INACTIVE`, with the disabling reason in
  `record_status_reason`. A rejected farmer is not in the register: it goes to
  the farmer intake form as a rejected submission (below). An archived farmer is migrated too, `ARCHIVED`,
  Gen2's own status for it, with their phones, lands and crops; a household
  archived in farmer profile, or whose people all are, is `ARCHIVED`, and a
  member archived in farmer profile is `ARCHIVED` (unless it is the head). A farmer's phones, lands and crops
  follow the farmer. A household is `ACTIVE` when one of its farmers is live or
  a draft (its own Gen 1 state is not used: in production every household is a
  draft), and its members take the household's status, so an active household
  keeps its head.
- **Draft farmers go to Gen2's farmer intake form, not the register.** A farmer
  (a yes to "Are you a farmer?") whose state is draft (or empty), not disabled
  and not archived, is written as a submission of
  the farmer intake form "Farmer registration (Data Migration)" (`farmer_migration_intake`: the normal form
  with the data migration related fields at the end; a registry from before 12 Dec 2026 has only "Farmer
  registration", and the run's log says so) (`g2p_intake_form_submissions`, `draft_status` DRAFT,
  `approval_status` PENDING, `submission_source` PARTNER, `application_reference`
  the Gen1 id, the same as the farmer's `legacy_id`), with their phones, lands, crops, livestock, farm inputs and
  membership answers in the form's tables. **A draft farmer has no Gen2 Farmer
  ID**: Gen2 gives one when the submission is approved; the Gen 1 ID is kept in
  `legacy_farmer_id` and in the submission's `remarks`, as for every farmer. The household goes inside the submission when the draft is its only
  farmer, or its head when all its farmers are drafts (two or more): the head's
  submission has the household and all its members, and the other drafts'
  submissions have only the farmer, with `link_internal_record_id` set to that
  household. The head is the draft with the `Head` membership, else the one
  member marked household head. When that person is not a draft farmer, the
  household is **held back**: it is reported as failed (`HouseholdHeld`) and the
  next run tries it again, once farmer profile says who the head is (the run
  stops at `--max-failures` failed households, 100 by default: raise it if many
  are held back). A
  household with a live farmer, or with a rejected farmer beside the drafts,
  stays in the register with its members, and the drafts link to it. Gen2
  removes a link to a household that is not in the register yet when the
  submission is approved, so the head's submission has to be approved first.
  A draft approved in Gen 1 later moves to the register when nobody worked on
  its submission in Gen 2: the submission is deleted, and the farmer's records
  are written to the register as a first load writes an approved farmer's (the
  same ids, the photo and land certificates linked since, a Gen2 number queued;
  decided 21 Dec 2026). A draft approved in Gen 2, or a
  submission that staff worked on in Gen 2, is a conflict, not overwritten;
  an untouched submission is rewritten when Gen 1 changes it. The report and
  health check count these farmers separately ("Farmer drafts in the farmer
  intake form"). The dry run (and the summary of a run) has a block, "Where the farmers and
  households go", with the counts: farmers in the register and drafts in the form,
  households in the register, inside a draft's submission or inside a head's, the
  drafts that link to a head's household, the households that stay in the register
  for their drafts, the people given a household of their own, and the households
  held back.
- **Rejected farmers go there too, as rejected submissions (decided 10 Dec
  2026).** Rejected is no inactive record: Gen2's farmer intake form has the
  same outcome, a submission it rejected. A farmer rejected in farmer profile
  (a yes, not disabled, not archived) is written like a draft, but submitted
  and decided as Gen2 decides one: `draft_status` FINAL, `approval_status`
  REJECTED, `approved_by` and `approved_at` the farmer profile user who
  rejected it and when (Odoo's tracking of the state, as for an approval), and
  the rejection reason in `remarks`. Like a draft, it loses the Farmer ID. Its
  records are counted with the drafts' in the report and health check.


The Gen1 row id is written to Gen2's `legacy_id` on every farmer and household (text, e.g. `538`), so a Gen2
record can be traced back to its Gen1 record; a household made for a farmer in no household has none, and
members have no such field. Records that were loaded before get it on the next run (the fingerprint has a
`legacy_id` part, which they do not have yet). Health reports any that are missing ("Records without their Gen1
row id").
- **Approval.** `last_approved_at` and `last_approved_by` are the latest
  change of the farmer's `state` to Approved in Odoo's tracking
  (`mail_tracking_value`, matched on the label in every language). The
  farmer's household, members, phones, lands and crops take the farmer's (a
  household its head's). A farmer never approved takes its last change, and
  `farmer-profile-migration`.
- **Fayda ID and FIN (decided 11 Dec 2026).** Gen2's Fayda ID (`foundational_id`)
  is the FAN, 16 digits; the UID (FIN), 12 digits, goes to `fin` and never to the
  Fayda ID (farmer-registry PR 408). Spaces are left out. One of another length is
  left out and reported (by how many digits and other characters it has, not the
  ID), and so is a FIN the registry has no field for. `national_id_masked` is
  twelve `*` and the FAN's last four digits. A registry loaded before this rule
  has FINs as Fayda IDs: empty it and load again.
- **Has a national ID (20 Dec 2026).** Yes for a farmer whose FAN or FIN is migrated, whatever
  farmer profile's answer: many have one and the answer no, and Gen2 shows the Fayda ID only on a
  yes (on a no it asks for the RID). Without either it is farmer profile's answer, and no when
  there is none. A farmer loaded before this rule keeps the old answer until the household is
  written again (`--overwrite`): a rerun looks only for changes in farmer profile.
- **Data migration related fields** (farmer-registry PR 402). Where the
  registry has them, a farmer gets the status, description and expiry date of the
  FAN, the FIN and the RID as Gen1 has them, Fayda's answer (of the FAN, else the FIN;
  the FIN's and the RID's in columns of their own too, 1.0.10 on), the Gen1 Farmer ID
  (`legacy_farmer_id`, a draft's too), the source databases and the orphan flag,
  and a phone gets the date it was collected; a land gets its NRLAIS status and check
  time when Gen1 has NRLAIS's answer (found or not found). Not filled: the enrichment,
  which farmer profile does not have.
- **Data consent.** Every migrated farmer's data consent (`consent_form`) is yes, in the
  register and in the farmer intake form (decided 14 Dec 2026): they consented when farmer
  profile registered them.
- **Crop disease.** Each crop keeps all distinct `INFESTATION_AGENT` codes.
  A disease without its own code becomes `AGENT_OTHER` and its name is reported.

### Not migrated yet

These have Gen2 registers or columns:

- Documents, the farmer's photo, and land certificates (files)

They show as "Not migrated yet" in the report, with how many records hold
data.

The files are copied and linked by their own steps, not by `migrate.py` (see
"Copy the files" and "Link the files" in [Running the migration, start to
finish](#running-the-migration-start-to-finish)). The farmer's photo is binary
in farmer profile's database. `gen1-photos-to-garage/` writes each photo back
out as an image file, uploads it to Garage, and then links it: its `link` step
sets the farmer's `record_image_document_id`, after the load (see its README),
and a later run of `migrate.py` never writes over it. Its `verify` and
`migration.photo_map` say which photos are linked. The documents and land
certificates are already files, in MinIO; `minio-to-garage/` copies and links
them, and its `validate` and `migration.document_map` say which are linked.

## Run it locally

You need:

- **The registry.** This repository doesn't contain it. Give one of these:
  - `REGISTRY_IMAGE`: a registry staff-api image with the Farmer extension
    installed, or
  - `REGISTRY_REPO`: a checkout of `farmer-registry`. The default is
    `~/farmer-registry-develop`. The scripts use the platform image it names,
    with its extension mounted. `dev/target-db.sh` also takes the registry's
    metadata from it, to build a local registry database.
- **Farmer profile.** The farmer profile copy in the `fp-db` container. Set
  `SOURCE_DB` to pick the database; the default is `odk_a`.
- **The country pack.** `~/openg2p-data` checked out at `OPENG2P_DATA_REF`
  (see the Dockerfile).
- **Settings, optional.** Copy `.env.example` to `.env`. `run.sh` and `dev/*.sh`
  read it; settings exported in the shell win. Without `SOURCE_DSN` and
  `TARGET_DSN`, the scripts use the local containers above.

The commands are under "Quick start" at the top. To check against the country
pack instead of Master Data, add `--pack-only`.

`run.sh` (through `dev/py.sh`) mounts this code into the registry's image, so
no image is built locally. It installs `openpyxl` once into the
`fr-migration-pydeps` volume.

## Deploy

Build the image on the staff-api image the target registry runs, so the
models match. It adds this code, nothing of the registry:

```sh
docker build --build-arg REGISTRY_IMAGE=<the registry's staff-api image:tag> \
  -t <registry>/farmer-profile-migration:<tag> .
```

Then run it as a one-off Job (`deploy/job.yaml`), or with Docker, using the
`.env`, one step at a time, in the order of [Running the migration, start to
finish](#running-the-migration-start-to-finish). With Docker:

```sh
docker run --rm --env-file .env -v "$PWD/out:/out" <name>:<tag> migrate.py --all
docker run --rm --env-file .env -v "$PWD/out:/out" <name>:<tag> history.py apply
```

It needs these settings. `.env.example` lists them all; copy it to `.env` and
fill it in:

| Setting | Value |
|---|---|
| `SOURCE_DSN` | Farmer profile's Odoo database, in libpq form (`host=... dbname=... user=... password=...`). A read-only user is best. |
| `TARGET_DSN` | The registry's database, in SQLAlchemy form (`postgresql+psycopg2://user:password@host:5432/db`) |
| `MDS_API_URL`, `MDS_TOKEN_URL`, `MDS_CLIENT_ID`, `MDS_CLIENT_SECRET` | The Master Data Service the registry uses. See "Master Data decides what is migrated" above. |
| `AUDIT_DSN` | Farmer profile's audit database, in libpq form, read-only. `history.py` uses it, and `health.py` to count Gen1's changes against the archive (without it those two checks are NOT CHECKED). See [Record history](#record-history). |
| `MIGRATION_LOCK_TIMEOUT` | Optional. How long a statement waits for a lock someone else holds, then fails and the batch is tried again: `30s` by default, `0` waits for ever. See [While it runs](#while-it-runs). |
| `/out` | A volume for the run folders |

### Two ways to load

- **Direct (default):** each batch is loaded into the registry as soon as it's
  ready.
- **A SQL file to review first:** `migrate.py --all --sql-out` writes
  `migration.sql` in the run folder and only reads the registry. Python does
  everything as in a direct run: transform, Master Data check, hooks, and the
  report with every issue. Then:

  1. **Review it.** The header says what it is. Each table's finished rows are
     `COPY` data into a temporary table. The changes come at the end, readable:
     one `INSERT … ON CONFLICT DO NOTHING` per table, then the functional-id
     and completion-score queueing.
  2. **Run it** in one transaction. If any statement fails, nothing is kept:
     ```sh
     psql -v ON_ERROR_STOP=1 -f migration.sql "<registry database>"
     ```
     psql prints the rows each table got. It refuses to run a second time, beside
     another migration run, or on a registry that has been migrated into since the
     file was written. Unlike a direct run, one value the registry refuses rolls back
     the whole file.
  3. **Run `verify.py`**, as after a direct run.

  The file is a snapshot. Generate it close to when you run it, because
  records changed in farmer profile or Master Data afterwards aren't in it.
  Locally it's about 4.5 KB per farmer.

The order to run the steps in: [Running the migration, start to
finish](#running-the-migration-start-to-finish).

Options:

| Option | Effect |
|---|---|
| `--batch-size N` | Farmers per transaction, in whole households. The default is 500. |
| `--workers N` | Processes preparing batches in parallel. The default is up to 4. |
| `--sql-out` | Writes `migration.sql` instead of loading. See "Two ways to load". |
| `--max-failures N` | Stops when N households failed in this run. The default is 100. |
| `--stop-on-error` | Stops after the first household that fails. By default it is recorded and the run goes on. |
| `--accept-source UUID` | Goes on although the registry was migrated from another farmer profile database |
| `--status` | Shows how far the migration is and what is open |
| `--no-finalize` | Doesn't queue the functional ids and scores |
| `--finalize-only` | Only queues them |
| `--ids ...` | Migrates only these Odoo partner ids |
