# The production run: time, batches and workers

How long migrating all of farmer profile into production Gen2 takes, what it
needs, and the settings we recommend. The measurements are from the full
production dry run of 12 December 2026 and from test runs 21, 22 and 23 on the
test registry (1.0.2-develop.71). The steps themselves are in the README,
[Running the migration, start to finish](../README.md#running-the-migration-start-to-finish).

## Summary

| | |
|---|---|
| Downtime (Gen2 closed to staff) | about 1.5 to 3 hours |
| Every farmer and household has its Gen2 number | about 1 hour after the load, with the settings below |
| Completion scores computed | about 15 hours after the numbers, while Gen2 is in use |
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
  queue cannot go faster than N ÷ 20 rows a second: 0.2 a second at 4, 50 at 1,000.
- **The worker processes** do the work: a number from the ID generator written
  to the record, or a section's score. One pod has 4 processes.
- Raise both together. A big round size with too few workers only piles tasks up
  in Redis; more workers with a round size of 4 wait.

Measured on the test registry:

| Run | Settings | Numbers | Completion scores |
|---|---|---|---|
| 22 | round size 4, 1 worker pod | 356 in 30 minutes: 0.2 a second | 7,986 in 11 hours: 0.2 a second |
| **23** | **round size 1,000, 4 worker pods** | **all 757 in 26 seconds** (one round) | **all 15,804 in 5 minutes: 1,000 every 20 s, each round done in 3.6 to 3.8 s** |

In run 23 the workers finished each round of 1,000 in under 4 seconds, about
270 a second, and then waited for the next round: the round size, not the
workers, set the speed. (Run 21, round size 500 and one pod, is left out: its
speeds were read from the queue's status, which Gen2 does not keep up to date,
see below.)

What production has (Helm release `farmer-registry`, revision 7, chart
1.0.2-develop.41, read on 16 December 2026):

| Setting | Production |
|---|---|
| `registry.celeryBeat.envVars.REGISTRY_CELERY_BEAT_NO_OF_TASKS_TO_PROCESS` (round size) | 4 |
| `registry.celeryWorker.replicaCount` (worker pods) | 1 |
| Worker processes per pod (`--concurrency` in `registry.celeryWorker.envVars.CELERY_OPTS`) | 4, with `--max-tasks-per-child=1`: each process starts again after every task (the test registry doesn't) |
| `registry.celeryBeat.replicaCount` | 1 (keep it at 1: two beats hand out the same rows) |
| ID generator pool | refills 5,000 numbers when fewer than 1,000 are left, checked every 30 s: about 160 a second |
| Database connections | up to 15 per worker process (pool 5, overflow 10) |

## The options

| Setup | Worker pods × processes | Round size | Numbers (148,043) | Completion scores (2.76 million) | Basis |
|---|---|---|---|---|---|
| Production today | 1 × 4 | 4 | 8 to 9 days | about 160 days | measured speed (run 22) |
| A | 1 × 4 | 500 | about 1.7 hours | about 1.3 days | round-size limit (25 a second), if one pod keeps up |
| **B: recommended** | **4 × 4** | **1,000** | **about 50 minutes** | **about 15 hours** | **round-size limit (50 a second), measured in run 23** |
| C | 4 × 4 | 5,000 | about 15 minutes (the ID generator's pool sets the limit) | about 3 hours | not tried: 5 times the database load |

**We recommend B, for the window only.** It is what run 23 measured, and it has
room to spare: it needs 50 tasks a second where test's workers did about 270, so
it holds even if production's workers, which start again after every task, are
several times slower. Every record has its number within the hour, and the
scores, which change nothing in the records, fill in while Gen2 is in use. C
could be tried on the test registry first if 15 hours for the scores is too long.

Queue the completion scores after the numbers: with both at once, the 2.76
million score tasks share the rounds with the numbers.

**Gen2 does not keep the queue's status up to date.** In run 23 it left 611 of
the 757 number requests and 15,506 of the 15,804 score rows PROCESSING after
doing every one of them: every farmer and household had its number, every score
was computed. So:

- the numbers are done when no farmer or household has a `TEMP-` placeholder
  left, not when the requests are COMPLETED;
- the health report counts a score as done when it is computed, whatever its
  row's status;
- the migration's queueing (step 8b and later runs) treats a number request
  as still running only if it is PENDING or was taken in the last 15 minutes;
- a request left PROCESSING is never tried again by Gen2: one whose number or
  score is missing has to be set back to PENDING. For the registry team.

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
   again. Wait until no record has a `TEMP-` placeholder, about an hour:
   `SELECT (SELECT count(*) FROM g2p_register_farmers WHERE functional_record_id LIKE 'TEMP-%') + (SELECT count(*) FROM g2p_register_households WHERE functional_record_id LIKE 'TEMP-%');`
5. **Step 8b:** 15 minutes after the last placeholder has gone, `migrate.py
   --finalize-only` queues the completion scores (nothing else: a record with its
   number is not queued again). Before that, a number request Gen2 took may still
   be running and the queueing refuses; run it again. Gen2 can open to staff.
6. **Step 9:** `health.py` once no score row is PENDING and "Completion scores
   waiting" is 0, about 15 hours later. Then put the settings back (round size 4,
   one worker pod).

## Still to settle before production

- **Production's workers** start again after every task
  (`--max-tasks-per-child=1`): slower than test's, by how much is not measured.
  Setup B leaves room for that (see above).
- **Database connections**: 16 worker processes can open up to 240. Check the
  limit of the registry's database before the window.
- **Requests left PROCESSING** (see above): for the registry team.
- **Gen2's shared storage on production** (Harvester RWX volumes) does not mount
  new volumes: the migration Jobs cannot start until it is fixed.
- **The registry upgrade**: 23 households failed the dry run with "numeric field
  overflow" (land sizes). Land sizes as floats (farmer-registry PR 443), the
  NRLAIS columns and the Data Migration intake form come with the upgrade.
