# Reading the reports

There are three workbooks. **Start with the health report. Open the others when it sends you there.**

| | Health report | Migration report | Verify report |
|---|---|---|---|
| File | `health-report.xlsx` | `migration-report.xlsx` | `verify-report.xlsx` |
| Made by | `./run.sh health` | `./run.sh migrate` | `./run.sh verify` |
| Answers | **Is it good enough to sign off?** | **Which household, which record, and why?** | **Which value differs from Gen1?** |
| Open it | First | When you need to know which farmer it is | When values don't match |
| Holds | Counts only | Names, numbers and IDs | Names, numbers and IDs |
| Folder | `out/<time>-health/` | `out/<time>-migrate/` | `out/<time>-verify/` |

[`examples/`](examples) has one of each, made from invented data: use them to follow along.

## In five minutes

1. Open `health-report.xlsx`. The first sheet, **Summary**, says in a few sentences how many farmers and households
   arrived completely, partly or not at all, and why. For the checks, go to **Overview**.
2. On **Overview**, look at **Overall** (B2). Green: nothing to do. Amber: something to look at. Red: can't be signed off.
3. Below it, the line **Comparison of values (verify)** says whether the values were compared. If not, do that
   first.
4. Go down **What is not green**. For each row read **What it means** and **What to do**.
5. Click **Where** to see the number on its own sheet.
6. If you need to know which farmer, open `migration-report.xlsx`, sheets **Failed households**,
   **Conflicts** or **Issues**.

## The colours

| Result | Meaning | Example |
|---|---|---|
| `GREEN` | As it should be | 0 households failed |
| `AMBER` | Needs a look, or is not finished | 97% of phones are in; the rest have a reason |
| `RED` | **Blocks sign-off** | A land is missing, and nothing says why |
| `NOT CHECKED` | Not measured yet. Never counts as green | `verify` has not run |
| `INFO` | A number to know, without a target | 18 draft farmers became `ACTIVE` |

**Overall** is red if anything that blocks sign-off is red; else amber if anything is amber or not
checked; else green. One red is enough: it isn't an average.

Amber is not a failure. Many loads end amber: somebody looks at each item and accepts it.

## Words used in the reports

| Word | What it means here |
|---|---|
| Gen1 | The old system, farmer profile (Odoo). The data comes from here. |
| Gen2 | The new system, the Farmer Registry. The data goes to here. |
| Load | One run of the migration that writes data into Gen2. |
| Number | The ID people use: FR-... for a farmer, HH-... for a household. A farmer who has one in Gen1 keeps it. The others, and all households, get one from Gen2 after the load. Until then Gen2 shows TEMP-... |
| Score | The completion score: how much of a farmer's form is filled in. It is not migrated: Gen2 calculates it after the load, because the migration asks it to. |
| Both IDs | The ID a record has in Gen1 and the ID it has in Gen2. They are saved side by side, so that one can be found from the other. |
| Recorded reason | When the migration leaves something out it writes down why. The reasons are in migration-report.xlsx, sheet Issues. |
| Update | A later load writes Gen1's changes over the Gen2 records it loaded before, unless staff have edited the household in Gen2 since. Each value it changed is in migration-report.xlsx, sheet Updated. |
| Conflict | A household that changed in Gen1 and was also edited by staff in Gen2. The migration does not touch it: a person decides. They are in migration-report.xlsx, sheet Conflicts. |
| Set inactive | A record that is no longer in Gen1 (deleted, or no longer part of its household) gets the status INACTIVE in Gen2, one archived in Gen1 the status ARCHIVED. Nothing is deleted from Gen2. |

## The health report, sheet by sheet

Open [`examples/health-report-example.xlsx`](examples/health-report-example.xlsx) and follow along. Its
data is invented, and problems were put in on purpose, so its overall result is red.

### Summary

The first sheet, for someone who reads nothing else. It has no checks of its own: its numbers come from the others.

| On the sheet | What it tells you |
|---|---|
| **The sentences at the top** | How many farmers Gen1 has, and how many are in Gen2 completely, with something left out, or not at all. The same for households. |
| **Farmers** and **Households** | The same numbers as a table, with the share of Gen1. *Fully*: nothing was left out for the farmer or any of their records. *Partially*: at least one value was left out for a recorded reason. *Not migrated*: not in Gen2, split by why (failed, not added, left out, not reached yet, unexplained). |
| **Why farmers are migrated partially** | The most common reasons, with how many farmers have each. A farmer with two values left out for one reason counts once. |
| **What came along** | For each kind of record, and for photos, documents and the history of changes: how many Gen1 has and how many are in Gen2. |
| **Values lost without a reason** | Should be 0. A value left out with no recorded reason is not in *partially*: it is here. |
| **Blocking checks that are red** | Should be 0. **Overview** lists them. |

### Overview

Start here for the checks. From top to bottom:

| On the sheet | What it tells you |
|---|---|
| **Overall** | Green, amber or red: can the migration be signed off? Red means no |
| **Last load** | Which run of the migration these results are about. The name starts with its date and time |
| **Measured (database time)** | When these results were taken, and by which command |
| **Comparison of values (verify)** | Whether `verify` has compared every value in Gen2 with Gen1 since that load, and whether it passed. If it says that it has not run, run `verify` and then `health` before you go on. `verify` fails on anything that is missing, even when the migration recorded why; this report asks whether it is explained. So `verify` can fail while this report is amber |
| **The table of areas** | One row for each of the first four sheets: its result, and how many of its checks are red, amber, not checked and green. Click a name to go to the sheet. Each sheet is explained below |
| **What is not green** | Every problem, the worst first: how many records, what it means, what to do, and under **Where** a link to its number |
| **The colours** | What each result means |

### The areas, their metrics and their checks

A **metric** is one thing that is measured. A **check** is a metric with a target, so that it can be
green, amber or red. Some metrics are measured once for each kind of record (farmer, household, member,
phone, land, crop, livestock, farm inputs, membership details), and are then several checks: "Unexplained" is one metric and nine checks. A metric
without a target is a number to know (INFO), and not a check.

| Area | What it is about | Metrics | Checks |
|---|---|---|---|
| Reconciliation | Is every Gen1 record accounted for? It counts where each one ended up. | 19 | 49 |
| Run health | Did the loads finish, what failed, and has Gen2 given out numbers and calculated scores? | 29 | 10 |
| Quality | Are the values in Gen2 right and complete, and are the records linked correctly? | 47 | 36 |
| IDs | Can every record be traced back to Gen1, and did the IDs people use come across? | 18 | 25 |
| By region, source and status | Is one group of farmers worse off than the others? | 1 | none |
| Summary | The migration in a few numbers: how many farmers and households arrived completely, partly, or not at all. | 16 | none |
| **Total** | | **130** | **120** |

The numbers are always the same. The colours on the Overview add up to the checks. The metrics of each
area are listed below, all of them, under the names they have in the workbook.

### Reconciliation

Is every Gen1 record accounted for? It counts where each one ended up.

One row for each kind of record. **In each row, columns D to L add up to column C, "In Gen1".** Example,
lands in the example workbook (row 6):

| C: In Gen1 | D: Loaded | E: Failed | F: Not added | G: Left out | H: Out of scope | I: Out of scope since, set inactive | J: Out of scope since, still active | K: Not reached yet | L: Unexplained | M: Adds up |
|---|---|---|---|---|---|---|---|---|---|---|
| 361 | 356 | 2 | 0 | 0 | 0 | 2 | 0 | 0 | **1** | yes |

Gen1 has 361 lands. 356 are in Gen2. 2 belong to a household that failed to load. 2 were loaded, and were
removed in Gen1 afterwards: a later run set them inactive. 1 should be in Gen2 and is not, and
nothing says why: this makes the row red.

**Where do the reasons come from?** The migration script writes them, by itself, at the moment it leaves
something out. For example, it can't read the phone number `12ab`: it loads the farmer without it, and
writes "not a readable Ethiopian number" into its issues table. Nobody types a reason, and there is no way
to give one by hand. People only decide whether a reason is acceptable, and they record that decision
outside the script, at sign-off.

**So "Loaded" does not have to be 100%.** A record that was left out with a reason, or is out of scope, is
accounted for. What has to be 0 is "Unexplained".

**Left out or out of scope?** They are different:

| | Left out | Out of scope |
|---|---|---|
| Should it be in Gen2? | Yes, but the migration could not bring it | No, the migration is not meant to |
| Why | A problem with that record, e.g. a phone number that can't be read | A rule for all records like it, e.g. the number is disabled |
| Where to see it | `migration-report.xlsx`, sheet Issues: one row for each, with its reason | Below the table on this sheet: how many, for each rule |

The rules for out of scope are:

| Kind of record | Not migrated when |
|---|---|
| Farmer | The answer to "Are you a farmer?" is not yes (a household member only) |
| Household | No active farmer is in it |
| Member | The membership has ended, or no active farmer is in the household |
| Phone | The number is disabled; a person who is not a farmer has their numbers on their household member record |
| Land, crop, livestock, farm inputs, membership details | Not out of scope: a farmer's records follow the farmer (a person who is not a farmer has none in Gen2: reported) |

**Draft, rejected, update-requested, disabled and archived farmers are in scope and are migrated**
(decided 8 Dec 2026): approved and update-requested farmers ACTIVE, draft, rejected and disabled ones
INACTIVE with the reason, archived ones ARCHIVED.

**Out of scope since** is for a migration that is run again after the full load (see "After a later
run" below): records that were loaded, and that Gen1 has since deleted or taken out of their household.
A later run over every farmer sets them inactive in Gen2. Until it has, they are "still active", which is
red.

The other columns: "Should be loaded" is In Gen1 without what is out of scope, now or since. "Deleted from
Gen1 since" counts records that were loaded and are now deleted from Gen1 altogether, so they are not
among Gen1's records in column C. "Made for lone farmers" is extra: households that Gen2 needs and Gen1
doesn't have.

| Metric | Target | Blocks sign-off | What it means | What to do when it is not green |
|---|---|---|---|---|
| In Gen1 | none |  | How many of this kind of record Gen1 has, including archived ones. |  |
| Loaded | none |  | These records are in Gen2. |  |
| Failed | none |  | These records are not in Gen2. Something in their household could not be loaded, so nothing of that household was. | See 'Households that failed to load' on the sheet Run health. |
| Not added | none |  | These records are not in Gen2. They were added to Gen1 after their household was loaded, and no load has updated the household since, or the household is a conflict. | Run migrate with --all again: it adds them. For a conflict, see 'Conflicts not settled' on the sheet Run health. |
| Left out | none |  | These records are not in Gen2, because of a rule or a problem the migration met, and it wrote down the reason itself. For example, a phone number that cannot be read. | Open migration-report.xlsx, sheet Issues, to see the reason. Accept it, or correct the record in Gen1 before the production load. |
| Out of scope | none |  | The migration is not meant to take these records. The rules: the phone number is disabled; the membership has ended; no active farmer is in the household. Draft, rejected, disabled and archived farmers are not out of scope: they are migrated (archived ones ARCHIVED). |  |
| Out of scope, by reason | none |  | How many of the out-of-scope records each rule applies to. Listed below the table. |  |
| Out of scope since, set inactive | none |  | These records were loaded, and are out of scope now: for example, the membership ended in Gen1 afterwards. A later load gave them the status INACTIVE in Gen2, or a person decided to keep them as they are. |  |
| Out of scope since, still active | 0 | **yes** | These records were loaded, and are out of scope now, but are still active in Gen2. | Run migrate with --all: at its end it sets them inactive. If they stay, see 'Conflicts not settled' on the sheet Run health. |
| Not reached yet | 0 |  | No load has come to these records yet, because the last one stopped early or because they are new in Gen1. | Run migrate again. |
| Unexplained | 0 | **yes** | These records should be in Gen2 and are not, and nothing says why. They may have been deleted in Gen2, or never loaded. | Find out why before signing off. Start by asking whether anyone deleted records in Gen2. |
| Loaded, of what should be | 100% |  | How many of the records that should be in Gen2 are there. | Look at the other columns of the same row on the sheet Reconciliation. They show where the rest are. |
| Deleted from Gen1 since, set inactive | none |  | These records were loaded, and deleted from Gen1 afterwards. A later load gave them the status INACTIVE in Gen2, or a person decided to keep them as they are. |  |
| Deleted from Gen1 since, still active | 0 | **yes** | These records were loaded, and deleted from Gen1 afterwards, but are still active in Gen2. | Run migrate with --all: at its end it sets them inactive. If they stay, see 'Conflicts not settled' on the sheet Run health. |
| Made for lone farmers | none |  | The households the migration makes: one for a farmer who has none in Gen1 and is marked household head. A farmer in none who is not marked head gets no household (decided 9 Dec 2026). |  |
| People: in Gen2 once, as a Farmer or a household member | 100% |  | Every active person in Gen1, against Gen2's Farmer records and the household member records of the people who are not farmers. It is not Farmers plus Members: most farmers have both records. It shows that every person arrived, whichever record they became. Someone who is not a farmer and in no household is not counted: they are not migrated. | Look at the two lines below it, and at the sheet Reconciliation for farmers and members. |
| Farmers (a farmer: yes): Farmer records | 100% |  | The people whose answer to 'Are you a farmer?' is yes in Gen1 (an empty answer is not a yes), against the Farmer records in Gen2. | Look at the farmer rows of the sheet Reconciliation: they show where the rest are. |
| Not farmers (a farmer: no or not answered): household members only | 100% |  | The people who answered no to 'Are you a farmer?' in Gen1, or did not answer. They have a household member record in Gen2 and no Farmer record. Those in no household are not counted: they have nothing to be a member of, and are not migrated. | Look at the member rows of the sheet Reconciliation: they show where the rest are. |
| Farmer records of people who are not farmers | 0 | **yes** | Farmer records in Gen2 whose 'Is a farmer' is no. The migration makes none: someone who is not a farmer is a household member only. | Find out how they got there before signing off. |


### Run health

Did the loads finish, what failed, and has Gen2 given out numbers and calculated scores?

It has 9 checks: whether the last load completed; households that failed, that changed, and that were left
out because a number is taken; farmer and household numbers that are not queued or failed; and scores that
failed.

| Metric | Target | Blocks sign-off | What it means | What to do when it is not green |
|---|---|---|---|---|
| Last run completed | Yes | **yes** | Whether the last load ran to its end. | Run migrate again. It goes on where it stopped. |
| Last run: seconds | none |  | How many seconds the last load took. |  |
| Last run: farmers loaded | none |  | How many farmers the last load put into Gen2. Farmers already there are not counted. |  |
| Last run: farmers per minute | none |  | How fast the last load was. |  |
| Runs by how they ended | none |  | How many loads there have been, and how each ended. COMPLETED: ran to the end. COMPLETED_WITH_FAILURES: ran to the end, with some households left out. COMPLETED_WITH_CONFLICTS: ran to the end, and left conflicts for a person to decide. STOPPED: someone stopped it. FAILED: it could not go on. INTERRUPTED: it was killed. |  |
| Households that failed to load | 0 | **yes** | Something in these households could not be loaded, so nothing of them is in Gen2. | Open migration-report.xlsx, sheet Failed households. Correct the record in Gen1, then run migrate again. |
| Failed households by kind of error | none |  | How many of the failed households had each kind of error. |  |
| Failed households by age | none |  | How long ago the failed households first failed. |  |
| Households left out because a farmer's number is taken | 0 |  | A farmer in this household has a number (FR-...) that another farmer already has in Gen2. | Decide whose number it is, correct the other one, and run migrate again. |
| Households not compared with Gen1 | Reviewed |  | These households are in Gen2, but could not be compared with Gen1: Gen1 could not be read for them, or part of them was in Gen2 from before the migration kept its records. They are not updated. | Open migration-report.xlsx, sheet Not compared. Ask the migration team. |
| Conflicts not settled | 0 | **yes** | These households changed in Gen1, and staff have also edited them in Gen2 since they were loaded. The migration has not touched them: Gen2 does not show Gen1's change. | Open migration-report.xlsx, sheet Conflicts, and decide for each household. To keep Gen2 as it is, run migrate with --resolve and the household. To write Gen1 over the edits made in Gen2, run migrate with --overwrite and the household. |
| Values updated from Gen1 since the first load | none |  | How many values later loads wrote over in Gen2, because they changed in Gen1. |  |
| Values written over edits in Gen2 by a person's decision | none |  | How many values were written over with Gen1's in households staff had edited in Gen2, because a person decided so (migrate --overwrite). The value staff had entered is in migration-report.xlsx, sheet Updated, column Before. |  |
| Records added to households that were in | none |  | How many records later loads added to households already in Gen2, such as a new phone or land. |  |
| Records kept in Gen2 by a person's decision | none |  | Records that are no longer in Gen1, which a person decided to keep as they are in Gen2 (migrate --resolve). |  |
| Farmer drafts in the farmer intake form (no number until approved) | none |  | Farmers who were drafts in Gen1. They are submissions in Gen2's farmer intake form, not register records, and have no Farmer ID: Gen2 gives one when the submission is approved. |  |
| Farmer numbers copied from Gen1 | none |  | These farmers had a number (FR-...) in Gen1 and have the same one in Gen2. |  |
| Farmer numbers: none in Gen1, none given | none |  | These farmers had no number in Gen1. The migration does not ask Gen2 for one, so they have none in Gen2 either. |  |
| Farmer numbers generated by Gen2 | none |  | These farmers had no number in Gen1. Gen2 has given them one. |  |
| Farmer numbers waiting | none |  | These farmers are waiting for Gen2 to give them a number. Gen2 shows TEMP-... until then. | Wait, and run health again. If it does not go down, ask the registry team whether the worker is running. |
| Farmer numbers not queued | 0 |  | These farmers have no number, and Gen2 has not been asked for one. | Run migrate --finalize-only. |
| Farmer numbers failed | 0 |  | Gen2 tried to give these farmers a number and gave up. Gen2 shows TEMP-... | Ask the registry team: the error is in Gen2's queue. |
| Household numbers generated by Gen2 | none |  | Gen2 has given these households a number (HH-...). |  |
| Household numbers waiting | none |  | These households are waiting for Gen2 to give them a number. Gen2 shows TEMP-... until then. | Wait, and run health again. If it does not go down, ask the registry team whether the worker is running. |
| Household numbers not queued | 0 |  | These households have no number, and Gen2 has not been asked for one. | Run migrate --finalize-only. |
| Household numbers failed | 0 |  | Gen2 tried to give these households a number and gave up. Gen2 shows TEMP-... | Ask the registry team: the error is in Gen2's queue. |
| Completion scores done | none |  | Gen2 calculates how much of each farmer's form is filled in, section by section. This is how many sections are done. |  |
| Completion scores waiting | none |  | These sections are waiting for Gen2 to calculate their score. | Wait, and run health again. If it does not go down, ask the registry team whether the worker is running. |
| Completion scores failed | 0 |  | Gen2 tried to calculate these scores and gave up. | Ask the registry team: the error is in Gen2's queue. |

### Quality

Are the values in Gen2 right and complete, and are the records linked correctly?

It has 36 checks: 2 that come from `verify`; values lost without a reason, for each of 8 kinds of record;
typed free-text answers that Gen2 has no place for; 10 rules about links, heads and primary phones; 2 about farmers and households with no Gen1 row id (`legacy_id`); 2 about shared Fayda IDs;
8 about Gen1's record history (`history.py`), which health counts itself, from Gen1's audit database and the registry; and 3 about
photos and documents (photos of farmers; certificates of lands; documents of farmers), counted in Gen1 and in Gen2. The history checks
are NOT CHECKED until `history.py apply` has run, and the first two also when `AUDIT_DSN` is not set for health. The photo
and document checks are NOT CHECKED until `gen1-photos-to-garage` and `minio-to-garage` have written their maps.

What needs attention comes first. The sheet can be filtered by **Result** or **Metric**.

| Metric | Target | Blocks sign-off | What it means | What to do when it is not green |
|---|---|---|---|---|
| Values matching Gen1 (verify) | 100% | **yes** | verify compares every value in Gen2 with what it should be from Gen1. This is how many match. | If not checked: run verify over everything, then health. If red: open verify-report.xlsx, sheet Differences. |
| Loaded codes and locations still in Master Data (verify) | 100% |  | Master Data is Gen2's list of allowed values, such as crops and kebeles. This is how many of the values in Gen2 are on it. | If not checked: run verify, then health. If amber: open verify-report.xlsx, sheet Checks. |
| Values that arrived | none |  | For each field: of the records that have a value in Gen1, how many have one in Gen2. For example, 44 of 47 for marital status means 3 are empty in Gen2. A yes/no counts when it is answered (a no is an answer). A field with many values, such as water sources, counts a record once when it has at least one. The check cannot see a value that changed, or one value missing from a list: verify.py compares those. Fields the migration works out itself when Gen1 is empty (is a farmer, has a national ID, is the household head) are not counted. | If amber, some are empty without a recorded reason: ask the migration team. If below 100% and not amber, each has a reason. |
| Values lost without a reason | 0 |  | These values are in Gen1, are empty in Gen2, and no reason was recorded. | Ask the migration team to find out why. |
| Typed answers left out: Gen2 has no place for them | 0 |  | When an enumerator picks Other in Gen1 and types an answer, Gen1 keeps the text by question. These typed answers are not in Gen2 because Gen2 has no field for the question (for example the typed land kebele), or because the whole answer could not be read. The split names the question. | Ask the registry team whether Gen2 should get a field for the question, or accept that it stays in Gen1. migration-report.xlsx, sheet Issues, names the farmers, never the typed text. |
| Typed cooperative or union names left out on purpose | none |  | A name was typed beside a list answer that is not Other. The list answer is the name in Gen2, as in Gen2's own form, so the typed text is left out. |  |
| Gen1 photos that are in Gen2 | 100% | **yes** | Of the farmers the migration has who have a photo in Gen1, how many have a photo in Gen2. A farmer whose photo cannot be shrunk to Gen2's size has only the original archived, and is not counted. Counted in the databases: Gen1's photo attachments, and the farmer's photo link in Gen2 to a document that is there. It does not look in Garage: the photo tool's check and verify do. | If not checked: run gen1-photos-to-garage (run, check, link), then health again. If red: the tool's link report says why for each photo. Not exported usually means the export could not read the file: Gen1 keeps photos in Odoo's filestore, which the export needs (--filestore). |
| Gen1 photos not carried: only the original is archived | none |  | Photos Gen2 cannot show, because the image cannot be shrunk to its size (for example HEIC or a damaged file). The original is in the archive, and the farmer has no photo in Gen2. |  |
| Gen1 documents that are in Gen2 | 100% | **yes** | Of the images Gen1 holds for the farmers and lands the migration has, how many are in Gen2: a land's certificate, and a farmer's documents. Files that are archived, to be deleted or not an image are not counted. Counted in the databases; it does not look in Garage: the document tool's validate does. | If not checked: run minio-to-garage (copy, then map_documents.py apply), then health again. If red: the document map says why for each file (status column): not copied yet, a size that differs, no free slot in Gen2's form. |
| Gen1 documents left in Gen1: not an image | none |  | Files of the farmers and lands the migration has that are not images, such as PDFs, or have no type. Gen2 only takes images from this migration, so they stay in Gen1. | Decide with the team how these are kept. |
| Left empty: not in Master Data | none |  | The value in Gen1 is not on Gen2's list of allowed values, so the field is empty in Gen2. | Before the production load: add the value to Master Data, or accept that it is left empty. |
| Left empty: no Gen2 code for the value | none |  | The migration does not know which Gen2 value this Gen1 value corresponds to, so the field is empty in Gen2. | Before the production load: add the value to the migration's mapping, or accept that it is left empty. |
| Added as Other: Gen2 has no code for the value | none |  | Gen2 has no code for the value in Gen1, so the migration adds it as Gen2's catch-all Other code on purpose: AGENT_OTHER for a crop disease, other for an income, whose name is then in the Other source of income box. Not a problem to fix: it is a list of Gen1 values that Master Data could have a code for. |  |
| Gen1 changes archived | 100% | **yes** | Gen1 keeps a log of every change made to a record (its audit database). This is how many of those changes are kept in Gen2, in the migration's archive. | If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate and read what it lists. |
| Gen1 change lines archived | 100% | **yes** | Each Gen1 change has one line for each field it changed. This is how many of those lines are in the archive. | If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate and read what it lists. |
| Gen1 update requests archived | 100% | **yes** | Gen1's requests to update a farmer's record, against the ones in the archive. | If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate and read what it lists. |
| Archived change lines nobody used | 0 | **yes** | Lines of Gen1's changes, for farmers that are in Gen2, that the history did not turn into a version or keep as a note. They may have been missed. | If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate and read what it lists. |
| Archived changes linked to a record that is not migrated | 0 | **yes** | Gen1 changes whose record the archive says is in Gen2, but is not in the migration's list of loaded records. | Ask the migration team to find out why. |
| Records with no history | 0 | **yes** | Records of loaded households with no history at all in Gen2: not even the one version Gen2 keeps for a record as migrated. Shown below by kind of record. | If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate and read what it lists. |
| History versions missing in Gen2 | 0 | **yes** | The migration says it wrote these versions, and Gen2's history table does not have them. | If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate and read what it lists. |
| Newest history version is not the record | 0 | **yes** | The newest version should show the record as it is in Gen2. For these it does not, and nobody has edited the record in Gen2 since. | If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate and read what it lists. |
| History versions written | none |  | How many versions the migration wrote, for each kind of record. A number to know. |  |
| Locations placed at a higher level | none |  | The kebele is not in Master Data, so the record is placed at its woreda, zone or region. | Before the production load: add the kebele to Master Data, or accept it. |
| Locations left empty | none |  | No part of the location is in Master Data, so the record has no location in Gen2. | Before the production load: add the location to Master Data, or accept it. |
| Phone numbers left out: not readable | none |  | These are not valid Ethiopian phone numbers, so they are not in Gen2. | Correct them in Gen1 before the production load, or accept it. |
| Phone numbers merged: the farmer has it already | none |  | A farmer had the same number twice in Gen1. It is in Gen2 once, so nothing is lost. |  |
| Map shapes left out | none |  | The map shape of these lands could not be used, so the land is in Gen2 without it. | Correct it in Gen1 before the production load, or accept it. |
| Lands and crops left out: not a farmer | none |  | These lands and crops belong to someone who answered no to 'Are you a farmer?' in Gen1. They are in Gen2 as a household member only, and Gen2 keeps lands on a Farmer record. | Before the production load: correct the answer in Gen1 if the person is a farmer, or accept it. |
| Lands over 100 ha, kept as they are | none |  | These lands are very large, perhaps because of a wrong unit in Gen1. They are in Gen2 as Gen1 has them. |  |
| Farmers without their household | 0 | **yes** | These farmers are linked to a household that is not in Gen2. | Ask the migration team to find out why. |
| Members without their household | 0 | **yes** | These household members are linked to a household that is not in Gen2. | Ask the migration team to find out why. |
| Phones without their farmer | 0 | **yes** | These phone numbers are linked to a farmer who is not in Gen2. | Ask the migration team to find out why. |
| Lands without their farmer | 0 | **yes** | These lands are linked to a farmer who is not in Gen2. | Ask the migration team to find out why. |
| Crops without their farmer | 0 | **yes** | These crops are linked to a farmer who is not in Gen2. | Ask the migration team to find out why. |
| Livestock without their farmer | 0 | **yes** | These livestock records are linked to a farmer who is not in Gen2. | Ask the migration team to find out why. |
| Farm inputs without their farmer | 0 | **yes** | These farm input records are linked to a farmer who is not in Gen2. | Ask the migration team to find out why. |
| Membership details without their farmer | 0 | **yes** | These membership details records are linked to a farmer who is not in Gen2. | Ask the migration team to find out why. |
| Records without their Gen1 row id | 0 | **yes** | These farmers or households have no Gen1 row id (legacy_id) in Gen2, so they cannot be traced back to their Gen1 record. A household made for a farmer in no household has none, and is not counted. | Run the migration again: it writes it onto records that are in. |
| Households without exactly one head | 0 | **yes** | A household must have exactly one head. These have none, or more than one. | Ask the registry team to correct the head in Gen2. |
| Farmers with phones, and not exactly one primary | 0 | **yes** | One of a farmer's phone numbers must be marked as the primary one. These farmers have none marked, or more than one. | Ask the registry team to correct it in Gen2. |
| Required by Gen2's forms, and empty | none |  | Gen2's forms require this field, and it is empty. Staff will have to fill it in when they next edit the record. Often Gen1 never asked for it. |  |
| Farmers sharing a Fayda ID with another migrated farmer | 0 |  | Two or more migrated farmers have the same Fayda ID. They may be the same person. | Decide which farmer keeps the ID. |
| Farmers sharing a Fayda ID with a farmer already in Gen2 | 0 |  | A migrated farmer has the same Fayda ID as a farmer who was registered in Gen2 directly. They may be the same person. | Decide which farmer keeps the ID. |
| Farmers sharing an RID with another migrated farmer | none |  | Two or more migrated farmers have the same Fayda registration number (RID). They may be the same person. |  |
| Farmers sharing an ODK farmer ID with another migrated farmer | none |  | Two or more migrated farmers have the same ODK form number. The form may have been entered twice in Gen1. |  |
| Gen1 status to Gen2 status | none |  | What status farmers had in Gen1, and what status they have in Gen2: a register record's status, or for the farmer intake form its submission's (a draft PENDING, a rejected farmer REJECTED). |  |
| Edited in Gen2 since (not compared) | none |  | Staff changed these records in Gen2 after the load, so they are expected to differ from Gen1 and are not compared. |  |


### IDs

Can every record be traced back to Gen1, and did the IDs people use come across?

It has 25 checks: both IDs saved, for each of the nine kinds of record; six kinds of Gen1 ID that should
be in Gen2 (Farmer ID, RID, ODK farmer ID, Mavuno Farmer ID, PSUT, land ID); the Fayda ID (FAN) and the FIN, which should have
arrived and which Gen1 should not hold in a form Gen2 refuses (a FAN of 16 digits, a FIN of 12), each for farmers and for household members; and four about
farmer numbers in Gen2's ID generator: every Gen1 number reserved, no farmer waiting to have their number written over, no Gen1 number
on another farmer, and no farmer in Gen2 that the migration did not load.

| Metric | Target | Blocks sign-off | What it means | What to do when it is not green |
|---|---|---|---|---|
| Migrated records with both IDs saved | 100% | **yes** | The record's Gen1 ID and its Gen2 ID are saved side by side, so that one can be found from the other. | Ask the migration team: a record without them cannot be traced back to Gen1. |
| Gen1 Farmer IDs that arrived unchanged | 100% | **yes** | Of the farmers who had a number (FR-...) in Gen1, how many have the same number in Gen2. | Ask the migration team to find out why. |
| Fayda IDs (FAN) that arrived | 100% | **yes** | Of the farmers and the household members who had a valid FAN in Gen1 (16 digits; spaces do not matter), how many have it in Gen2, as their Fayda ID. | Ask the migration team to find out why. |
| FINs (UID) that arrived | 100% | **yes** | Of the farmers and the household members who had a valid FIN in Gen1 (its UID: 12 digits; spaces do not matter), how many have it in Gen2, in the FIN field. A FIN is never the Fayda ID (decided 11 Dec 2026). | Ask the migration team to find out why. |
| Gen1 Fayda IDs left out: not 16 digits (FAN) or 12 (FIN) | 0 | **yes** | FANs in Gen1 that are not 16 digits and FINs (UIDs) that are not 12, so Gen2 cannot take them. The person does not have that ID in Gen2. Counted in Gen1 itself, for farmers and for household members. A recorded reason does not clear it: it stays red until each ID is corrected in Gen1 or someone signs the person off. | migration-report.xlsx, sheet Issues, names the people and says how many digits (and other characters) the ID has, not the ID itself: look the ID up in Gen1. Have it corrected in Gen1 and load again, or get the person signed off. |
| RIDs that arrived | 100% |  | Of the farmers who had a Fayda registration number (RID) in Gen1, how many have it in Gen2. | Ask the migration team to find out why. |
| ODK farmer IDs that arrived | 100% |  | Of the farmers who had an ODK form number in Gen1, how many have it in Gen2. | Ask the migration team to find out why. |
| Mavuno Farmer IDs that arrived | 100% |  | Of the farmers who had a Mavuno Farmer ID in Gen1, how many have it in Gen2, as the Pula ID. | Ask the migration team to find out why. |
| FINs (UID) not carried: Gen2 has no field for them | none |  | This registry has no FIN field on the farmer, or on the household member: their FINs stay in Gen1 only. | Update the registry, then run the migration again. |
| PSUT IDs that arrived | 100% | **yes** | Of the farmers with a valid-length PSUT in Gen1, how many have the same ID in Gen2. | Ask the migration team to find out why. |
| Gen1 IDs not carried: their type has no Gen2 column | none |  | These ID types have no Gen2 column, so their values stay in Gen1. migration-report.xlsx, sheet Issues, names the farmers and the types, never the IDs. |  |
| Gen1 IDs not carried: the person is not a farmer, and their member record has no column for the type | none |  | A person who answered no to 'Are you a farmer?' is in Gen2 as a household member only, and that record has columns for the Fayda ID and the ODK member ID, not for the RID, the ODK farmer ID, Mavuno Farmer ID or PSUT. These IDs stay in Gen1 only. migration-report.xlsx, sheet Issues, names the people and the types, never the IDs. | Correct the answer in Gen1 if the person is a farmer, or accept it. |
| Gen1 Farmer IDs not FR- and 10 digits, carried over as they are | none |  | Of the farmers with a Farmer ID in Gen1, how many have one of another shape (fewer or more digits, fr-, no FR-). Gen2 keeps it as Gen1 has it, spaces around it left out, because it can be on cards and in other systems. Crop and Livestock, and other systems that check the shape, may not accept it. migrate.py --check-ids lists them in farmer-ids.csv. |  |
| Land IDs that arrived | 100% |  | Of the lands that had a land ID in Gen1, how many have it in Gen2. | Ask the migration team to find out why. |
| Gen1 numbers not reserved in Gen2's ID generator | 0 | **yes** | Every person in Gen1 has a number, farmers or not, archived or not; a farmer's Farmer ID is FR- and that number. Gen2 gives numbers from a pool of its ID generator, made at random, so every Gen1 number must be marked as taken there. This is how many are not. Not checked when the migration is not given the ID generator's database (IDGEN_DSN). | Run migrate --reserve-ids before Gen2 gives out more numbers. |
| Farmers with a number, waiting in Gen2's queue for another | 0 | **yes** | These farmers have their number, and Gen2 has also been asked to give them one. Gen2 would write the new number over the one they have. | Ask the registry team to remove these requests from Gen2's queue before its worker runs. |
| Gen1 numbers that another farmer has in Gen2 | 0 | **yes** | A Gen2 farmer has a number (FR-...) that belongs to another person in Gen1. Two people have one number. | Ask the migration team: decide whose number it is. |
| Farmers in Gen2 the migration did not load | 0 |  | Farmers in Gen2 that are not from Gen1. The migration assumes Gen2 had no farmers of its own when it started, so these are flagged: their numbers and data were not checked against Gen1. | Find out where they come from: registered in Gen2 directly, or loaded in another way. |



### By region, source and status

Is one group of farmers worse off than the others? An overall figure can hide a group with a problem of its own.

| Metric | Target | Blocks sign-off | What it means | What to do when it is not green |
|---|---|---|---|---|
| Farmers loaded | none |  | Of the farmers who should be in Gen2, how many are, for each region, import source and Gen1 status. | If one group is far below the others, look for a cause they share, such as a region missing from Master Data. |

### The numbers behind the Summary sheet

The Summary sheet shows these. They are numbers to know, not checks: none has a target. They are on the sheet **Summary**
only, and in the database under the area Summary.

| Metric | Target | Blocks sign-off | What it means | What to do when it is not green |
|---|---|---|---|---|
| Farmers in Gen1 | none |  | How many farmers Gen1 has now: registrants who answered yes to 'Are you a farmer?', with drafts, rejected, disabled and archived ones. Left out: people who are not farmers, and farmers the migration has since set inactive. This is the number the next three add up to. |  |
| Farmers migrated fully | none |  | Farmers in Gen2 with nothing left out: no value of the farmer, or of their phones, lands, crops, livestock, farm inputs or membership, was left out. |  |
| Farmers migrated partially | none |  | Farmers in Gen2 with at least one value left out for a recorded reason, for example a phone number that cannot be read, or a value Master Data does not have. 'Why farmers are migrated partially' names the reasons. | Open migration-report.xlsx, sheet Issues, filter the severity dropped. A value lost with no reason is not counted here: see 'Values lost without a reason' on the sheet Quality. |
| Farmers not migrated | none |  | Farmers who are not in Gen2: their household failed to load, is a conflict, changed in Gen1 since, was not reached yet, or is not explained. The split says which. | See the sheet Reconciliation and 'Households that failed to load'. |
| Households in Gen1 | none |  | How many households Gen1 has now with a registrant in them, without those the migration has since set inactive. Farmers on their own are not households in Gen1: Gen2 makes one for each. |  |
| Households migrated fully | none |  | Households in Gen2 with nothing left out, for the household or for any of its farmers. |  |
| Households migrated partially | none |  | Households in Gen2 where a value was left out for the household or for one of its farmers, for a recorded reason. |  |
| Households not migrated | none |  | Households that are not in Gen2: they failed to load, are a conflict, changed since, or were not reached yet. | See the sheet Reconciliation. |
| Why farmers are migrated partially | none |  | The most common reasons a value was left out, with how many farmers have it: the record, the field, and the reason. A farmer with two values left out for one reason counts once. |  |
| Farmers migrated into the register | none |  | Of the farmers in Gen2: the ones that are register records. Approved farmers are ACTIVE, disabled ones INACTIVE, archived ones ARCHIVED. Rejected farmers are in the farmer intake form, as rejected submissions. |  |
| Farmers migrated as drafts into the farmer intake form | none |  | Of the farmers in Gen2: Gen1 drafts. They are submissions of the farmer intake form, not register records: staff approve each one in Gen2, which issues its Farmer ID. Gen1's rejected farmers are counted here too: their submissions are rejected, as Gen2 rejects one. |  |
| Drafts that had a Gen1 Farmer ID, not carried over | none |  | Of those drafts, how many had a Farmer ID in Gen1. Gen2 issues a new one on approval; the Gen1 number stays reserved and is in the submission's remarks. |  |
| People who are not farmers: household members only | none |  | People Gen1 has as not a farmer (answered no). They are in Gen2 as household members, with no Farmer record, and are not among the farmers above. | They are checked on the sheet Reconciliation: 'Not farmers'. |
| Households with no one in them | none |  | Active households in Gen1 with no current member. The migration does not load them: there is nobody to carry. |  |
| Households with people in them, none a registrant | none |  | Active households whose people are none of them registrants. The migration starts from registrants, so it does not reach them. | Ask the Gen1 team whether these people should be in Gen2. |
| Households with no single head in Gen1 | none |  | Households with people in them that Gen1 does not have one head for. They are not migrated; a farmer in one is migrated without a household. | Set the head in Gen1: the next run migrates the household. |



### Trend

A column for each earlier measurement. Use it to compare a rehearsal with the next one, or the
figures right after the load with those when numbers and scores are done.

### Guide

The tables above, in the workbook.

## The migration report, sheet by sheet

| Sheet | Open it when | What is in it |
|---|---|---|
| **Health** | You want the result without another file | Every health metric at the end of a load over every farmer (`--all`). After a run over some farmers it says "Not measured": run `health` instead. What `verify` finds is "not checked" here |
| **Summary** | You want the figures of this run | Run details; households loaded, failed and left; records per register; issues by kind; fields with data that has nowhere to go in Gen2 |
| **Failed households** | The health report says households failed | One row per household: its farmers' Gen1 IDs, the kind of error, what it said, how often it was tried |
| **Conflicts** | The health report says conflicts are not settled | One row per household (or per record no longer in Gen1) that changed in Gen1 and was edited in Gen2 too. Gen2 was not touched |
| **Updated** | You want to know what a later run changed | One row per value written over (`UPDATED`), value written over an edit made in Gen2 because a person ran `--overwrite` (`OVERWRITTEN`: Before is what staff had entered), record added to a household that was in (`ADDED`) or record made active again (`ACTIVE_AGAIN`): the household, the record, the field, the value before and after. A person's ID (Fayda ID, RID, ODK ack ID, Mavuno Farmer ID, PSUT) shows `[redacted]` in place of each value: the row says the ID changed, not what it was or became |
| **Set inactive** | You want to know what is no longer in Gen1 | One row per record set inactive (`SET_INACTIVE`), or kept as it is by a person's decision (`KEPT`) |
| **Not compared** | The health report says households were not compared | Households in Gen2 that could not be compared with Gen1. They are not updated |
| **Issues summary** | You want to know what is most common | Issues grouped by reason, the most frequent first |
| **Issues** | You want to know what happened to one farmer | One row per issue: see below |
| **Runs** | You want to know what was run | Every load: when, how it ended, what it loaded, why it stopped |
| **Batches** | Somebody looks into speed or an error | Each batch of this run: its households, time and result |
| **Mapping - Gen1 fields** | You want to know where a Gen1 field goes | Each Gen1 field, its Gen2 column, and how many records hold it |
| **Mapping - Gen2 columns** | You want to know where a Gen2 value comes from | Each Gen2 column, its source, and how many records hold it |
| **Mapping - key** | A status in the two sheets above is unclear | What each status means |

The mapping sheets say what the migration covers. They are the same in every run, but for the counts.

### The Issues sheet

| Column | What it is |
|---|---|
| Status | `OPEN`: still so. `RESOLVED`: a later run found it gone |
| Severity | See below |
| Household | The household key: `household-7001`, or `solo-12` for farmer 12 in no household. **Filter by this to find everything about a farmer** |
| Record, Odoo id | Which kind of record, and its Gen1 ID. A phone's is the phone's, not the farmer's |
| Field, Value | Which field, and its value in Gen1 |
| Reason | Why |
| First run, Last run | When it was first and last seen |

| Severity | Meaning | In Gen2? |
|---|---|---|
| `failed` | The household could not be loaded | Nothing of it |
| `conflict` | It changed in Gen1, and was edited in Gen2 too | As it is in Gen2: not touched |
| `changed` | It could not be compared with Gen1 | As it was loaded |
| `skipped` | A record could not be loaded, e.g. a household member who is not an active farmer | All but that record |
| `dropped` | A value could not be carried over | All but that value |
| `check` | Loaded, with something worth a look | Everything |

## After a later run

If Gen1 is still used after the full load, the migration is run again with `--all`. It brings what changed:
values are written over, new records added, and records that are no longer in Gen1 set inactive. **Gen1's
change wins, unless staff have edited the household in Gen2 since:** then it is a conflict, and Gen2 is
not touched.

After such a run, read the reports as after the first load, and also:

| Where | What to look at |
|---|---|
| `health-report.xlsx`, sheet Run health | **Conflicts not settled** must be 0 to sign off. "Values updated from Gen1 since the first load" says how much changed |
| `health-report.xlsx`, sheet Reconciliation | "Out of scope since, still active" and "Deleted from Gen1 since, still active" must be 0 |
| `migration-report.xlsx`, sheets Updated, Set inactive, Conflicts | Which records, and which values |
| `verify-report.xlsx`, sheet Checks | "no conflict" and "no household edited in the registry" are warnings, not failures |

## The verify report, sheet by sheet

| Sheet | What is in it |
|---|---|
| **Summary** | Pass or fail, and how many checks and values |
| **Checks** | Each check, what was expected and found. Filter Result to `FAIL` |
| **Columns** | For each column: how many values were compared, and how many differ |
| **Differences** | Each value that differs: the record, its Gen1 ID, what was expected, what Gen2 has. A person's ID (Fayda ID, RID, ODK ack ID, Mavuno Farmer ID, PSUT) shows `[redacted]`: the row says it differs, not what it is |

## What do I do when...

| The health report says | Do this |
|---|---|
| **Households that failed to load** | `migration-report.xlsx`, sheet Failed households. Correct the record in Gen1. Run `migrate` again: only they are tried again. Then `verify` and `health` |
| **Unexplained** | Look for the record in Gen2. Deleted? Who, and why? Never there? Report it to the migration team |
| **Last run completed: no** | Run `migrate` again. It goes on where it stopped |
| **Values matching Gen1: not checked** | Run `verify`, then `health` |
| **Values matching Gen1: red** | `verify-report.xlsx`, sheet Differences |
| **Loaded, of what should be: amber** | Read the same row of Reconciliation: the other columns say where the rest is |
| **Values left empty** | Before the load: add the value to Master Data or the mapping. After it: correct it in Gen2 |
| **Numbers waiting** | Wait, then run `health` again |
| **Numbers failed** | The registry team |
| **Shared Fayda ID** | Decide which farmer keeps it |
| **Conflicts not settled** | `migration-report.xlsx`, sheet Conflicts. Look at the household in both systems and decide. To keep Gen2 as it is: `migrate --resolve <household> ...`. To write Gen1 over the edits made in Gen2: `migrate --overwrite <household> ...`. Both take several households at once |
| **Out of scope since, still active** or **Deleted from Gen1 since, still active** | Run `migrate --all`: at its end it sets them inactive |

## Looking up one farmer

You need the farmer's Gen1 ID, e.g. 12.

| Question | Where |
|---|---|
| Is the farmer in Gen2, and under which ID? | Database: `SELECT gen2_id, household_key FROM migration.migrated_record WHERE kind = 'farmer' AND odoo_id = 12` |
| Why not? | `migration-report.xlsx`, sheet Failed households: search for 12 in the farmers column |
| What happened to this farmer's data? | Sheet Issues: filter Household by the household key |
| Has a later run changed the farmer? | Sheets Updated and Set inactive: filter Household by the household key |
| Is the farmer a conflict? | Sheet Conflicts |

## Good to know

- **`health` changes nothing in the farmer data.** It can be run as often as you like.
- **`verify` and `health` compare Gen2 with Gen1.** A household staff have edited in Gen2 is not compared:
  `verify` warns about it, `health` counts it under "Edited in Gen2 since (not compared)".
- **A dry run measures no health:** nothing was loaded.
- **The report doesn't judge Gen1's data.** A wrong age that arrives unchanged is a correct migration.
- **The Issues sheet holds the first 100,000 issues,** open ones first. `issues.csv` holds them all.
