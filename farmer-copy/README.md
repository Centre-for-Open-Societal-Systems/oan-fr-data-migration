# Copy migrated farmers to another Farmer registry

Copies the farmers and households that the migration loaded on one Farmer registry into the
Farmer registry of another server, next to the farmers it has already. Each farmer gets a new
10-digit Farmer ID there (see "Farmer IDs"). Household IDs, record ids, lands, crops, livestock,
memberships and their history stay the same.

Two steps, joined by a pipe, because no single place needs to reach both servers:

1. `export.sql`: plain SQL for `psql`, run beside the source database in one read-only
   transaction. It writes one stream to standard output and nothing to disk.
2. `load.sh`: run beside the target. It reads the whole stream, checks it, and only then opens
   the target database and its ID generator database.

```
psql -X -q -A -t <source connection> < export.sql | load.sh [--apply]
```

**Without `--apply` a run is a trial: everything is done and checked, then rolled back.**
`--apply` is the only thing that saves.

## What you need

| Where | Needs |
|---|---|
| beside the source | `psql` 11 or newer and a PostgreSQL server 11 or newer; `openssl` 3.0 if the stream is encrypted. Nothing is installed |
| beside the target | Bash 5, `psql`, coreutils (`timeout`, `sha256sum`, `wc`, `tr`, `cat`, `dirname`, `rm`), `openssl` 3.0 if encrypted |
| in the middle | what starts the two commands, for example `ssh` |

Tested with Bash 5.3 and PostgreSQL 16.9 on Windows (Git Bash). **Not run on Linux.**

`load.sh` needs two database sign-ins of its own: the Farmer database and the ID generator
database, which has its own user. Put them in a libpq
[service file](https://www.postgresql.org/docs/current/libpq-pgservice.html) that only you can
read (`chmod 600`); never give a password on the command line.

| Setting (environment) | |
|---|---|
| `PGSERVICEFILE` | the service file |
| `TARGET_SERVICE` | service name of the target registry's database |
| `IDGEN_SERVICE` | service name of the target's ID generator database |
| `MDS_SERVICE` | optional: the target's Master Data database. Without it the output says Master Data ids were not checked |
| `LOCK_TIMEOUT` | longest wait for a lock (default `5s`) |
| `STATEMENT_TIMEOUT` | longest single statement (default `60s`) |
| `WAIT_LIMIT` | longest wait for an answer from a database, seconds (default `300`) |
| `RUN_LIMIT` | longest life of one database session, seconds (default `900`); a session may wait that long, idle in its transaction, while another works |
| `ID_LIST` | needed with `--apply`: a new file for the list of old and new Farmer IDs (see "Farmer IDs") |

| Option | |
|---|---|
| `--apply` | save |
| `--no-scores` | do not queue completion scores for the copied farmers |
| `--allow-shared-phone` | copy although another farmer on the target has one of the phone numbers |
| `--accept-reserved` | go on although numbers to be copied (household IDs) are already TAKEN in the ID generator with no record on the target |

The export takes `-v lock_timeout=` and `-v statement_timeout=` (default `5s`, `10min`).

### A larger copy

A larger copy takes longer, and three limits can end it: `STATEMENT_TIMEOUT` (each statement;
the target reading the stream is one), `WAIT_LIMIT` (each answer of a database) and `RUN_LIMIT`
(each session from its start to the end of the run, the waiting included). Raise them before a
large copy. A run they end saves nothing, unless it says `NOT CONFIRMED`.

Measured with 5,000 made-up farmers: with the default `STATEMENT_TIMEOUT` of 60 s, on a heavily
loaded Windows computer, a trial stopped while the target was still reading the stream
(`SQLSTATE 57014`). No values that are enough for a copy of this size have been measured to the
end, and the real registry's schema has not been tried.

## Run guide for a trial

Words in capitals are placeholders.

### 1. Prepare

Beside the target: put `load.sh` and `sql/` in a new folder of their own, write the service
file, and make a key pair for this one run. The private half never leaves this place.

```
mkdir -m 700 TOOL_DIR && cd TOOL_DIR      # then put load.sh, sql/ and pg_service.conf here
chmod 600 pg_service.conf
openssl req -x509 -newkey rsa:3072 -nodes -days 1 -subj /CN=farmer-copy -keyout key.pem -out cert.pem
chmod 600 key.pem
```

Check the two sign-ins. The first command lists tables the target user may not write (it
should print nothing), the second must print `t`:

```
PGSERVICEFILE=$PWD/pg_service.conf psql -X -A -t "service=TARGET" -c "select tablename from pg_tables where schemaname = 'public' and tablename like 'g2p\_%' and not has_table_privilege(quote_ident(tablename), 'INSERT') and (tablename like 'g2p\_register\_%' or tablename = 'g2p_completion_score_computation_queue') and tablename not in ('g2p_register_definitions', 'g2p_register_sections', 'g2p_register_ui_tabs')"
PGSERVICEFILE=$PWD/pg_service.conf psql -X -A -t "service=IDGEN" -c "select has_table_privilege('id_pool_farmer', 'SELECT') and has_table_privilege('id_pool_farmer', 'INSERT') and has_table_privilege('id_pool_farmer', 'UPDATE') and has_table_privilege('id_pool_household', 'UPDATE')"
```

The source sign-in needs to read the registry tables and the `migration` schema.

Copy the public half, `cert.pem`, beside the source (it is not a secret), and `export.sql` to
the machine in the middle.

### 2. The trial, one command in the middle

`SOURCE_CONNECTION` stands on a command line, so it must be a service name without a password
(the password comes from the service file or `~/.pgpass` beside the source), never a connection
string that holds one.

On Windows start it in **Git Bash, not PowerShell** (PowerShell changes what goes through a
pipe).

```
set -o pipefail
ssh SOURCE_HOST 'set -o pipefail; psql -X -q -A -t "SOURCE_CONNECTION" | openssl cms -encrypt -binary -aes-256-cbc -outform PEM CERT_PATH/cert.pem' < export.sql |
ssh TARGET_HOST 'set -o pipefail; cd TOOL_DIR && openssl cms -decrypt -inform PEM -inkey key.pem | PGSERVICEFILE=$PWD/pg_service.conf TARGET_SERVICE=TARGET IDGEN_SERVICE=IDGEN MDS_SERVICE=MDS bash load.sh'
echo "exit $?"
```

**Use `MDS_SERVICE` in the full trial**: add the target's Master Data database to the service file
as `MDS`. Only then are the location ids and codes of the copied rows checked. The sign-in only
needs to read.

The machine in the middle sees only the encrypted text, and writes and logs none of it. Do not
add `tee`, a redirection to a file or `set -x`. If a database runs in a pod, the remote command
is the same, run through whatever runs a command in the pod with standard input passed in.

The encryption hides the rows on the way. It does not prove who sent the stream: anyone who
has `cert.pem` can make one the load accepts. Run the load only on a stream you started.

### 3. A good result

```
Export stream: complete, N rows
...
New Farmer IDs taken from the ID generator: F
...
Master Data ids: checked, none missing
...
Result: nothing was saved (trial run)
exit 0
```

with `already there` and `changed` at 0 on a first run, and no `Stopped because:`. In a trial the
numbers counted as taken are rolled back with everything else: none is used up.

| Refusal | Means |
|---|---|
| `the export stream is empty` | the export or the decryption failed; read the lines above |
| `... is refused: a line starts with a backslash` | this is not a stream export.sql wrote |
| `holds a control character` | a stored value has a line break or the like; correct it at the source |
| `an answer was not as expected` | a database answered something the tool does not accept |
| `... is cut off` | the connection or a command stopped before the end |
| `... is changed`, `lines are missing or added` | what arrived is not what left the source |
| `... from another version of the tool` | `export.sql` and `load.sh` are not from the same copy |
| `the target has no table` / `no column`, `column type differs`, `the target requires` | the two registries are on different versions |
| `insert trigger` | inserting on the target would set something else off |
| `... ids ... that the target does not have` | the target's register, section or tab setup differs |
| `... already used by another record on the target` | a Farmer ID, household ID, record id, Fayda or phone number belongs to someone else |
| `numbers already TAKEN`, `too few free Farmer numbers` | see "ID generator" below |
| `an old Farmer ID is also in` a column | a copied value besides the ID, search text and name holds an old Farmer ID; correct it at the source |
| `a Farmer ID that is not the new one would be copied` | a farmer or a history version holds another `FR-` number; correct it at the source |
| `ID_LIST` | the list of Farmer IDs has no place it can safely go |
| `ids missing in the target's Master Data` | a location or code the new rows use is not there |
| `source farmers without a Farmer ID`, `waiting for a new Fayda check`, `not selected`, `a table the copy does not know` | the source holds something the copy would get wrong |
| `database error, SQLSTATE` | a database refused; the message text is withheld because it can quote a row |
| `no answer within` | a database did not answer in time (often a lock held by someone else) |

Exit codes: 0 done, 1 an error, 2 stopped by a check, 64 wrong usage, 130 interrupted.
A failure on either side of a pipe gives a non-zero code because of `pipefail`.

### 4. Stopping it, and a dropped connection

**Ctrl+C on the machine in the middle does not stop an `--apply` load that is already running
on the target.** Stop it beside the target (`pkill -f load.sh`).

Press Ctrl+C at any moment of a trial. Nothing is saved: a change is saved only by a `COMMIT`,
which only an `--apply` run sends, after every check. A session that ends any other way is
rolled back by the database.

- The connection to the source side drops: the export ends, the load gets a cut-off stream and
  refuses it before touching a table.
- The connection to the target side drops before the whole stream has arrived: the same.
- It drops after that: the load beside the target may run on by itself. A trial still rolls
  back. An `--apply` run may or may not save (never a part); run a trial to see. To stop it
  there: `pkill -f load.sh`.

### 5. Saving (`--apply`)

Add `ID_LIST=LIST_PATH/farmer-ids-DATE.tsv` to the settings of `load.sh` and `--apply` to the
command. Keep `MDS_SERVICE`. `LIST_PATH` is a folder **on the target server, outside `TOOL_DIR`, on storage that
stays** when the server or its pod restarts. A temporary folder of a pod does not. The clean-up
must not delete the list.

### 6. Clean up

Beside the target, then remove `cert.pem` beside the source:

```
cd .. && rm -rf TOOL_DIR          # the tool, the service file and both halves of the key
psql -X -A -t "SOURCE_CONNECTION"  -c "select pid, state, xact_start from pg_stat_activity where application_name = 'farmer-copy'"
psql -X -A -t "TARGET_CONNECTION"  -c "select pid, state, xact_start from pg_stat_activity where application_name = 'farmer-copy'"
psql -X -A -t "IDGEN_CONNECTION"   -c "select pid, state, xact_start from pg_stat_activity where application_name = 'farmer-copy'"
```

The three queries should print nothing. `rm` does not wipe a disk block; the key is for one
run only.

## What is copied, and what is not

The records are those the migration wrote and has not removed (`migration.migrated_record`;
the choice is one line in `export.sql`). Intake drafts are left out.

- Copied: the register tables of households, farmers, household members, phones, lands, crops,
  livestock, farm inputs and membership details; their history tables; score tables.
- Written empty: photo references, land certificate references (and "certificate provided"
  becomes no), and the history's change request references. The history page then does not
  list the versions that had one; the run prints how many.
- Left out, and counted: change requests, document rows, queues, outgoing data.
- Left out and counted too: results of duplicate checks (`deduplication_register_results`). The
  registry shows them only on the change request they were made for, which is not copied.
- Kept as they are: user names, location ids, codes and words, including the three free-text
  land fields.

## Farmer IDs

- Every copied farmer gets a new ID, `FR-` and 10 digits, from the target's ID generator. The
  Farmer ID on the source is on no record of the target afterwards: the ID, the search text and
  the fallback name of the farmer and of its history take the new one. Nothing else of a row
  changes, and `legacy_farmer_id` is copied as it is, empty where it is empty.
- A history version that holds another `FR-` number than the farmer's (the farmer was numbered
  twice on the source) stops the run with a count; correct it at the source. A version with no
  `FR-` value (empty, or a temporary number) is copied as it is and counted.
- The new number is none that a record of the target holds, and none that is in any
  `legacy_farmer_id`.
- A later run finds a farmer by its record id and `legacy_farmer_id`, keeps its ID and takes no
  number.
- With `--apply` the old and new IDs of the farmers numbered in that run are written to the file
  named by `ID_LIST`, one pair a line with a tab between, readable by its owner only. It is never
  printed and never written over, and a path inside the tool's folder is refused. It is written
  before the save, so saved data always has it. **It is valid only if its last line is
  `# SAVED`**; without that line the run did not confirm the save, so do a trial run to see what
  is there (farmers counted "already there" were saved). A run that numbers no farmer writes no
  list. A trial writes none.
- Before it ends, in the same transaction, the run checks that every copied farmer has `FR-` and
  10 digits, that no two have the same, that no old ID is left in any copied table, and that
  `legacy_farmer_id` is as on the source.

## The checks

The stream ends with an end mark: the row count, the line count and a SHA-256 of every line;
a count and content hash per table are among those lines. The load refuses a stream that does
not match before it opens a database. The hash finds damage; it does not prove who wrote the
stream.

It stops before writing when the target lacks a column that holds data, a column type differs,
the target requires something the source does not have, a copied table has an insert trigger,
a register, section or tab id is missing, or an ID or number belongs to another record. After
writing, in the same transaction, it compares count and content of every table with the source,
checks that every link exists and that the target's earlier rows are unchanged.

A second run adds nothing twice. A record that is there and the same is counted "already
there". One that differs is counted "changed" and left as it is. A record deleted on the target
after a copy is added again.

Change requests still pending on the target are not searched for clashes: an ID, Fayda number or
phone number that only such a request holds is not found.

## ID generator

A new Farmer number is taken the way the generator gives one: a free one is locked and marked
TAKEN. Household numbers that are copied are marked TAKEN too, so the generator never gives them
out. Its transaction stays open while the target is written and checked, so a trial takes
nothing. With `--apply` the generator commits first and the target directly after it. If there
are too few free Farmer numbers the run stops; the generator fills its pool by itself.

Numbers stay TAKEN without a record only if the target's commit does not happen after the
generator's did; the output then says `NOT CONFIRMED`. A later run takes new Farmer numbers,
and prints how many TAKEN Farmer numbers no record of the target holds. For the household
numbers it stops and counts them. If they are from that failed run, run with
`--accept-reserved`. A TAKEN number can also
belong to a registration the target is still working on; check that none is pending before you
accept.

To free such numbers by hand, in the ID generator's database, for numbers you have checked no
farmer or household on the target has (`id_value` is the 10 digits after `FR-` or `HH-`):

```sql
UPDATE id_pool_farmer    SET status = 'AVAILABLE', issued_at = NULL WHERE id_value IN ('...');
UPDATE id_pool_household SET status = 'AVAILABLE', issued_at = NULL WHERE id_value IN ('...');
```

## What a trial run on a live database does

- It leaves no rows. The inserts and the generator's marks are rolled back.
- No sequence moves: the tables it writes take no sequence numbers. The output says so if a
  target column does.
- While it runs, it holds ordinary row-insert locks on the written tables and row locks on the
  generator numbers it marks. Staff can read and save as usual. A change to a table's
  definition (a deployment or restart of the registry's API) waits until the run ends, and
  others queue behind it: do not run during a deployment. The generator's own refill waits if
  it happens to make one of the marked numbers.
- It gives up rather than blocks: see the limits above.
- It uses transaction ids, and leaves dead rows and write-ahead log that the server cleans up.

## Rows and disks

The one file the tool writes is the list of old and new Farmer IDs (`ID_LIST`, with `--apply`
only). It writes no row to a file, on any of the three machines, and prints none. `load.sh`
holds the stream in memory: allow several times its size. The stream is limited to about 1 GB
(one value in the database holds it for the hash). A database server may spill a large sort to
its own temporary files, and its log may quote a row in an error.

## Completion scores

The registry computes a farmer's completion score only when a request is queued. The copy
queues one per section for each new farmer (`--no-scores` to skip).

## Land lookups after a copy

The NRLAIS land service looks up, every hour, registry lands that have no NRLAIS status. Without
a NRLAIS key its lookups fail before they start: lands and their status are not changed, only
its own queue gets rows, and it tries again every hour. If a key is set later, it looks up
every such copied land that has a Land ID, and Farmer approves NRLAIS land changes by itself:
size, land use, shape and status of those lands can change.

## Tests

```
PGBIN=<folder of initdb, pg_ctl, psql> bash farmer-copy/tests/test.sh
```

`TEST_PART=1` to `6` runs one part, so that parts can run side by side, each with its own
`TEST_PORT`.

It creates its own small PostgreSQL with made-up data and removes it. The test tables are a
stand-in with the column types and keys of the registry's models, not its schema. On Git Bash,
do not put `load.sh`'s own output into a pipe or `$( )` on the same machine: a second database
session then stalls until the time limit.
