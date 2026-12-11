"""What every metric of the health report means, and what to do about it: the Guide sheet, and
the Overview's last columns. tests/db/test_health.py checks that no metric is missing.

Written for someone who did not build the migration: each text stands on its own."""

# The words the report uses
WORDS = [
    ("Gen1", "The old system, farmer profile (Odoo). The data comes from here."),
    ("Gen2", "The new system, the Farmer Registry. The data goes to here."),
    ("Load", "One run of the migration that writes data into Gen2."),
    ("Number", "The ID people use: FR-... for a farmer, HH-... for a household. A farmer who has one in Gen1 keeps it. "
               "The others, and all households, get one from Gen2 after the load. Until then Gen2 shows TEMP-..."),
    ("Score", "The completion score: how much of a farmer's form is filled in. It is not migrated: Gen2 calculates it after the "
              "load, because the migration asks it to."),
    ("Both IDs", "The ID a record has in Gen1 and the ID it has in Gen2. They are saved side by side, so that one can be found "
                 "from the other."),
    ("Recorded reason", "When the migration leaves something out it writes down why. The reasons are in migration-report.xlsx, "
                        "sheet Issues."),
    ("Update", "A later load writes Gen1's changes over the Gen2 records it loaded before, unless staff have edited the "
               "household in Gen2 since. Each value it changed is in migration-report.xlsx, sheet Updated."),
    ("Conflict", "A household that changed in Gen1 and was also edited by staff in Gen2. The migration does not touch it: a "
                 "person decides. They are in migration-report.xlsx, sheet Conflicts."),
    ("Set inactive", "A record that is no longer in Gen1 (deleted, or no longer part of its household) gets the status "
                     "INACTIVE in Gen2, one archived in Gen1 the status ARCHIVED. Nothing is deleted from Gen2."),
]

_WORKER = "Wait, and run health again. If it does not go down, ask the registry team whether the worker is running."
_REGISTRY = "Ask the registry team: the error is in Gen2's queue."
_BROKEN = "Ask the migration team to find out why."
_HISTORY = ("If not checked: run history.py apply (it needs AUDIT_DSN), then health again. If red: run history.py validate "
            "and read what it lists.")

# metric -> (what it means, what to do when it is not green)
GUIDE = {
    # -- Reconciliation
    "In Gen1": ("How many of this kind of record Gen1 has, including archived ones.", ""),
    "Loaded": ("These records are in Gen2.", ""),
    "Failed": (
        "These records are not in Gen2. Something in their household could not be loaded, so nothing of that household was.",
        "See 'Households that failed to load' on the sheet Run health."),
    "Not added": (
        "These records are not in Gen2. They were added to Gen1 after their household was loaded, and no load has updated the "
        "household since, or the household is a conflict.",
        "Run migrate with --all again: it adds them. For a conflict, see 'Conflicts not settled' on the sheet Run health."),
    "Left out": (
        "These records are not in Gen2, because of a rule or a problem the migration met, and it wrote down the reason itself. For "
        "example, a phone number that cannot be read.",
        "Open migration-report.xlsx, sheet Issues, to see the reason. Accept it, or correct the record in Gen1 before the "
        "production load."),
    "Out of scope": (
        "The migration is not meant to take these records. The rules: the phone number is disabled; the membership has "
        "ended; no active farmer is in the household. Draft, rejected, disabled and archived farmers are not out of scope: "
        "they are migrated (archived ones ARCHIVED).", ""),
    "Out of scope, by reason": ("How many of the out-of-scope records each rule applies to. Listed below the table.", ""),
    "Out of scope since, set inactive": (
        "These records were loaded, and are out of scope now: for example, the membership ended in Gen1 afterwards. A later "
        "load gave them the status INACTIVE in Gen2, or a person decided to keep them as they are.", ""),
    "Out of scope since, still active": (
        "These records were loaded, and are out of scope now, but are still active in Gen2.",
        "Run migrate with --all: at its end it sets them inactive. If they stay, see 'Conflicts not settled' on the sheet Run "
        "health."),
    "Not reached yet": (
        "No load has come to these records yet, because the last one stopped early or because they are new in Gen1.",
        "Run migrate again."),
    "Unexplained": (
        "These records should be in Gen2 and are not, and nothing says why. They may have been deleted in Gen2, or never loaded.",
        "Find out why before signing off. Start by asking whether anyone deleted records in Gen2."),
    "Loaded, of what should be": (
        "How many of the records that should be in Gen2 are there.",
        "Look at the other columns of the same row on the sheet Reconciliation. They show where the rest are."),
    "Deleted from Gen1 since, set inactive": (
        "These records were loaded, and deleted from Gen1 afterwards. A later load gave them the status INACTIVE in Gen2, or a "
        "person decided to keep them as they are.", ""),
    "Deleted from Gen1 since, still active": (
        "These records were loaded, and deleted from Gen1 afterwards, but are still active in Gen2.",
        "Run migrate with --all: at its end it sets them inactive. If they stay, see 'Conflicts not settled' on the sheet Run "
        "health."),
    "Made for lone farmers": (
        "The households the migration makes: one for a farmer who has none in Gen1 and is marked household head. A farmer "
        "in none who is not marked head gets no household (decided 9 Dec 2026).", ""),
    "People: in Gen2 once, as a Farmer or a household member": (
        "Every active person in Gen1, against Gen2's Farmer records and the household member records of the people who "
        "are not farmers. It is not Farmers plus Members: most farmers have both records. It shows that every person "
        "arrived, whichever record they became. Someone who is not a farmer and in no household is not counted: they "
        "are not migrated.",
        "Look at the two lines below it, and at the sheet Reconciliation for farmers and members."),
    "Farmers (a farmer: yes): Farmer records": (
        "The people whose answer to 'Are you a farmer?' is yes in Gen1 (an empty answer is not a yes), against the Farmer records in Gen2.",
        "Look at the farmer rows of the sheet Reconciliation: they show where the rest are."),
    "Not farmers (a farmer: no or not answered): household members only": (
        "The people who answered no to 'Are you a farmer?' in Gen1, or did not answer. They have a household member record in Gen2 and no "
        "Farmer record. Those in no household are not counted: they have nothing to be a member of, and are not migrated.", "Look at the member rows of the sheet Reconciliation: they show where the rest are."),
    "Farmer records of people who are not farmers": (
        "Farmer records in Gen2 whose 'Is a farmer' is no. The migration makes none: someone who is not a farmer is a "
        "household member only.", "Find out how they got there before signing off."),
    # -- Run health
    "Last run completed": ("Whether the last load ran to its end.", "Run migrate again. It goes on where it stopped."),
    "Last run: seconds": ("How many seconds the last load took.", ""),
    "Last run: farmers loaded": ("How many farmers the last load put into Gen2. Farmers already there are not counted.", ""),
    "Last run: farmers per minute": ("How fast the last load was.", ""),
    "Runs by how they ended": (
        "How many loads there have been, and how each ended. COMPLETED: ran to the end. COMPLETED_WITH_FAILURES: ran to the end, "
        "with some households left out. COMPLETED_WITH_CONFLICTS: ran to the end, and left conflicts for a person to decide. "
        "STOPPED: someone stopped it. FAILED: it could not go on. INTERRUPTED: it was killed.", ""),
    "Households that failed to load": (
        "Something in these households could not be loaded, so nothing of them is in Gen2.",
        "Open migration-report.xlsx, sheet Failed households. Correct the record in Gen1, then run migrate again."),
    "Failed households by kind of error": ("How many of the failed households had each kind of error.", ""),
    "Failed households by age": ("How long ago the failed households first failed.", ""),
    "Households left out because a farmer's number is taken": (
        "A farmer in this household has a number (FR-...) that another farmer already has in Gen2.",
        "Decide whose number it is, correct the other one, and run migrate again."),
    "Households not compared with Gen1": (
        "These households are in Gen2, but could not be compared with Gen1: Gen1 could not be read for them, or part of them was "
        "in Gen2 from before the migration kept its records. They are not updated.",
        "Open migration-report.xlsx, sheet Not compared. Ask the migration team."),
    "Conflicts not settled": (
        "These households changed in Gen1, and staff have also edited them in Gen2 since they were loaded. The migration has not "
        "touched them: Gen2 does not show Gen1's change.",
        "Open migration-report.xlsx, sheet Conflicts, and decide for each household. To keep Gen2 as it is, run migrate with "
        "--resolve and the household. To write Gen1 over the edits made in Gen2, run migrate with --overwrite and the "
        "household."),
    "Values updated from Gen1 since the first load": (
        "How many values later loads wrote over in Gen2, because they changed in Gen1.", ""),
    "Values written over edits in Gen2 by a person's decision": (
        "How many values were written over with Gen1's in households staff had edited in Gen2, because a person decided so "
        "(migrate --overwrite). The value staff had entered is in migration-report.xlsx, sheet Updated, column Before.", ""),
    "Records added to households that were in": (
        "How many records later loads added to households already in Gen2, such as a new phone or land.", ""),
    "Records kept in Gen2 by a person's decision": (
        "Records that are no longer in Gen1, which a person decided to keep as they are in Gen2 (migrate --resolve).", ""),
    "Farmer drafts in the farmer intake form (no number until approved)": (
        "Farmers who were drafts in Gen1. They are submissions in Gen2's farmer intake form, not register records, and "
        "have no Farmer ID: Gen2 gives one when the submission is approved.", ""),
    "Farmer numbers copied from Gen1": ("These farmers had a number (FR-...) in Gen1 and have the same one in Gen2.", ""),
    "Farmer numbers: none in Gen1, none given": (
        "These farmers had no number in Gen1. The migration does not ask Gen2 for one, so they have none in Gen2 either.",
        ""),
    "Farmer numbers generated by Gen2": ("These farmers had no number in Gen1. Gen2 has given them one.", ""),
    "Farmer numbers waiting": ("These farmers are waiting for Gen2 to give them a number. Gen2 shows TEMP-... until then.", _WORKER),
    "Farmer numbers not queued": ("These farmers have no number, and Gen2 has not been asked for one.", "Run migrate --finalize-only."),
    "Farmer numbers failed": ("Gen2 tried to give these farmers a number and gave up. Gen2 shows TEMP-...", _REGISTRY),
    "Household numbers generated by Gen2": ("Gen2 has given these households a number (HH-...).", ""),
    "Household numbers waiting": ("These households are waiting for Gen2 to give them a number. Gen2 shows TEMP-... until then.", _WORKER),
    "Household numbers not queued": ("These households have no number, and Gen2 has not been asked for one.", "Run migrate --finalize-only."),
    "Household numbers failed": ("Gen2 tried to give these households a number and gave up. Gen2 shows TEMP-...", _REGISTRY),
    "Completion scores done": (
        "Gen2 calculates how much of each farmer's form is filled in, section by section. This is how many sections are done.", ""),
    "Completion scores waiting": ("These sections are waiting for Gen2 to calculate their score.", _WORKER),
    "Completion scores failed": ("Gen2 tried to calculate these scores and gave up.", _REGISTRY),
    # -- Quality
    "Values matching Gen1 (verify)": (
        "verify compares every value in Gen2 with what it should be from Gen1. This is how many match.",
        "If not checked: run verify over everything, then health. If red: open verify-report.xlsx, sheet Differences."),
    "Loaded codes and locations still in Master Data (verify)": (
        "Master Data is Gen2's list of allowed values, such as crops and kebeles. This is how many of the values in Gen2 are on it.",
        "If not checked: run verify, then health. If amber: open verify-report.xlsx, sheet Checks."),
    "Values that arrived": (
        "For each field: of the records that have a value in Gen1, how many have one in Gen2. For example, 44 of 47 for marital "
        "status means 3 are empty in Gen2. A yes/no counts when it is answered (a no is an answer). A field with many values, "
        "such as water sources, counts a record once when it has at least one. The check cannot see a value that changed, or "
        "one value missing from a list: verify.py compares those. Fields the migration works out itself when Gen1 is empty "
        "(is a farmer, has a national ID, is the household head) are not counted.",
        "If amber, some are empty without a recorded reason: ask the migration team. If below 100% and not amber, each has a reason."),
    "Values lost without a reason": ("These values are in Gen1, are empty in Gen2, and no reason was recorded.", _BROKEN),
    "Typed answers left out: Gen2 has no place for them": (
        "When an enumerator picks Other in Gen1 and types an answer, Gen1 keeps the text by question. These typed answers are "
        "not in Gen2 because Gen2 has no field for the question (for example the typed land kebele), or because the whole "
        "answer could not be read. The split names the question.",
        "Ask the registry team whether Gen2 should get a field for the question, or accept that it stays in Gen1. "
        "migration-report.xlsx, sheet Issues, names the farmers, never the typed text."),
    "Typed cooperative or union names left out on purpose": (
        "A name was typed beside a list answer that is not Other. The list answer is the name in Gen2, as in Gen2's own form, "
        "so the typed text is left out.", ""),
    "Gen1 photos that are in Gen2": (
        "Of the farmers the migration has who have a photo in Gen1, how many have a photo in Gen2. A farmer whose photo "
        "cannot be shrunk to Gen2's size has only the original archived, and is not counted. Counted in the databases: "
        "Gen1's photo attachments, and the farmer's photo link in Gen2 to a document that is there. It does not look in "
        "Garage: the photo tool's check and verify do.",
        "If not checked: run gen1-photos-to-garage (run, check, link), then health again. If red: the tool's link report "
        "says why for each photo. Not exported usually means the export could not read the file: Gen1 keeps photos in "
        "Odoo's filestore, which the export needs (--filestore)."),
    "Gen1 photos not carried: only the original is archived": (
        "Photos Gen2 cannot show, because the image cannot be shrunk to its size (for example HEIC or a damaged file). "
        "The original is in the archive, and the farmer has no photo in Gen2.", ""),
    "Gen1 documents that are in Gen2": (
        "Of the images Gen1 holds for the farmers and lands the migration has, how many are in Gen2: a land's certificate, "
        "and a farmer's documents. Files that are archived, to be deleted or not an image are not counted. Counted in the "
        "databases; it does not look in Garage: the document tool's validate does.",
        "If not checked: run minio-to-garage (copy, then map_documents.py apply), then health again. If red: the document "
        "map says why for each file (status column): not copied yet, a size that differs, no free slot in Gen2's form."),
    "Gen1 documents left in Gen1: not an image": (
        "Files of the farmers and lands the migration has that are not images, such as PDFs, or have no type. Gen2 only takes "
        "images from this migration, so they stay in Gen1.", "Decide with the team how these are kept."),
    "Left empty: not in Master Data": (
        "The value in Gen1 is not on Gen2's list of allowed values, so the field is empty in Gen2.",
        "Before the production load: add the value to Master Data, or accept that it is left empty."),
    "Left empty: no Gen2 code for the value": (
        "The migration does not know which Gen2 value this Gen1 value corresponds to, so the field is empty in Gen2.",
        "Before the production load: add the value to the migration's mapping, or accept that it is left empty."),
    "Added as Other: Gen2 has no code for the value": (
        "Gen2 has no code for the value in Gen1, so the migration adds it as Gen2's catch-all Other code on purpose: "
        "AGENT_OTHER for a crop disease, other for an income, whose name is then in the Other source of income box. "
        "Not a problem to fix: it is a list of Gen1 values that Master Data could have a code for.",
        ""),
    "Gen1 changes archived": (
        "Gen1 keeps a log of every change made to a record (its audit database). This is how many of those changes are kept "
        "in Gen2, in the migration's archive.",
        _HISTORY),
    "Gen1 change lines archived": (
        "Each Gen1 change has one line for each field it changed. This is how many of those lines are in the archive.",
        _HISTORY),
    "Gen1 update requests archived": (
        "Gen1's requests to update a farmer's record, against the ones in the archive.", _HISTORY),
    "Archived change lines nobody used": (
        "Lines of Gen1's changes, for farmers that are in Gen2, that the history did not turn into a version or keep as a "
        "note. They may have been missed.", _HISTORY),
    "Archived changes linked to a record that is not migrated": (
        "Gen1 changes whose record the archive says is in Gen2, but is not in the migration's list of loaded records.",
        _BROKEN),
    "Records with no history": (
        "Records of loaded households with no history at all in Gen2: not even the one version Gen2 keeps for a record as "
        "migrated. Shown below by kind of record.", _HISTORY),
    "History versions missing in Gen2": (
        "The migration says it wrote these versions, and Gen2's history table does not have them.", _HISTORY),
    "Newest history version is not the record": (
        "The newest version should show the record as it is in Gen2. For these it does not, and nobody has edited the record "
        "in Gen2 since.", _HISTORY),
    "History versions written": ("How many versions the migration wrote, for each kind of record. A number to know.", ""),
    "Locations placed at a higher level": (
        "The kebele is not in Master Data, so the record is placed at its woreda, zone or region.",
        "Before the production load: add the kebele to Master Data, or accept it."),
    "Locations left empty": (
        "No part of the location is in Master Data, so the record has no location in Gen2.",
        "Before the production load: add the location to Master Data, or accept it."),
    "Phone numbers left out: not readable": (
        "These are not valid Ethiopian phone numbers, so they are not in Gen2.",
        "Correct them in Gen1 before the production load, or accept it."),
    "Phone numbers merged: the farmer has it already": (
        "A farmer had the same number twice in Gen1. It is in Gen2 once, so nothing is lost.", ""),
    "Map shapes left out": (
        "The map shape of these lands could not be used, so the land is in Gen2 without it.",
        "Correct it in Gen1 before the production load, or accept it."),
    "Lands and crops left out: not a farmer": (
        "These lands and crops belong to someone who answered no to 'Are you a farmer?' in Gen1. They are in Gen2 as a "
        "household member only, and Gen2 keeps lands on a Farmer record.",
        "Before the production load: correct the answer in Gen1 if the person is a farmer, or accept it."),
    "Lands over 100 ha, kept as they are": ("These lands are very large, perhaps because of a wrong unit in Gen1. They are in Gen2 as Gen1 "
                                            "has them.", ""),
    "Farmers without their household": ("These farmers are linked to a household that is not in Gen2.", _BROKEN),
    "Members without their household": ("These household members are linked to a household that is not in Gen2.", _BROKEN),
    "Phones without their farmer": ("These phone numbers are linked to a farmer who is not in Gen2.", _BROKEN),
    "Lands without their farmer": ("These lands are linked to a farmer who is not in Gen2.", _BROKEN),
    "Crops without their farmer": ("These crops are linked to a farmer who is not in Gen2.", _BROKEN),
    "Livestock without their farmer": ("These livestock records are linked to a farmer who is not in Gen2.", _BROKEN),
    "Farm inputs without their farmer": ("These farm input records are linked to a farmer who is not in Gen2.", _BROKEN),
    "Membership details without their farmer": (
        "These membership details records are linked to a farmer who is not in Gen2.", _BROKEN),
    "Records without their Gen1 row id": ("These farmers or households have no Gen1 row id (legacy_id) in Gen2, so they cannot be traced back to "
                   "their Gen1 record. A household made for a farmer in no household has none, and is not counted.",
                   "Run the migration again: it writes it onto records that are in."),
    "Households without exactly one head": ("A household must have exactly one head. These have none, or more than one.",
                                            "Ask the registry team to correct the head in Gen2."),
    "Farmers with phones, and not exactly one primary": (
        "One of a farmer's phone numbers must be marked as the primary one. These farmers have none marked, or more than one.",
        "Ask the registry team to correct it in Gen2."),
    "Required by Gen2's forms, and empty": (
        "Gen2's forms require this field, and it is empty. Staff will have to fill it in when they next edit the record. Often Gen1 "
        "never asked for it.", ""),
    "Farmers sharing a Fayda ID with another migrated farmer": (
        "Two or more migrated farmers have the same Fayda ID. They may be the same person.",
        "Decide which farmer keeps the ID."),
    "Farmers sharing a Fayda ID with a farmer already in Gen2": (
        "A migrated farmer has the same Fayda ID as a farmer who was registered in Gen2 directly. They may be the same person.",
        "Decide which farmer keeps the ID."),
    "Farmers sharing an RID with another migrated farmer": (
        "Two or more migrated farmers have the same Fayda registration number (RID). They may be the same person.", ""),
    "Farmers sharing an ODK farmer ID with another migrated farmer": (
        "Two or more migrated farmers have the same ODK form number. The form may have been entered twice in Gen1.", ""),
    "Gen1 status to Gen2 status": ("What status farmers had in Gen1, and what status they have in Gen2: a register "
                                   "record's status, or for the farmer intake form its submission's (a draft PENDING, a "
                                   "rejected farmer REJECTED).", ""),
    "Edited in Gen2 since (not compared)": (
        "Staff changed these records in Gen2 after the load, so they are expected to differ from Gen1 and are not compared.", ""),
    # -- IDs
    "Migrated records with both IDs saved": (
        "The record's Gen1 ID and its Gen2 ID are saved side by side, so that one can be found from the other.",
        "Ask the migration team: a record without them cannot be traced back to Gen1."),
    "Gen1 Farmer IDs that arrived unchanged": (
        "Of the farmers who had a number (FR-...) in Gen1, how many have the same number in Gen2.", _BROKEN),
    "Fayda IDs (FAN) that arrived": (
        "Of the farmers and the household members who had a valid FAN in Gen1 (16 digits; spaces do not matter), how many have "
        "it in Gen2, as their Fayda ID.", _BROKEN),
    "FINs (UID) that arrived": (
        "Of the farmers and the household members who had a valid FIN in Gen1 (its UID: 12 digits; spaces do not matter), how "
        "many have it in Gen2, in the FIN field. A FIN is never the Fayda ID (decided 11 Dec 2026).", _BROKEN),
    "Gen1 Fayda IDs left out: not 16 digits (FAN) or 12 (FIN)": (
        "FANs in Gen1 that are not 16 digits and FINs (UIDs) that are not 12, so Gen2 cannot take them. The person does not have "
        "that ID in Gen2. Counted in Gen1 itself, for farmers and for household members. A recorded reason does not clear it: it stays red "
        "until each ID is corrected in Gen1 or someone signs the person off.",
        "migration-report.xlsx, sheet Issues, names the people and says how many digits (and other characters) the ID has, not the ID itself: look the ID up in Gen1. Have it corrected in Gen1 and load again, "
        "or get the person signed off."),
    "RIDs that arrived": ("Of the farmers who had a Fayda registration number (RID) in Gen1, how many have it in Gen2.", _BROKEN),
    "ODK farmer IDs that arrived": ("Of the farmers who had an ODK form number in Gen1, how many have it in Gen2.", _BROKEN),
    "Mavuno Farmer IDs that arrived": (
        "Of the farmers who had a Mavuno Farmer ID in Gen1, how many have it in Gen2, as the Pula ID.", _BROKEN),
    "FINs (UID) not carried: Gen2 has no field for them": (
        "This registry has no FIN field on the farmer, or on the household member: their FINs stay in Gen1 only.",
        "Update the registry, then run the migration again."),
    "PSUT IDs that arrived": ("Of the farmers with a valid-length PSUT in Gen1, how many have the same ID in Gen2.", _BROKEN),
    "Gen1 IDs not carried: their type has no Gen2 column": (
        "These ID types have no Gen2 column, so their values stay in Gen1. migration-report.xlsx, sheet Issues, "
        "names the farmers and the types, never the IDs.", ""),
    "Gen1 IDs not carried: the person is not a farmer, and their member record has no column for the type": (
        "A person who answered no to 'Are you a farmer?' is in Gen2 as a household member only, and that record has "
        "columns for the Fayda ID and the ODK member ID, not for the RID, the ODK farmer ID, Mavuno Farmer ID or PSUT. "
        "These IDs stay in Gen1 only. migration-report.xlsx, sheet Issues, names the people and the types, never the IDs.",
        "Correct the answer in Gen1 if the person is a farmer, or accept it."),
    "Gen1 Farmer IDs not FR- and 10 digits, carried over as they are": (
        "Of the farmers with a Farmer ID in Gen1, how many have one of another shape (fewer or more digits, fr-, no FR-). "
        "Gen2 keeps it as Gen1 has it, spaces around it left out, because it can be on cards and in other systems. Crop "
        "and Livestock, and other systems that check the shape, may not accept it. migrate.py --check-ids lists them in "
        "farmer-ids.csv.", ""),
    "Land IDs that arrived": ("Of the lands that had a land ID in Gen1, how many have it in Gen2.", _BROKEN),
    "Gen1 numbers not reserved in Gen2's ID generator": (
        "Every person in Gen1 has a number, farmers or not, archived or not; a farmer's Farmer ID is FR- and that number. Gen2 "
        "gives numbers from a pool of its ID generator, made at random, so every Gen1 number must be marked as taken there. "
        "This is how many are not. Not checked when the migration is not given the ID generator's database (IDGEN_DSN).",
        "Run migrate --reserve-ids before Gen2 gives out more numbers."),
    "Farmers with a number, waiting in Gen2's queue for another": (
        "These farmers have their number, and Gen2 has also been asked to give them one. Gen2 would write the new number over "
        "the one they have.",
        "Ask the registry team to remove these requests from Gen2's queue before its worker runs."),
    "Gen1 numbers that another farmer has in Gen2": (
        "A Gen2 farmer has a number (FR-...) that belongs to another person in Gen1. Two people have one number.",
        "Ask the migration team: decide whose number it is."),
    "Farmers in Gen2 the migration did not load": (
        "Farmers in Gen2 that are not from Gen1. The migration assumes Gen2 had no farmers of its own when it started, so "
        "these are flagged: their numbers and data were not checked against Gen1.",
        "Find out where they come from: registered in Gen2 directly, or loaded in another way."),
    # -- By region, source and status
    "Farmers loaded": (
        "Of the farmers who should be in Gen2, how many are, for each region, import source and Gen1 status.",
        "If one group is far below the others, look for a cause they share, such as a region missing from Master Data."),
    # -- Summary
    "Farmers in Gen1": (
        "How many farmers Gen1 has now: registrants who answered yes to 'Are you a farmer?', with drafts, rejected, "
        "disabled and archived ones. Left out: people who are not farmers, and farmers the migration has since set "
        "inactive. This is the number the next three add up to.", ""),
    "Farmers migrated fully": (
        "Farmers in Gen2 with nothing left out: no value of the farmer, or of their phones, lands, crops, livestock, "
        "farm inputs or membership, was left out.", ""),
    "Farmers migrated partially": (
        "Farmers in Gen2 with at least one value left out for a recorded reason, for example a phone number that cannot be "
        "read, or a value Master Data does not have. 'Why farmers are migrated partially' names the reasons.",
        "Open migration-report.xlsx, sheet Issues, filter the severity dropped. A value lost with no reason is not counted "
        "here: see 'Values lost without a reason' on the sheet Quality."),
    "Farmers not migrated": (
        "Farmers who are not in Gen2: their household failed to load, is a conflict, changed in Gen1 since, was not reached "
        "yet, or is not explained. The split says which.", "See the sheet Reconciliation and 'Households that failed to load'."),
    "Households in Gen1": ("How many households Gen1 has now with a registrant in them, without those the migration has since "
                           "set inactive. Farmers on their own are not households in Gen1: Gen2 makes one for each.", ""),
    "Households migrated fully": ("Households in Gen2 with nothing left out, for the household or for any of its farmers.", ""),
    "Households migrated partially": (
        "Households in Gen2 where a value was left out for the household or for one of its farmers, for a recorded reason.", ""),
    "Households not migrated": (
        "Households that are not in Gen2: they failed to load, are a conflict, changed since, or were not reached yet.",
        "See the sheet Reconciliation."),
    "Why farmers are migrated partially": (
        "The most common reasons a value was left out, with how many farmers have it: the record, the field, and the reason. "
        "A farmer with two values left out for one reason counts once.", ""),
    "Farmers migrated into the register": (
        "Of the farmers in Gen2: the ones that are register records. Approved farmers are ACTIVE, disabled ones INACTIVE, "
        "archived ones ARCHIVED. Rejected farmers are in the farmer intake form, as rejected submissions.", ""),
    "Farmers migrated as drafts into the farmer intake form": (
        "Of the farmers in Gen2: Gen1 drafts. They are submissions of the farmer intake form, not register records: staff "
        "approve each one in Gen2, which issues its Farmer ID. Gen1's rejected farmers are counted here too: their "
        "submissions are rejected, as Gen2 rejects one.", ""),
    "Drafts that had a Gen1 Farmer ID, not carried over": (
        "Of those drafts, how many had a Farmer ID in Gen1. Gen2 issues a new one on approval; the Gen1 number stays "
        "reserved and is in the submission's remarks.", ""),
    "People who are not farmers: household members only": (
        "People Gen1 has as not a farmer (answered no). They are in Gen2 as household members, with no Farmer record, and "
        "are not among the farmers above.", "They are checked on the sheet Reconciliation: 'Not farmers'."),
    "Households with no one in them": (
        "Active households in Gen1 with no current member. The migration does not load them: there is nobody to carry.", ""),
    "Households with people in them, none a registrant": (
        "Active households whose people are none of them registrants. The migration starts from registrants, so it does "
        "not reach them.", "Ask the Gen1 team whether these people should be in Gen2."),
    "Households with no single head in Gen1": (
        "Households with people in them that Gen1 does not have one head for. They are not migrated; a farmer in one is "
        "migrated without a household.", "Set the head in Gen1: the next run migrates the household."),
}

# The first metric of each area, in the order above
_FIRST = {"In Gen1": "Reconciliation", "Last run completed": "Run health", "Values matching Gen1 (verify)": "Quality",
          "Migrated records with both IDs saved": "IDs", "Farmers loaded": "By region, source and status",
          "Farmers in Gen1": "Summary"}
AREA = {}
for _metric in GUIDE:
    _area = _FIRST.get(_metric) or _area
    AREA[_metric] = _area

# What each area is about
ABOUT = {
    "Reconciliation": "Is every Gen1 record accounted for? It counts where each one ended up.",
    "Run health": "Did the loads finish, what failed, and has Gen2 given out numbers and calculated scores?",
    "Quality": "Are the values in Gen2 right and complete, and are the records linked correctly?",
    "IDs": "Can every record be traced back to Gen1, and did the IDs people use come across?",
    "By region, source and status": "Is one group of farmers worse off than the others?",
    "Summary": "The migration in a few numbers: how many farmers and households arrived completely, partly, or not at all.",
}

# The metrics that have a target: (target, whether missing it blocks sign-off, how many checks it is: one for each kind of record it is
# measured for). The others are numbers to know (INFO).
_RULES = ("Farmers without their household", "Members without their household", "Phones without their farmer",
          "Lands without their farmer", "Crops without their farmer", "Livestock without their farmer",
          "Farm inputs without their farmer", "Membership details without their farmer",
          "Households without exactly one head",
          "Farmers with phones, and not exactly one primary")
CHECKS = {
    "Out of scope since, still active": ("0", True, 9), "Deleted from Gen1 since, still active": ("0", True, 9),
    "Not reached yet": ("0", False, 9), "Unexplained": ("0", True, 9), "Loaded, of what should be": ("100%", False, 9),
    "Last run completed": ("Yes", True, 1), "Households that failed to load": ("0", True, 1),
    "Households left out because a farmer's number is taken": ("0", False, 1),
    "Households not compared with Gen1": ("Reviewed", False, 1), "Conflicts not settled": ("0", True, 1),
    "Farmer numbers not queued": ("0", False, 1), "Farmer numbers failed": ("0", False, 1),
    "Household numbers not queued": ("0", False, 1), "Household numbers failed": ("0", False, 1),
    "Completion scores failed": ("0", False, 1),
    "Values matching Gen1 (verify)": ("100%", True, 1),
    "Loaded codes and locations still in Master Data (verify)": ("100%", False, 1),
    "Values lost without a reason": ("0", False, 8),
    "Typed answers left out: Gen2 has no place for them": ("0", False, 1),
    "Gen1 photos that are in Gen2": ("100%", True, 1), "Gen1 documents that are in Gen2": ("100%", True, 2),
    "People: in Gen2 once, as a Farmer or a household member": ("100%", False, 1),
    "Farmers (a farmer: yes): Farmer records": ("100%", False, 1),
    "Not farmers (a farmer: no or not answered): household members only": ("100%", False, 1),
    "Farmer records of people who are not farmers": ("0", True, 1), "Records without their Gen1 row id": ("0", True, 2), **{rule: ("0", True, 1) for rule in _RULES},
    "Farmers sharing a Fayda ID with another migrated farmer": ("0", False, 1),
    "Farmers sharing a Fayda ID with a farmer already in Gen2": ("0", False, 1),
    "Migrated records with both IDs saved": ("100%", True, 9), "Gen1 Farmer IDs that arrived unchanged": ("100%", True, 1),
    "Fayda IDs (FAN) that arrived": ("100%", True, 2), "FINs (UID) that arrived": ("100%", True, 2), "RIDs that arrived": ("100%", False, 1),
    "Gen1 Fayda IDs left out: not 16 digits (FAN) or 12 (FIN)": ("0", True, 2),
    "ODK farmer IDs that arrived": ("100%", False, 1), "Mavuno Farmer IDs that arrived": ("100%", False, 1), "PSUT IDs that arrived": ("100%", True, 1),
    "Land IDs that arrived": ("100%", False, 1),
    "Gen1 numbers not reserved in Gen2's ID generator": ("0", True, 1),
    "Farmers with a number, waiting in Gen2's queue for another": ("0", True, 1),
    "Gen1 numbers that another farmer has in Gen2": ("0", True, 1),
    "Farmers in Gen2 the migration did not load": ("0", False, 1),
    "Gen1 changes archived": ("100%", True, 1), "Gen1 change lines archived": ("100%", True, 1),
    "Gen1 update requests archived": ("100%", True, 1), "Archived change lines nobody used": ("0", True, 1),
    "Archived changes linked to a record that is not migrated": ("0", True, 1),
    "Records with no history": ("0", True, 1), "History versions missing in Gen2": ("0", True, 1),
    "Newest history version is not the record": ("0", True, 1),
}


def markdown(area) -> str:
    """The area's metrics, as the document has them."""
    out = ["| Metric | Target | Blocks sign-off | What it means | What to do when it is not green |", "|---|---|---|---|---|"]
    for metric, (meaning, todo) in GUIDE.items():
        if AREA[metric] == area:
            target, blocks, _ = CHECKS.get(metric, ("none", False, 0))
            out.append(f"| {metric} | {target} | {'**yes**' if blocks else ''} | {meaning} | {todo} |")
    return "\n".join(out) + "\n"


def areas_markdown() -> str:
    out = ["| Area | What it is about | Metrics | Checks |", "|---|---|---|---|"]
    metrics = checks = 0
    for area, about in ABOUT.items():
        n = sum(1 for m in GUIDE if AREA[m] == area)
        c = sum(CHECKS[m][2] for m in GUIDE if AREA[m] == area and m in CHECKS)
        out.append(f"| {area} | {about} | {n} | {c or 'none'} |")
        metrics, checks = metrics + n, checks + c
    return "\n".join([*out, f"| **Total** | | **{metrics}** | **{checks}** |"]) + "\n"
