# The production run: time, batches and workers

How long migrating all of farmer profile into production Gen2 takes, what it
needs, and the settings we recommend. The measurements are from the full
production dry run of 12 December 2026 and from test runs 21 and 22 on the test
registry (1.0.2-develop.71). The steps themselves are in the README,
[Running the migration, start to finish](../README.md#running-the-migration-start-to-finish).

## Summary

| | |
|---|---|
| Downtime (Gen2 closed to staff) | about 1.5 to 3 hours |
| Every farmer and household has its Gen2 number | about 2 hours after the load, with the settings below |
| Completion scores computed | about 1.5 days after the numbers, while Gen2 is in use |
| The migration Job | 1 pod: 4 worker processes and 1 writer, 1,302 batches of 500 farmers (the defaults) |
| Gen2's background workers, for the window only | round size 1,000 and 4 Celery worker pods, then back to 4 and 1 |
| Completion scores | queued after the numbers: load with `--no-completion-scores`, then `migrate.py --finalize-only` |

With Gen2's settings as they are (round size 4, one worker pod) the numbers
alone take 8 to 9 days and the completion scores about 160 days.

## What there is to migrate

From the production dry run (12 December 2026):

| | |
|---|---|
| Farmers in farmer profile | 650,959, in 645,678 household units (a household with its members, or a farmer alone) |
| Register farmers / households | 76,698 / 71,345 |
| Draft and rejected farmers (intake form submissions) | 569,233 |
| Numbers Gen2 gives (register farmers and households) | 148,043 |
| Completion scores (one per section, 36 sections a farmer) | about 2.76 million |

Drafts get their Gen2 Farmer ID when their submission is approved in Gen2, not
in the window.

## The migration Job

`migrate.py` splits the farmers into batches of whole households (`--batch-size`,
500 farmers by default): 1,302 batches. Four worker processes read farmer
profile and transform the batches in parallel (`--workers`, 4 by default); one
writer loads them into Gen2 in order, one transaction per batch.

| Dry run on production | Farmers | Time |
|---|---|---|
| `--limit 2000` | 2,000 | 29 s |
| `--limit 40000` | 40,000 | 121 s |
| `--all` | 650,959 | 951 s (16 minutes) |

A dry run loads every batch and rolls it back, so a real load takes about the
same: **16 to 20 minutes**. Preparing a batch took 1.3 to 2.6 s and writing it
0.4 to 0.7 s; the writer was busy 725 of the 866 seconds. The writer (Gen2's
database) is what limits the load, so more workers do not make it faster, and
1,000 farmers per batch would save 2 to 4 minutes at most. **Keep the defaults**:
they are what every test and the production dry run used.

| Step | Time | Basis |
|---|---|---|
| Dry run | 16 min | measured |
| Load | 16 to 20 min | measured dry run, plus the commits |
| Verify and health report | 15 to 30 min | estimate |
| Record history (plan, apply, validate) | 0.5 to 2 h | estimate, not measured at this size |
| **Downtime** | **about 1.5 to 3 h** | |

## Gen2's background work

The load puts the numbers and the completion scores in Gen2's queues, in bulk
(seconds). Gen2's own workers then do them:

```
 queue tables                                  Redis          Celery worker pods
 ┌────────────────────────────┐  every 20 s  ┌───────┐       ┌──────────────────────┐
 │ g2p_functional_id_          │ ───────────▶ │ tasks │ ────▶ │ pod 1: 4 processes   │
 │   generation_queue          │  the beat    └───────┘       │ pod 2, 3, 4 ...      │
 │ g2p_completion_score_       │  takes up to                 └──────────────────────┘
 │   computation_queue         │  N rows a queue
 └────────────────────────────┘
```

- **The beat** (one pod) takes up to N pending rows from each queue every 20
  seconds, marks them PROCESSING and hands them to the workers. **N is the
  round size**: `REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS`, 4 by default. A
  queue cannot go faster than N ÷ 20 rows a second: 0.2 a second at 4.
- **The worker processes** do the work: a number from the ID generator written
  to the record, or a section's score. One pod has 4 processes.
- Raise both together. A big round size with too few workers only piles tasks up
  in Redis; more workers with a round size of 4 wait.

Measured on the test registry, one worker pod with 4 processes:

| Round size | Numbers | Completion scores |
|---|---|---|
| 4 (run 22) | 356 in 30 minutes: 0.2 a second | 7,986 in 11 hours: 0.2 a second |
| 500 (run 21) | 642 in about 100 s: about 6 a second | at least 9,690 in 30 minutes: more than 5 a second |

What production has (Helm release `farmer-registry`, revision 7, chart
1.0.2-develop.41, read on 16 December 2026):

| Setting | Production |
|---|---|
| `registry.celeryBeat.envVars.REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS` (round size) | 4 |
| `registry.celeryWorker.replicaCount` (worker pods) | 1 |
| Worker processes per pod (`--concurrency` in `registry.celeryWorker.envVars.CELERY_OPTS`) | 4, with `--max-tasks-per-child=1`: each process starts again after every task (the test registry doesn't) |
| `registry.celeryBeat.replicaCount` | 1 (keep it at 1: two beats hand out the same rows) |
| ID generator pool | refills 5,000 numbers when fewer than 1,000 are left, checked every 30 s: enough for every option below |
| Database connections | up to 15 per worker process (pool 5, overflow 10) |

## The options

The speeds are test's, about 6 a second per worker pod; a queue's limit is the
round size ÷ 20 per second.

| Setup | Worker pods × processes | Round size | Numbers (148,043) | Completion scores (2.76 million) |
|---|---|---|---|---|
| Production today | 1 × 4 | 4 | 8 to 9 days | about 160 days |
| A: round size only | 1 × 4 | 500 | 6 to 7 hours | 5 to 6 days |
| **B: recommended** | **4 × 4** | **1,000** | **1.5 to 2 hours** | **1.3 to 1.5 days** |
| C: the most | 8 × 4 | 2,000 | about 1 hour | 16 to 20 hours |

**We recommend B, for the window only.** Every record has its number the same
day, and the scores, which change nothing in the records, fill in while Gen2 is
in use. C needs twice the database connections for a few hours saved.

Queue the completion scores after the numbers: with both at once, the 2.76
million score tasks share the workers with the numbers, and the numbers take
days instead of hours.

## How to change the settings

**On production**, the registry team sets them in the registry's Helm release,
in its own deploy, for the window:

```yaml
registry:
  celeryBeat:
    envVars:
      REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS: "1000"
  celeryWorker:
    replicaCount: 4
```

and removes the override once the queues are empty. A `kubectl` change on
production would be undone by the next Helm upgrade, or forgotten.

**On the test registry or staging**, `deploy/numbering-window.sh` does it with
kubectl, and puts it back:

```sh
deploy/numbering-window.sh <namespace> status
deploy/numbering-window.sh <namespace> raise 1000 4     # round size, worker pods
deploy/numbering-window.sh <namespace> restore
```

## On the day

The README's steps, with these settings:

1. **Step 3:** pause the beat (`kubectl scale ... --replicas=0`).
2. **Step 5:** `migrate.py --all --no-completion-scores`. The numbers are queued, the scores not.
3. **Steps 6 to 7:** verify, link the files, record history, health.
4. **Step 8:** raise the settings (round size 1,000, 4 worker pods), start the beat
   again. Watch until every request is COMPLETED, about 2 hours:
   `SELECT id_allocation_status, count(*) FROM g2p_functional_id_generation_queue GROUP BY 1;`
5. **Step 8b:** `migrate.py --finalize-only` queues the completion scores (nothing
   else: a record with its number is not queued again). Gen2 can open to staff.
6. **Step 9:** `health.py` once "Completion scores waiting" is 0, about 1.5 days
   later. Then put the settings back (round size 4, one worker pod).

## Still to settle before production

- **Production's workers are probably slower than test's**: each process starts
  again after every task (`--max-tasks-per-child=1`). Test run 23 measures it
  with production's worker settings.
- **Four pods four times as fast** is not measured yet. The database (up to 240
  connections for 16 processes) and Redis must keep up.
- **Rows left PROCESSING.** In run 21, 64 number requests and 5,970 score rows
  stayed PROCESSING. Every record had its number; whether those scores were
  computed is not known. For the registry team.
- **Gen2's shared storage on production** (Harvester RWX volumes) does not mount
  new volumes: the migration Jobs cannot start until it is fixed.
- **The registry upgrade**: 23 households failed the dry run with "numeric field
  overflow" (land sizes). Land sizes as floats (farmer-registry PR 443), the
  NRLAIS columns and the Data Migration intake form come with the upgrade.
