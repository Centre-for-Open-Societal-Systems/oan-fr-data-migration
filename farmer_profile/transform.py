"""Odoo records to registry rows. Pure: no database, no network.

The field map follows the Farmer extension's README, "Migration from the
previous registries" (farmer-registry repository). Every value that cannot be carried over is recorded as an Issue
and left empty; nothing is guessed.

Record ids are uuid5 of the Odoo record, so the same Odoo record always gets
the same registry id and a rerun finds what is already migrated.
"""
import collections
import re
import uuid
from dataclasses import dataclass, field
from datetime import date, datetime

from openg2p_registry_farmer_extension.register_domain.derived import (
    hectares,
    land_rollup,
    local_name_problems,
    normalize_phone,
)
from openg2p_registry_farmer_extension.register_domain.ethiopian_calendar import gregorian_to_ethiopic_string

from . import codes as C
from .farmer_ids import clean as clean_farmer_id

NAMESPACE = uuid.UUID("5b0c7f0e-6f43-4c2e-9a39-6d0f0a7c2f11")
# Who created or approved a record when farmer profile does not say
MIGRATED_BY = "farmer-profile-migration"
# A Fayda ID as Gen2 takes it: a FIN (12 digits) or a FAN (16 digits), no spaces
# The Fayda ID in Gen2 is the FAN; the FIN has a field of its own (decided 11 Dec 2026; farmer-registry PR 408)
FAN, FIN = re.compile(r"^[0-9]{16}$"), re.compile(r"^[0-9]{12}$")
# The masked Fayda ID: twelve * and the last four digits (the registry's own form)
MASK = "*" * 12
# Farmer profile's states whose farmer is ACTIVE in Gen2: approved, or approved with a change asked for since
ACTIVE_STATES = {"approved", "update_requested"}
# In no household in farmer profile (decided 9 Dec 2026): only a farmer marked household head gets one of their own
NO_HOUSEHOLD = ("in no household in farmer profile, and not marked household head: no household in Gen2 (a Farmer "
                "record without one; Gen2 asks for one when the farmer is next registered or approved)")
ALONE_NOT_A_FARMER = ("not a farmer, and in no household in farmer profile: not migrated (a household member needs a "
                      "household)")
# In a household farmer profile does not have one head for: it is not migrated (source.HEADED; decided 11 Dec 2026)
NO_HEAD = ("its household has no one head in farmer profile: the household is not migrated (a Farmer record without "
           "one; Gen2 asks for one when the farmer is next registered or approved)")
NO_HEAD_NOT_A_FARMER = ("not a farmer, and its household has no one head in farmer profile: the household is not "
                        "migrated")
# ... and its people are a copy of a household the migration places (source.copies: same names, gender, birth date
# and role, one for one; Gen1 production 24764 = 24757 imported twice, 17 Dec 2026): they are in Gen2 through that one
NO_HEAD_COPY = ("not a farmer, and its household has no one head in farmer profile; its people are the same as those of "
                "another household, which is migrated (the value: names, gender, birth date and role): a copy, not "
                "migrated again, they are in Gen2 through that household")
NO_HEAD_COPY_FARMER = ("in a household with no one head in farmer profile that is a copy of another, migrated household "
                       "(same names, gender, birth date and role): may be the same person as the farmer in the value, "
                       "who is migrated there")
# Archived in farmer profile: Gen2's own status for it (decided 8 Dec 2026)
ARCHIVED = ("ARCHIVED", "Archived in farmer profile")
# A farmer in this state (not disabled) is a draft: Gen2's register has no draft status, so a draft farmer is
# loaded as a submission of Gen2's farmer intake form, to be approved there
DRAFT_STATE = "draft"
# A farmer in this state (not disabled, not archived) was rejected: it goes to the intake form, REJECTED (is_rejected)
REJECTED_STATE = "rejected"
# What becomes of a farmer's Farmer ID, in the order the summary lists them
ID_KINDS = {
    "legacy": "farmers in the register whose Gen1 Farmer ID is kept in legacy_farmer_id (their Gen2 Farmer ID comes "
              "from Gen2's ID worker: queued at the end of the load)",
    "none": "farmers in the register with no Gen1 Farmer ID",
    "draft_legacy": "draft farmers whose Gen1 Farmer ID is kept in legacy_farmer_id of their submission",
    "draft_none": "draft farmers with no Gen1 Farmer ID",
    "rejected_legacy": "rejected farmers whose Gen1 Farmer ID is kept in legacy_farmer_id of their submission",
    "rejected_none": "rejected farmers with no Gen1 Farmer ID",
}
# Where the farmers and households go, in the order the summary lists them (the households held back are counted
# from the households that failed)
PLACEMENT = {
    "farmers_register": "farmers in the register (live; disabled ones INACTIVE, archived ones ARCHIVED)",
    "farmers_draft": "draft and rejected farmers: a submission each in the farmer intake form (a draft is approved there, "
                     "a rejected one is REJECTED)",
    "households_register": "households in the register",
    "households_single": "households inside the submission of the draft who is their only farmer",
    "households_head": "households of drafts only, inside the submission of their head",
    "drafts_linking": "drafts that are not their household's head: their submission links to the head's household",
    "households_kept": "households with a draft that stay in the register (a live, disabled or archived farmer is in "
                       "them): the drafts link to them",
    "solo": "farmers in no household in farmer profile, marked household head: given a household of their own",
    "no_household": "farmers in no household in farmer profile, not marked household head: no household",
    "alone_not_migrated": "people who are not farmers, in no household: not migrated",
    "no_head": "farmers whose household has no one head in farmer profile: the household is not migrated",
    "no_head_not_migrated": "people who are not farmers, in such a household: not migrated",
    "no_head_copy": "people who are not farmers, in such a household that is a copy of another (the same people): "
                    "not migrated again, they are in Gen2 through that household",
}
# Gen2's farmer intake forms and the Farmer register they feed (farmer-extension, register-metadata
# g2p_intake_form_definitions.sql): "Farmer registration (Data Migration)", the normal form with the data migration
# related fields (legacy Farmer ID, ID statuses, PSUT, source DBs...) at the end (farmer-registry 112a5ba, 12 Dec 2026),
# and the normal "Farmer registration", which does not show those fields: a registry from before has only that one.
# load.check_intake_form picks the migration form when the registry has it and sets INTAKE_FORM_ID.
MIGRATION_INTAKE_FORM_ID = "2435238a-43be-4547-87a1-711206444afd"
FARMER_INTAKE_FORM_ID = "a1a4d25a-1cd4-4356-abac-8782382649"
INTAKE_FORM_ID = MIGRATION_INTAKE_FORM_ID
INTAKE_REGISTER_ID = "a1a4d25a-1cd4-4356-abac-985a0b3c6bcd"
# Where the submission came from: another system's data, as Gen2 calls it
SUBMISSION_SOURCE = "PARTNER"
# A person's name in Amharic, and in their own language (farmer profile's *_amh and *_other)
AMHARIC_NAMES = ("first_name_amharic", "father_name_amharic", "grandfather_name_amharic")
LOCAL_NAMES = ("first_name_local", "middle_name_local", "last_name_local")
# Farmer profile's ID types that have a Gen2 column. An ID of any other type has none, and is reported
ID_TYPES = ("UID", "FAN", "RID", "Farmer ODK ACK ID", "Member ODK ACK ID", "Mavuno Farmer ID", "PSUT")
# The ones a person who is not a farmer has a column for: only their household member record carries IDs
MEMBER_ID_TYPES = ("UID", "FAN", "Member ODK ACK ID")
# A parcel above this many hectares is kept as is but reported
LARGE_PARCEL_HA = 100
# The reason a land or crop of someone who is not a farmer is not migrated
NOT_A_FARMER = ("the person is not a farmer in farmer profile: Gen2 keeps lands, crops, livestock and farm inputs "
                "on a Farmer record")
# The group kinds that are households (the mapping sheet's Household tab, row 4). A group without a kind
# is one too: Gen1's own households have none.
HOUSEHOLD_KINDS = {"household"}
# The reason a membership answer of someone who is not a farmer is not migrated
NOT_A_FARMER_MEMBERSHIP = ("the person is not a farmer in farmer profile: Gen2 keeps membership details on a Farmer "
                           "record")
# The reason of a value written as a catch-all "Other" code, because Gen2 has no code for it (the health
# report counts them by this beginning)
ADDED_AS_OTHER = "no Gen2 code for the value: added as Other"


def record_id(kind: str, odoo_id) -> str:
    return str(uuid.uuid5(NAMESPACE, f"farmer-profile/{kind}/{odoo_id}"))


def submission_id(farmer_odoo_id) -> str:
    """The id of a draft farmer's intake submission: from the farmer, so a rerun finds it."""
    return str(uuid.uuid5(NAMESPACE, f"farmer-profile/submission/{farmer_odoo_id}"))


def application_reference(farmer_odoo_id) -> str:
    """A draft's (or rejected farmer's) application reference: the Gen1 id, the same as its legacy_id. Gen2's own
    references carry a date and dashes (e.g. 20261216-12345-ABCDE), so a Gen1 id can't be one of them."""
    return str(farmer_odoo_id)


@dataclass
class Issue:
    severity: str  # "skipped": not migrated; "dropped": a value left out; "check": migrated, worth a look
    entity: str
    odoo_id: object
    field: str
    value: object
    reason: str


@dataclass
class Result:
    households: list = field(default_factory=list)
    farmers: list = field(default_factory=list)
    members: list = field(default_factory=list)
    phones: list = field(default_factory=list)
    lands: list = field(default_factory=list)
    crops: list = field(default_factory=list)
    livestock: list = field(default_factory=list)
    farm_inputs: list = field(default_factory=list)
    memberships: list = field(default_factory=list)
    issues: list = field(default_factory=list)
    # Draft farmers' submissions of the intake form, and the rows of their intake tables (mnemonic -> rows)
    submissions: list = field(default_factory=list)
    intake: dict = field(default_factory=dict)
    # What becomes of the Farmer IDs: kind (ID_KINDS) -> farmers
    id_counts: collections.Counter = field(default_factory=collections.Counter)
    placement: collections.Counter = field(default_factory=collections.Counter)  # PLACEMENT's kinds

    @classmethod
    def joined(cls, results):
        out = cls()
        for r in results:
            for name in ("households", "farmers", "members", "phones", "lands", "crops", "livestock", "farm_inputs",
                         "memberships", "issues", "submissions"):
                getattr(out, name).extend(getattr(r, name))
            for mnemonic, rows in r.intake.items():
                out.intake.setdefault(mnemonic, []).extend(rows)
            out.id_counts.update(r.id_counts)
            out.placement.update(r.placement)
        return out

    def tables(self):
        # parents before children
        return [("Household", self.households), ("Farmer", self.farmers), ("HouseholdMember", self.members),
                ("FarmerPhone", self.phones), ("Land", self.lands), ("Crop", self.crops), ("Livestock", self.livestock),
                ("FarmInputs", self.farm_inputs), ("MembershipDetails", self.memberships)]

    def intake_tables(self):
        """The intake form's tables: the submissions first, then the rows in the register's order."""
        return [("Submission", self.submissions)] + [(m, self.intake.get(m, [])) for m, _ in self.tables()]


def _base(kind, odoo_id, created, written, link=None, creator=None, approval=None, status=("ACTIVE", None)):
    """creator: the farmer profile user who created the record. approval: (when, by whom) the
    farmer was last approved in farmer profile, None if never; a record never approved takes
    its last change. status: (record_status, record_status_reason)."""
    created = created or datetime.utcnow()
    approved_at, approved_by = approval or (None, None)
    return {"internal_record_id": record_id(kind, odoo_id), "link_internal_record_id": link,
            "created_by": creator or MIGRATED_BY, "created_at": created,
            "last_approved_by": (approved_by if approved_at else None) or MIGRATED_BY,
            "last_approved_at": approved_at or written or created,
            "record_status": status[0], "record_status_reason": status[1]}


def approval(farmer):
    """(when, by whom) farmer profile last approved the farmer, or None."""
    return (farmer["approved_at"], farmer["approved_by"]) if farmer["approved_at"] else None


def status(farmer) -> tuple:
    """(record_status, record_status_reason) of a farmer in the register (decided 8 Dec 2026, issue 31). It follows
    farmer profile's approval state: approved, or approved with a change asked for since, is ACTIVE (legacy_state
    keeps the state). A draft goes to the intake form instead (is_draft, #67), and so does a rejected farmer, as a
    submission Gen2 rejected (is_rejected, decided 10 Dec 2026); one that is here anyway is INACTIVE. Disabled (the record, not a disability) is INACTIVE with
    its reason, as Gen2 disables a record; archived is ARCHIVED, Gen2's own status for it. Archived first, then
    disabled, then the state."""
    if farmer.get("active") is False:
        return ARCHIVED
    if farmer["disabled"] is not None:
        return "INACTIVE", farmer["disabled_reason"] or "Disabled in farmer profile"
    state = str(farmer["state"] or "draft").lower()
    if state in ACTIVE_STATES:
        return "ACTIVE", None
    if state == "rejected":
        return "INACTIVE", farmer["rejection_reason"] or "Rejected in farmer profile"
    return "INACTIVE", f"Not approved in farmer profile ({state})"


def _entity(pid, farmers) -> str:
    """How the issues name a person: as a farmer, or as a household member only."""
    return "farmer" if pid in farmers else "household_member"


def is_farmer(person) -> bool:
    """Gen1's "Are you a farmer?" answered yes (source.FARMER; decided 8 Dec 2026). No, or no answer, is not a
    farmer: a household member only (the mapping sheet, Farmer tab row 7)."""
    return C.yes_no(person["is_farmer"]) is True


def is_draft(person) -> bool:
    """A farmer whose farmer profile state is draft (or empty), not disabled and not archived: Gen2's register has
    no draft status, so such a farmer is loaded into Gen2's farmer intake form, not its register. An archived one
    is no draft waiting for approval: it goes to the register, ARCHIVED (status)."""
    return (is_farmer(person) and person["disabled"] is None and person.get("active") is not False
            and str(person["state"] or DRAFT_STATE).strip().lower() == DRAFT_STATE)


def is_rejected(person) -> bool:
    """A farmer rejected in farmer profile, not disabled and not archived (decided 10 Dec 2026): rejected is no
    inactive record. Gen2's farmer intake form has the same outcome, a submission it rejected, so such a farmer goes
    there as one: submitted (FINAL) and REJECTED, by whom and when farmer profile rejected it, with its reason."""
    return (is_farmer(person) and person["disabled"] is None and person.get("active") is not False
            and str(person["state"] or "").strip().lower() == REJECTED_STATE)


def _xy_points(text):
    """[[lon, lat], ...] from farmer profile's other shape format, "lon,lat; lon,lat; ..." (x,y pairs, longitude
    first), or None when the text is not that, or a point is off the globe."""
    points = []
    for pair in str(text).replace("\n", ";").split(";"):
        if not pair.strip():
            continue
        parts = [x.strip() for x in pair.split(",")]
        if len(parts) != 2:
            return None
        try:
            lon, lat = float(parts[0]), float(parts[1])
        except ValueError:
            return None
        if not (-180 <= lon <= 180 and -90 <= lat <= 90):
            return None
        points.append([lon, lat])
    return points or None


def fayda(value):
    """A Fayda ID without its spaces and dashes (farmer profile writes a FIN as 0000 0000 0000, and some as
    0000-0000-0000: decided 23 Dec 2026), or None."""
    if value is None:
        return None
    return re.sub(r"[\s-]+", "", str(value)) or None


def fayda_shape(value) -> str:
    """What a Fayda ID is made of, without the ID (issue 66): '8 digits', '12 digits, 2 other characters'.
    Spaces do not count."""
    text = fayda(value) or ""
    digits = len(re.findall(r"[0-9]", text))
    other = len(text) - digits
    out = f"{digits} digit{'' if digits == 1 else 's'}"
    return out + (f", {other} other character{'' if other == 1 else 's'}" if other else "")


def masked(foundational):
    return MASK + foundational[-4:] if foundational else None


def _name(*parts):
    return " ".join(str(p).strip() for p in parts if p and str(p).strip()) or None


def _float(value):
    return float(value) if value not in (None, "") else None


def _additional_info(text):
    """additional_g2p_info: the free-text 'other' answers Gen1 keeps by question, a JSON object,
    sometimes stored as a JSON string of one. (answers, whether it was one): the answers keyed as
    _question() keys them; ({}, True) when there is nothing."""
    import json
    value = text
    for _ in range(2):
        if isinstance(value, str):
            if not value.strip():
                return {}, True
            try:
                value = json.loads(value)
            except ValueError:
                return {}, False
    if value is None:
        return {}, True
    if not isinstance(value, dict):
        return {}, False
    out = {}
    for key, answer in value.items():
        out.setdefault(_question(key), (key, answer))
    return out, True


def _question(key) -> str:
    """A question of additional_g2p_info as one key: Gen1's writers spell them differently
    ('House Hold Income', 'Household Income', 'woreda')."""
    return re.sub(r"[^a-z]", "", str(key).lower())


def _answer(value):
    """A typed answer as text, None when there is none."""
    return str(value).strip() or None if value is not None else None


# The farmer's own answers that make a FarmInputs record (beside the lists: water, machinery, finance)
FARM_INPUT_FIELDS = ("do_you_use_fertilizer", "do_you_use_pesticide", "do_you_use_insecticide", "do_you_use_improved_seed",
                     "amount_fertilizer_utilized", "amount_pesticide_utilized", "amount_insecticide_utilized",
                     "amount_improved_seed_utilized", "access_to_machinery", "irrigation_types", "has_finance_access")


def _answered(person, lists) -> bool:
    """Whether a person answered any farm inputs question in farmer profile."""
    return any(lists.values()) or any(person[f] not in (None, "") for f in FARM_INPUT_FIELDS)


# The farmer's own answers on cooperatives and clusters: they make a MembershipDetails record
MEMBERSHIP_FIELDS = ("is_member_of_primary_cooperative", "primary_cooperative", "is_member_of_cooperative_union",
                     "cooperative_union", "is_member_in_farmer_cluster", "role_in_farmer_cluster", "primary_commodity")


def _member_answered(person) -> bool:
    """Whether a person answered any cooperative, union or cluster question in farmer profile."""
    return any(person[f] not in (None, "") for f in MEMBERSHIP_FIELDS)


# The Gen1 list items for a cooperative or union that is not in the list: the farmer types its name, which
# farmer profile keeps in additional_g2p_info (Gen2's form does the same: "other" and a typed name)
OTHER_COOPERATIVE = {"primary_cooperative": "other pc", "cooperative_union": "other cu"}
# Their questions in additional_g2p_info, as _question() keys them
TYPED_COOPERATIVE = {"primary_cooperative": "primarycooperative", "cooperative_union": "cooperativeunion"}
# ... and the registry's columns for the typed name (farmer-registry #543; fieldmap.NEWER), and its 'Other' picks
OTHER_COOPERATIVE_COLUMN = {"primary_cooperative": "other_primary_cooperative", "cooperative_union": "other_coop_union"}
OTHER_PICK = {"primary_cooperative": "Other PC", "cooperative_union": "Other CU"}
# The kebele typed beside "Other" for a land: Gen1 keeps one per farmer
TYPED_LAND_KEBELE = "landkebele"


def cooperative_name(person, which):
    """(the name Gen2 gets, the typed answer left out) for a cooperative or a union. The farmer's pick from
    the list is the name; when the pick is the list's 'Other', the name is what the farmer typed (None when
    nothing was). A typed answer beside any other pick, or beside none, is left out: Gen2's form takes it
    only with 'Other'."""
    pick = _answer(person[which])
    extra, _ = _additional_info(person["additional_g2p_info"])
    typed = _answer(extra.get(TYPED_COOPERATIVE[which], (None, None))[1])
    if pick and pick.lower() == OTHER_COOPERATIVE[which]:
        return typed, None
    return pick, typed


def cooperative_answer(person, which, has_other_column):
    """(the name Gen2 gets, the typed name for its other_* column, the typed answer left out) for a cooperative or a
    union. A registry with the other_* columns (farmer-registry #543) keeps the list's 'Other' as the pick and the
    typed name beside it; one without them takes the typed name as the name (cooperative_name). Gen1's ODK import
    leaves the pick empty when the farmer chose 'other' and keeps only the typed name: with the columns, that is
    'Other PC' / 'Other CU' and the typed name."""
    name, left_out = cooperative_name(person, which)
    pick = _answer(person[which])
    if has_other_column:
        if pick and pick.lower() == OTHER_COOPERATIVE[which]:
            return pick, name, None
        if not pick and left_out:
            return OTHER_PICK[which], left_out, None
    return name, None, left_out


def _ec(value):
    return gregorian_to_ethiopic_string(value) if isinstance(value, date) else None


class HouseholdHeld(Exception):
    """A household that is left out until farmer profile is corrected: it is reported as failed, and the next run
    tries it again."""


HEAD_MEMBERSHIP, MARKED_HEAD = "Head membership", "member marked household head"


def head_of(gid, memberships, people) -> tuple[dict, str]:
    """(the membership of a household's head, how farmer profile says so): the only Head membership, or else the only
    member marked household head. people: the people in scope. A household with neither is not read (source.HEADED,
    the same rule in SQL): should the two ever differ, it is held back, and no head is guessed."""
    members = [m for m in memberships if m["farmer_id"] in people]
    heads, how = [m for m in members if "head" in (m.get("kinds") or "").lower().split(",")], HEAD_MEMBERSHIP
    if len(heads) != 1:
        heads, how = [m for m in members if C.yes_no(people[m["farmer_id"]]["hh_is_household_head"])], MARKED_HEAD
    if len(heads) != 1:
        raise HouseholdHeld(f"household {gid}: farmer profile does not say which is its head (no single Head membership, "
                            "no single member marked household head): set one in farmer profile")
    return heads[0], how


class Transformer:
    def __init__(self, pack_codes: C.PackCodes, geo, master=None):
        """master: masterdata.MasterData. Every coded value is checked against
        it, and one it does not have is left empty and reported."""
        self.codes = pack_codes
        self.geo = geo
        self.master = master

    def __call__(self, data: dict) -> Result:
        out = Result()
        self.out = out
        self.typed_land_kebele = {}  # farmer -> (question, the land kebele typed beside "Other"): farmer() fills it
        ids = self.reg_ids(data["ids"], {f["id"]: "farmer" if is_farmer(f) else "household_member"
                                         for f in data["farmers"]})
        incomes, phones = {}, {}
        for row in data["incomes"]:
            incomes.setdefault(row["partner_id"], []).append(row["name"])
        for row in data["phones"]:
            phones.setdefault(row["partner_id"], []).append(row)
        lands_of = {}
        for row in data["lands"]:
            lands_of.setdefault(row["partner_id"], []).append(row)
        crops_of, livestock_of, inputs_of = {}, {}, {}
        for row in data["crops"]:
            crops_of.setdefault(row["partner_id"], []).append(row)
        for row in data["livestock"]:
            livestock_of.setdefault(row["partner_id"], []).append(row)
        for row in data["inputs"]:
            inputs_of.setdefault(row["partner_id"], {}).setdefault(row["kind"], []).append(row["name"])
        # every active person; only those who are farmers get a Farmer record, everyone is a member
        people = {f["id"]: f for f in data["farmers"]}
        farmers = {pid: p for pid, p in people.items() if is_farmer(p)}
        for fid, f in farmers.items():
            # approved as status() has it: an archived or disabled farmer is not ACTIVE in Gen2, whatever its state
            if f["is_duplicated"] is True and status(f)[0] == "ACTIVE":
                self.issue("check", "farmer", fid, "is_duplicated", True,
                           "flagged as a duplicate in farmer profile, and approved: worth a look")
        groups = {h["id"]: h for h in data["households"]}
        # what a person's Farmer and member records share, worked out (and reported) once
        details = {pid: self.details(pid, p, pid in farmers, ids.get(pid, {}), phones.get(pid, []))
                   for pid, p in people.items()}

        # Households: Odoo groups, and one of their own for a farmer in none
        members_of = {}
        for m in data["memberships"]:
            members_of.setdefault(m["household_id"], []).append(m)
        household_of = {}
        in_households = {}
        for gid in sorted(members_of):
            for m in members_of[gid]:
                household_of.setdefault(m["farmer_id"], record_id("household", gid))
                in_households.setdefault(m["farmer_id"], []).append(gid)
        for fid, gids in in_households.items():
            if fid in people and len(set(gids)) > 1:
                self.issue("check", _entity(fid, farmers), fid, "household", ", ".join(map(str, gids)),
                           "in several households in farmer profile: linked to the lowest household id")
        no_head = {row["farmer_id"]: row["household_id"] for row in data.get("headless", ())}
        copy_of = {row["farmer_id"]: (row["copy_of"], row.get("twin")) for row in data.get("headless", ()) if row.get("copy_of")}
        for fid, person in people.items():
            alone = fid not in household_of
            if fid not in farmers and not alone:
                self.issue("check", "household_member", fid, "is_farmer", person["is_farmer"],
                           "not a farmer in farmer profile: a household member only, no Farmer record")
            if fid not in farmers and clean_farmer_id(person["farmer_id"]):
                self.issue("dropped", "household_member", fid, "farmer_id", None, "not a farmer: no Farmer record "
                           "to carry the Farmer ID in legacy_farmer_id")
            if not alone:
                continue
            if fid in no_head:
                if fid in farmers:
                    out.placement["no_head"] += 1
                    household_of[fid] = None
                    self.issue("check", "farmer", fid, "household", no_head[fid], NO_HEAD)
                    if fid in copy_of:
                        other, twin = copy_of[fid]
                        self.issue("check", "farmer", fid, "duplicate", f"farmer {twin} in household {other}", NO_HEAD_COPY_FARMER)
                elif fid in copy_of:
                    other, twin = copy_of[fid]
                    out.placement["no_head_copy"] += 1
                    self.issue("skipped", "household_member", fid, "household",
                               f"{no_head[fid]} is a copy of {other} (this person: {twin})", NO_HEAD_COPY)
                else:
                    out.placement["no_head_not_migrated"] += 1
                    self.issue("skipped", "household_member", fid, "household", no_head[fid], NO_HEAD_NOT_A_FARMER)
                continue
            # In no household in farmer profile (decided 9 Dec 2026): a farmer marked household head gets a household
            # of their own, as its head; a farmer who is not gets none (a Farmer record without a household); someone
            # who is not a farmer has nothing to be a member of, and is not migrated
            if fid in farmers and C.yes_no(person["hh_is_household_head"]) is True:
                out.placement["solo"] += 1
                household_of[fid] = record_id("household", f"solo-{fid}")
                members_of[f"solo-{fid}"] = [{"id": f"solo-{fid}", "household_id": f"solo-{fid}", "farmer_id": fid,
                                              "kinds": "Head"}]
                self.issue("check", "farmer", fid, "household", None,
                           "in no household in farmer profile, and marked household head: given a household of their "
                           "own, as its head")
            elif fid in farmers:
                out.placement["no_household"] += 1
                household_of[fid] = None
                self.issue("check", "farmer", fid, "household", person["hh_is_household_head"],
                           NO_HOUSEHOLD)
            else:
                out.placement["alone_not_migrated"] += 1
                self.issue("skipped", "household_member", fid, "household", None, ALONE_NOT_A_FARMER)

        # each person's relationship to their household's head, as household() works it out (None for the head):
        # a farmer's Farmer record takes it too, where the registry has the column (farmer-registry 1.0.6)
        self.relationship_of = {}
        for gid, memberships in members_of.items():
            self.household(gid, groups.get(gid), memberships, people, ids, details)

        for fid, farmer in farmers.items():
            farmer_row = self.farmer(farmer, household_of[fid], ids.get(fid, {}), incomes.get(fid, []), details[fid])
            if self.has_column("Farmer", "relationship_to_head"):
                farmer_row["relationship_to_head"] = self.relationship_of.get(fid)
            # a farmer's phones, lands, crops, livestock and farm inputs follow the farmer: approved when and by
            # whom it was, and its status
            follows = (approval(farmer), (farmer_row["record_status"], farmer_row["record_status_reason"]))
            self.phones(fid, farmer_row, details[fid]["numbers"], follows)
            land_rows = self.lands(fid, farmer_row, lands_of.get(fid, []), follows)
            self.crops(fid, farmer_row, crops_of.get(fid, []), follows)
            self.livestock(fid, farmer_row, livestock_of.get(fid, []), follows)
            self.farm_inputs(farmer, farmer_row, inputs_of.get(fid, {}), follows)
            self.membership_details(farmer, farmer_row, follows)
            farmer_row.update(land_rollup((l["land_ownership_type"], l["area_in_hectare"]) for l in land_rows))
            out.farmers.append(self.checked("Farmer", "farmer", fid, farmer_row))
        for pid in people.keys() - farmers.keys():
            # lands, crops, livestock and farm inputs belong to a Farmer record in Gen2
            for l in lands_of.get(pid, []):
                self.issue("skipped", "land", l["id"], "partner_id", None, NOT_A_FARMER)
            for c in crops_of.get(pid, []):
                self.issue("skipped", "crop", c["id"], "partner_id", None, NOT_A_FARMER)
            for v in livestock_of.get(pid, []):
                self.issue("skipped", "livestock", v["id"], "partner_id", None, NOT_A_FARMER)
            if _answered(people[pid], inputs_of.get(pid, {})):
                self.issue("skipped", "farm_inputs", pid, "partner_id", None, NOT_A_FARMER)
            if _member_answered(people[pid]):
                self.issue("skipped", "membership", pid, "partner_id", None, NOT_A_FARMER_MEMBERSHIP)
        self.route(out, people, farmers, members_of, household_of)
        out.id_counts.update(self.id_kinds(farmers))
        out.placement.update({"farmers_register": len(out.farmers), "farmers_draft": len(out.intake.get("Farmer", [])),
                              "households_register": len(out.households)})
        return out

    # The attribute of Result that holds each register's rows, and the column that links a row to the one
    # that owns it (a farmer's children link to the farmer, the members to their household)
    _ROWS = (("Household", "households"), ("Farmer", "farmers"), ("HouseholdMember", "members"),
             ("FarmerPhone", "phones"), ("Land", "lands"), ("Crop", "crops"), ("Livestock", "livestock"),
             ("FarmInputs", "farm_inputs"), ("MembershipDetails", "memberships"))

    @staticmethod
    def id_kinds(farmers) -> collections.Counter:
        """Where each farmer's Gen1 Farmer ID goes (ID_KINDS): counted, not an issue per farmer."""
        out = collections.Counter()
        for f in farmers.values():
            if not is_farmer(f):
                continue
            where = "draft_" if is_draft(f) else "rejected_" if is_rejected(f) else ""
            out[where + ("legacy" if clean_farmer_id(f["farmer_id"]) else "none")] += 1
        return out

    def route(self, out, people, farmers, members_of, household_of):
        """Draft farmers go to Gen2's farmer intake form, as a submission each, not to its register.
        A draft farmer has no Gen2 Farmer ID: Gen2 gives one when the submission is approved. Its Gen1 Farmer ID is in
        legacy_farmer_id, as every farmer's, and the submission's remarks carry it. The farmer's phones, lands, crops,
        livestock, farm inputs and memberships go into the same submission. The household goes into it too when
        that farmer is its only farmer, or its head when all its farmers are drafts (the other drafts' submissions
        link to it); otherwise it stays in the register and the draft farmers link to it."""
        # the rejected ones go there too, as submissions Gen2 rejected (is_rejected)
        drafts = {fid: f for fid, f in farmers.items() if is_draft(f) or is_rejected(f)}
        if not drafts:
            return
        farmer_of = {record_id("farmer", fid): fid for fid in drafts}
        inside = {}  # the id of a household that goes into a submission -> its farmer
        for gid, memberships in members_of.items():
            hid = record_id("household", gid)
            members = [m["farmer_id"] for m in memberships if m["farmer_id"] in farmers]
            if len(members) == 1 and members[0] in drafts and household_of.get(members[0]) == hid:
                inside[hid] = members[0]
                out.placement["households_single"] += 1
                continue
            waiting = [fid for fid in members if fid in drafts]
            if not waiting:
                continue
            others = [fid for fid in members if fid not in drafts]
            if not others and len(waiting) > 1:
                head = self.draft_head(gid, memberships, people, drafts)
                if head in inside.values():
                    raise HouseholdHeld(f"household {gid}: its head, farmer {head}, is the head of another household "
                                        "whose farmers are all drafts, and a submission holds one household")
                inside[hid] = head
                out.placement["households_head"] += 1
                out.placement["drafts_linking"] += len(waiting) - 1
                self.issue("check", "household", gid, "farmers", len(waiting),
                           f"all its farmers are drafts in farmer profile: it is in the submission of its head, "
                           f"farmer {head}, and the submissions of the others link to it")
            elif others and not any(status(farmers[fid])[0] == "ACTIVE" for fid in others):
                self.issue("check", "household", gid, "farmers", len(members),
                           "none of its other farmers is approved in farmer profile: it is ACTIVE in the registry "
                           "for its draft farmers")
            if hid not in inside:
                out.placement["households_kept"] += 1

        def owner(mnemonic, row):
            if mnemonic == "Farmer":
                return farmer_of.get(row["internal_record_id"])
            if mnemonic == "Household":
                return inside.get(row["internal_record_id"])
            if mnemonic == "HouseholdMember":
                return inside.get(row["link_internal_record_id"])
            return farmer_of.get(row["link_internal_record_id"])

        for mnemonic, name in self._ROWS:
            kept = []
            for row in getattr(out, name):
                fid = owner(mnemonic, row)
                if fid is None:
                    kept.append(row)
                    continue
                row.update(submission_id=submission_id(fid), application_reference=application_reference(fid),
                           record_status="ACTIVE", record_status_reason=None)
                if mnemonic == "Farmer":
                    row["functional_record_id"] = None
                out.intake.setdefault(mnemonic, []).append(row)
            setattr(out, name, kept)
        for fid, f in drafts.items():
            number = clean_farmer_id(f["farmer_id"])
            created = f["create_date"] or datetime.utcnow()
            farmer_id = f"Gen 1 Farmer ID {number}" if number else "no Gen 1 Farmer ID"
            row = {
                "submission_id": submission_id(fid), "application_reference": application_reference(fid),
                "form_id": INTAKE_FORM_ID, "register_id": INTAKE_REGISTER_ID, "draft_status": "DRAFT",
                "approval_status": "PENDING", "submission_source": SUBMISSION_SOURCE,
                "register_ingest_process_status": "NOT_APPLICABLE", "number_of_verifications_required": 1,
                "number_of_verifications_done": 0,
                "remarks": "Migrated from Gen 1 draft farmer, " + farmer_id,
                "first_created_at": created, "last_updated_at": created,
                "created_by": f["creator"] or MIGRATED_BY, "approved_by": None, "approved_at": None}
            if is_rejected(f):
                # as Gen2 rejects a submission: submitted, REJECTED, by whom and when (approved_by, approved_at)
                reason = (f.get("rejection_reason") or "").strip()
                row.update(draft_status="FINAL", approval_status="REJECTED",
                           approved_by=f.get("rejected_by") or MIGRATED_BY,
                           approved_at=f.get("rejected_at") or f["write_date"] or created,
                           remarks="Migrated from Gen 1 rejected farmer" + (f" ({reason})" if reason else "")
                                   + ", " + farmer_id)
            out.submissions.append(row)

    @staticmethod
    def draft_head(gid, memberships, people, drafts):
        """The draft farmer whose submission carries a household of drafts only: its head. When that is a person who is
        not a draft farmer, the household is held back (HouseholdHeld) until farmer profile says another."""
        membership, how = head_of(gid, memberships, people)
        head = membership["farmer_id"]
        if head not in drafts:
            raise HouseholdHeld(f"household {gid}: all its farmers are drafts, but its head (the {how}, "
                                f"{head}) is not one of them: set a draft farmer as its head in farmer profile")
        return head

    def details(self, pid, person, farmer: bool, reg_ids, phone_rows) -> dict:
        """What a person's Farmer and member records share: their Fayda ID, phone numbers,
        marital status, education and location. Reported once, under the Farmer record when the
        person is a farmer, else under the member record."""
        entity = "farmer" if farmer else "household_member"
        foundational, fin = self.foundational(pid, reg_ids, entity), self.fin(pid, reg_ids, entity)
        numbers = self.numbers(phone_rows)
        return {
            "foundational": foundational, "fin": fin, "numbers": numbers,
            "fields": {
                "foundational_id": foundational,
                "phone_numbers": [{"type": n["phone_type"].lower(), "number": n["phone_e164"],
                                   "is_primary": n["is_primary"]} for n in numbers] or None,
                "marital_status": self.code(entity, pid, "martial_status", person["martial_status"], C.MARITAL_STATUS),
                "education_level": self.code(entity, pid, "education", person["education"], C.EDUCATION),
                **self.location(entity, pid, {lvl: person[f"{lvl}_code"] for lvl in ("region", "zone", "woreda", "kebele")}),
            }}

    def reg_ids(self, rows, people) -> dict:
        """person -> {ID type: value}, one value per type: the first (rows come in Odoo id order).
        people: person -> how the issues name them ("farmer" or "household_member").
        An ID of a type with no Gen2 column (for a person who is not a farmer: no column on their household
        member record), or a second, different one of a type, is reported for the people migrated. The report names the type, never the value: these are national IDs."""
        out = {}
        self.id_rows = {}  # (person, FAN, UID or RID) -> farmer profile's record of it
        for row in rows:
            pid, kind, value = row["partner_id"], row["id_type"], row["value"]
            mine = out.setdefault(pid, {})
            if kind not in ID_TYPES:
                if pid in people:
                    self.issue("dropped", people[pid], pid, "reg_ids", kind, "no Gen2 column for this ID type")
                continue
            if people.get(pid) == "household_member" and kind not in MEMBER_ID_TYPES:
                self.issue("dropped", "household_member", pid, "reg_ids", kind,
                           "no Gen2 column for this ID type on a household member (only a Farmer record has one)")
                continue
            if kind == "PSUT":
                if value in (None, ""):
                    continue
                if len(value) > 100:
                    if pid in people:
                        self.issue("dropped", people[pid], pid, "reg_ids", kind, "PSUT exceeds 100 characters")
                    continue
            if kind not in mine:
                mine[kind] = value
                if kind in ("FAN", "UID", "RID"):
                    self.id_rows[pid, kind] = row
            elif pid in people and ((mine[kind] != value) if kind == "PSUT" else (fayda(mine[kind]) != fayda(value))):
                self.issue("check", people[pid], pid, "reg_ids", kind, f"more than one {kind}: the first is kept")
        return out

    def checked(self, register, entity, odoo_id, row) -> dict:
        """Leave out every coded value Master Data does not have (a list keeps the values it has)."""
        if self.master is None:
            return row
        for column, value in row.items():
            allowed = self.master.allowed(register, column)
            if allowed is None or value is None or value == "" or value == []:
                continue
            lists = "/".join(sorted(self.master.bindings[(register, column)]))
            values = value if isinstance(value, list) else [value]
            missing = [v for v in values if v not in allowed]
            for v in missing:
                self.issue("dropped", entity, odoo_id, column, v, f"not in Master Data ({lists}): left empty")
            if missing:
                kept = [v for v in values if v in allowed]
                row[column] = (kept or None) if isinstance(value, list) else None
        return row

    @staticmethod
    def is_date_column(register, column) -> bool:
        """Whether the registry keeps this column as a date (Land.year_of_acquisition: a date since farmer-registry
        1.0.7-develop.144, a year as a number before)."""
        import sqlalchemy as sa
        from .load import _plan
        col = _plan(register)[0].__table__.columns.get(column)
        return col is not None and isinstance(col.type, sa.Date)

    @staticmethod
    def has_column(register, column) -> bool:
        """Whether the registry's register has this column (some are newer than the oldest registry
        the migration still runs on: fieldmap.NEWER)."""
        from .load import _plan
        return column in _plan(register)[4]

    def issue(self, severity, entity, odoo_id, field_, value, reason):
        self.out.issues.append(Issue(severity, entity, odoo_id, field_, value, reason))

    def code(self, entity, odoo_id, field_, value, table):
        result = C.lookup(table, value) if isinstance(table, dict) else table(value)
        if value not in (None, "") and result is None:
            self.issue("dropped", entity, odoo_id, field_, value, "no registry code for this value")
        return result

    def location(self, entity, odoo_id, codes: dict) -> dict:
        pcode, level = self.geo.lowest(codes)
        given = [lvl for lvl in ("kebele", "woreda", "zone", "region") if codes.get(lvl)]
        if given and pcode is None:
            self.issue("dropped", entity, odoo_id, "location", codes, "no P-code in Master Data for any level: left empty")
        elif given and level != given[0]:
            self.issue("check", entity, odoo_id, "location", codes.get(given[0]),
                       f"no P-code in Master Data for the {given[0]}: located at its {level} {pcode}")
        return {"geo_lowest_level_value_id": pcode, "geo_code_hierarchy_json": self.geo.hierarchy(pcode),
                "country_code": "ET"}

    # -- registers --------------------------------------------------------------------------

    def farmer(self, f, household_id, reg_ids, income_names, mine) -> dict:
        fid = f["id"]
        row = _base("farmer", fid, f["create_date"], f["write_date"], link=household_id, creator=f["creator"],
                    approval=approval(f), status=status(f))
        extra, readable = _additional_info(f["additional_g2p_info"])
        if not readable:  # the answers are free text: the report names the field, not what was typed
            self.issue("dropped", "farmer", fid, "additional_g2p_info", None, "not a JSON object: left out")
        typed = lambda question: _answer(extra.pop(question, (None, None))[1])  # noqa: E731
        language = self.code("farmer", fid, "primary_Language", f["language"], self.codes.language)
        # Gen1's ODK import left the language empty when the form's answer did not match its list ("other": the list's
        # Other Languages has code Other) and kept the answer as a typed one. An answer that is on the list is the
        # language; a language typed in words stays in other_language.
        said = _answer(extra.get("primarylanguage", (None, None))[1])
        if language is None and not f["language"] and said and self.codes.language(said):
            language = self.codes.language(said)
            extra.pop("primarylanguage")
            self.issue("check", "farmer", fid, "primary_Language", said,
                       "empty in farmer profile; its ODK answer, kept beside it, is on the language list: taken")
        names = self.names(f)
        income = [C.lookup(C.INCOME, name) for name in income_names]
        others = [n for n, code in zip(income_names, income) if code is None and n not in (None, "")]
        for name in others:
            self.issue("check", "farmer", fid, "hh_income", name,
                       f"{ADDED_AS_OTHER} ({C.OTHER_INCOME}, the name in source_of_income_other)")
        typed_income = typed("householdincome")
        if typed_income:
            others.append(typed_income)
        income = [c for c in income if c] + ([C.OTHER_INCOME] if others and C.OTHER_INCOME not in income else [])
        foundational, fin = mine["foundational"], mine["fin"]
        row.update(mine["fields"])
        row.update({
            "legacy_id": str(fid),  # the Gen1 row, to trace the Gen2 record back
            # The Gen2 Farmer ID is Gen2's to give: finalize queues the farmer for one and puts TEMP- here. The Gen1
            # Farmer ID goes to legacy_farmer_id only (below).
            "functional_record_id": None,
            # The farmer's data consent is yes for every migrated farmer, register and intake form alike (decided
            # 14 Dec 2026): they consented when farmer profile registered them.
            "consent_form": True,
            "first_name": f["given_name"], "middle_name": f["family_name"], "last_name": f["gf_name_eng"],
            **names,
            # The farmer's language: also the one the *_local names are written in
            "mother_tongue": language, "language_spoken": language, "local_language": None,
            "gender": self.code("farmer", fid, "gender", f["gender"], C.GENDER),
            "birth_date": f["birthdate"], "birth_date_ec": _ec(f["birthdate"]), "estimated_age": f["age_int"],
            "disabled": C.yes_no(f["is_disabled"]),
            "farming_type": self.code("farmer", fid, "farming_type", f["farming_type"], C.FARMING_TYPE),
            "has_personal_phone": C.yes_no(f["has_personal_phone"]),
            # a FAN or a FIN is a national ID, whatever Gen1's answer (20 Dec 2026): Gen1 says no for most farmers who
            # have one, and Gen2 shows the Fayda ID only on a yes (on a no it asks for the RID instead)
            "has_national_id": bool(foundational or fin) or C.yes_no(f["has_national_id"]) or False,
            "is_household_head": C.yes_no(f["hh_is_household_head"]),
            "is_psnp_user": f["is_psnp_user"],
            "is_farmer": C.yes_no(f["is_farmer"]),  # always yes: only a yes gets a Farmer record
            "occupation": f["occupation"] or None, "address_line_1": f["address"] or None,
            "email": f["email"], "registration_date": f["registration_date"],
            # the main income: the only one, or the first of several by the mapping sheet's priority (issue 34)
            "source_of_income": C.main_income(income),
            "income_sources": income or None,
            "source_of_income_other": ", ".join(others) or None,
            "national_id_masked": masked(foundational), "rid": reg_ids.get("RID"),
            "odk_farmer_id": reg_ids.get("Farmer ODK ACK ID"), "pula_id": reg_ids.get("Mavuno Farmer ID"),
            "psut": reg_ids.get("PSUT"),
            "odk_instance_id": f["odk_instance_id"],
            "legacy_state": f["state"],
            "import_source": f["import_source"], "is_duplicated": f["is_duplicated"],
            "latitude": _float(f["partner_latitude"]), "longitude": _float(f["partner_longitude"]),
            "enumerator_name": f["enumerator_name"], "enumerator_user_id": f["enumerator_user_id"],
            "data_collection_date": f["data_collection_date"],
            "enumerator_latitude": _float(f["enum_latitude"]), "enumerator_longitude": _float(f["enum_longitude"]),
            "enumerator_altitude": _float(f["enum_altitude"]), "enumerator_accuracy": _float(f["enum_accuracy"]),
            "region_name": f["region_name"], "zone_name": f["zone_name"],
            "woreda_name": f["woreda_name"], "kebele_name": f["kebele_name"],
        })
        # the registry's "Data migration related fields" (fieldmap.NEWER): only where it has them
        newer = {**self.id_fields(fid, foundational, fin, reg_ids.get("RID")), "is_orphan": C.yes_no(f.get("is_orphan")),
                 # Gen1's "approximate birthdate", the other way round (farmer-registry 1.0.6); no birth date: no answer
                 "knows_exact_birth_date": False if f.get("birthdate_not_exact") is True else (True if f["birthdate"] else None),
                 # Gen1's ODK member ID, on the farmer too (farmer-registry 1.0.7); the member record has it as well
                 "odk_member_id": reg_ids.get("Member ODK ACK ID"),
                 "import_sources": f.get("source_dbs") or None, "legacy_farmer_id": clean_farmer_id(f["farmer_id"])}
        row.update({column: value for column, value in newer.items() if self.has_column("Farmer", column)})
        # the typed region and zone fill the names Gen1 left empty; the woreda, kebele and language
        # have columns of their own, beside the ones chosen from the lists
        for question, column in (("region", "region_name"), ("zone", "zone_name")):
            answer = typed(question)
            if answer and not row[column]:
                row[column] = answer
        for question, column in (("woreda", "other_woreda"), ("kebele", "other_kebele"),
                                 ("primarylanguage", "other_language")):
            answer = typed(question)
            if not answer:
                continue
            if self.has_column("Farmer", column):
                row[column] = answer
            else:
                self.issue("dropped", "farmer", fid, f"additional_g2p_info.{question}", None,
                           f"free-text answer: this registry has no {column} column yet")
        for question in TYPED_COOPERATIVE.values():  # membership_details takes them (or reports them)
            extra.pop(question, None)
        # the land kebele typed beside "Other": lands() puts it on the farmer's lands that have no kebele
        if self.has_column("Land", "other_land_kebele"):
            key, value = extra.pop(TYPED_LAND_KEBELE, (None, None))
            if _answer(value):
                self.typed_land_kebele[fid] = (key, _answer(value))  # the question as Gen1 spells it, and the answer
        for question, (key, value) in extra.items():
            if _answer(value):
                self.issue("dropped", "farmer", fid, f"additional_g2p_info.{key}", None, "free-text answer: no Gen2 column")
        # Gen2's own rule for names in the farmer's language (its form checks it on every save)
        for problem in local_name_problems(row):
            self.issue("check", "farmer", fid, "first_name_other", _name(*(names[k] for k in LOCAL_NAMES)), problem)
        return row

    @staticmethod
    def names(person) -> dict:
        """The name in Amharic, and in the person's own language, each in its own Gen2 columns."""
        amharic = (person["first_name_amh"], person["family_name_amh"], person["gf_name_amh"])
        other = (person["first_name_other"], person["family_name_other"], person["gf_name_other"])
        return {**dict(zip(AMHARIC_NAMES, amharic, strict=True)), **dict(zip(LOCAL_NAMES, other, strict=True))}

    def foundational(self, fid, reg_ids, entity="farmer"):
        """The Fayda ID: the FAN, without spaces (the FIN is not one: decided 11 Dec 2026). One that is not 16 digits
        is left out and reported."""
        value = fayda(reg_ids.get("FAN"))
        if value and not FAN.match(value):
            self.issue("dropped", entity, fid, "foundational_id", fayda_shape(value), "FAN is not 16 digits: left out")
            return None
        return value

    def fin(self, fid, reg_ids, entity="farmer"):
        """The FIN (farmer profile's UID), without spaces. One that is not 12 digits is left out and reported, and so
        is one the registry has no field for (a registry from before, fieldmap.NEWER)."""
        value = fayda(reg_ids.get("UID"))
        if value and not FIN.match(value):
            self.issue("dropped", entity, fid, "fin", fayda_shape(value), "FIN (UID) is not 12 digits: left out")
            return None
        if value and not self.has_column("Farmer" if entity == "farmer" else "HouseholdMember", "fin"):
            self.issue("dropped", entity, fid, "fin", None, "FIN (UID): this registry has no field for it yet")
        return value

    def id_fields(self, fid, foundational, fin, rid) -> dict:
        """What farmer profile holds with each ID that is migrated, as it is: its status, description and expiry date;
        and Fayda's own answer, for the FAN (else the FIN), and the FIN's and the RID's each in its own columns too, as
        the registry's own check writes them (farmer-registry #516, #525)."""
        rows = {"foundational_id": self.id_rows.get((fid, "FAN"), {}) if foundational else {},
                "fin": self.id_rows.get((fid, "UID"), {}) if fin else {},
                "rid": self.id_rows.get((fid, "RID"), {}) if rid else {}}
        out = {"fin": fin}
        for name, row in rows.items():
            out.update({f"{name}_status": row.get("status") or None, f"{name}_description": row.get("description") or None,
                        f"{name}_expiry_date": row.get("expiry_date")})
        answer = rows["foundational_id"] or rows["fin"]
        validated = {"true": True, "false": False}
        return {**out, "fayda_validated": validated.get(answer.get("fayda_processed")),
                "fayda_response": answer.get("fayda_response_status") or None,
                **{f"{name}_validated": validated.get(rows[name].get("fayda_processed")) for name in ("fin", "rid")},
                **{f"{name}_response": rows[name].get("fayda_response_status") or None for name in ("fin", "rid")}}

    def household(self, gid, group, memberships, people, ids, details):
        members = [(m, people.get(m["farmer_id"])) for m in memberships]
        missing = [m["farmer_id"] for m, f in members if f is None]
        for fid in missing:
            self.issue("skipped", "household_member", fid, "individual", None, "member is not a registrant in farmer profile")
        members = [(m, f) for m, f in members if f is not None]
        head_membership, how = head_of(gid, memberships, people)
        head = people[head_membership["farmer_id"]]
        if how == MARKED_HEAD:
            self.issue("check", "household", gid, "head", head["id"], "no single Head membership: head taken from the "
                       + MARKED_HEAD)
        created = (group or {}).get("create_date") or head["create_date"]
        written = (group or {}).get("write_date") or head["write_date"]
        creator = (group or {}).get("creator") or head["creator"]
        # The household's own state first (disabled, archived, not a household), then ACTIVE when one of its
        # farmers is; its members take its status, so it keeps its head. Only its farmers count (a household
        # member who is not a farmer is never approved in farmer profile), and a draft farmer counts too: the
        # household stays in the register for the draft farmers that link to it (a household of drafts only goes
        # into its head's submission instead: route())
        own = self.household_status(gid, group)
        if own is None:
            farmer_people = [f for _, f in members if is_farmer(f)] or [f for _, f in members]
            statuses = [status(f) for f in farmer_people]
            if any(s == "ACTIVE" for s, _ in statuses) or any(is_draft(f) for f in farmer_people):
                own = ("ACTIVE", None)
            elif len(statuses) == 1:
                own = statuses[0]
            elif all(s == "ARCHIVED" for s, _ in statuses):
                own = ("ARCHIVED", "Everyone in it is archived in farmer profile")
            else:
                own = ("INACTIVE", "None of its farmers is approved in farmer profile")
        row = _base("household", gid, created, written, creator=creator, approval=approval(head), status=own)
        row.update({
            # the Gen1 household's row; a farmer in no household gets one of their own that Gen1 has no row for
            "legacy_id": str(gid) if isinstance(gid, int) else None,
            "address_line_1": _answer((group or {}).get("address")),
            "household_head": _name(head["given_name"], head["family_name"], head["gf_name_eng"]),
            # the head's answer as Gen1 has it; empty stays empty (the migration counts nothing)
            "size_of_group": head["size_of_family"],
            "number_of_children": head["number_of_children_in_family"],
            "number_of_male_members": head["number_of_males_in_family"],
            "number_of_female_members": head["number_of_females_in_family"],
            "other_land_owner": C.yes_no(head["other_family_member_own_land"]),
            "other_farmer_in_household": C.yes_no(head["other_farmer_in_hh"]),
            "father_included": head["father_included"], "mother_included": head["mother_included"],
        })
        row.update(self.location("household", gid, {lvl: head[f"{lvl}_code"] for lvl in ("region", "zone", "woreda", "kebele")}))
        self.out.households.append(self.checked("Household", "household", gid, row))
        for m, f in members:
            is_head = m is head_membership
            kinds = [k for k in (m.get("kinds") or "").split(",") if k and k.lower() != "head"]
            relationship = C.HEAD if is_head else self.code("household_member", m["id"], "kind",
                                                            kinds[0] if kinds else None, C.RELATIONSHIP)
            self.relationship_of[f["id"]] = None if is_head else relationship
            # a member takes the household's status, so it keeps its head; one archived in farmer profile is
            # ARCHIVED (the head stays as the household is)
            member_status = ARCHIVED if f.get("active") is False and not is_head else own
            member = _base("member", m["id"], f["create_date"], f["write_date"], link=row["internal_record_id"],
                           creator=f["creator"], approval=approval(f), status=member_status)
            member.update({
                "first_name": f["given_name"], "middle_name": f["family_name"], "last_name": f["gf_name_eng"],
                **self.names(f),
                "gender": C.lookup(C.GENDER, f["gender"]), "birth_date": f["birthdate"],
                "birth_date_ec": _ec(f["birthdate"]), "is_disabled": C.yes_no(f["is_disabled"]),
                "is_head": is_head, "relationship_to_the_head": relationship, "registration_date": f["registration_date"],
                "odk_member_id": ids.get(f["id"], {}).get("Member ODK ACK ID"),
                **details[f["id"]]["fields"],
                **({"fin": details[f["id"]]["fin"]} if self.has_column("HouseholdMember", "fin") else {}),
            })
            self.out.members.append(self.checked("HouseholdMember", "household_member", m["id"], member))

    def household_status(self, gid, group):
        """(record_status, reason) the household (group) itself calls for, None when it calls for none (its
        farmers decide). Disabled: INACTIVE with its reason (the mapping sheet's Household tab). Archived:
        ARCHIVED, reported when someone in it is not. Of a kind that is not Household: INACTIVE, reported."""
        if not group:
            return None
        if group.get("disabled") is not None:
            return "INACTIVE", group.get("disabled_reason") or "Disabled in farmer profile"
        if group.get("active") is False:
            self.issue("check", "household", gid, "active", False,
                       "archived in farmer profile, but has a member who is not: loaded ARCHIVED")
            return ARCHIVED
        kind = _answer(group.get("kind"))
        if kind and kind.lower() not in HOUSEHOLD_KINDS:
            self.issue("check", "household", gid, "kind", kind,
                       "a group of this kind is not a household in farmer profile: loaded INACTIVE")
            return "INACTIVE", f"Not a household in farmer profile (group kind {kind})"
        return None

    def numbers(self, rows) -> list:
        """A person's numbers that are not disabled, each once. The first one farmer profile
        marks primary is the primary (else the first number)."""
        out = []
        rows = sorted((p for p in rows if not p["disabled"]),
                      key=lambda p: (str(p["phone_type"] or "").lower() != "primary", p["id"]))
        for p in rows:
            national, e164 = normalize_phone(p["phone_no"], "ET")
            if not national:
                self.issue("dropped", "phone", p["id"], "phone_no", p["phone_no"], "not a readable Ethiopian number")
                continue
            if any(o["phone_number"] == national for o in out):
                # a second row for a number the farmer has: no value is lost, the number is in Gen2 once
                self.issue("skipped", "phone", p["id"], "phone_no", p["phone_no"],
                           "the farmer has this number already: kept once")
                continue
            first = not out
            kind = str(p["phone_type"] or "").lower()
            out.append({"row": p, "phone_type": "primary" if first else ("other" if kind == "other" else "secondary"),
                        "phone_number": national, "phone_e164": e164, "is_primary": first})
        return out

    def phones(self, fid, farmer_row, numbers, follows) -> list:
        """A farmer's numbers as FarmerPhone records."""
        out = []
        for n in numbers:
            p = n["row"]
            row = _base("phone", p["id"], p["create_date"], p["write_date"], link=farmer_row["internal_record_id"],
                        creator=p["creator"], approval=follows[0], status=follows[1])
            row.update({k: n[k] for k in ("phone_type", "phone_number", "phone_e164", "is_primary")}, country_code="ET")
            if self.has_column("FarmerPhone", "date_collected"):
                row["date_collected"] = p.get("date_collected")
            out.append(self.checked("FarmerPhone", "phone", p["id"], row))
        self.out.phones.extend(out)
        return out

    def lands(self, fid, farmer_row, rows, follows) -> list:
        out = []
        question, typed_kebele = self.typed_land_kebele.get(fid, (None, None))
        if typed_kebele and all(l["kebele_code"] for l in rows):
            self.issue("dropped", "farmer", fid, f"additional_g2p_info.{question}", None,
                       "typed land kebele, but every land of the farmer has a kebele (or there is no land): left out")
        for l in rows:
            row = _base("land", l["id"], l["create_date"], l["write_date"], link=farmer_row["internal_record_id"],
                        creator=l["creator"], approval=follows[0], status=follows[1])
            size = float(l["total_land_area"]) if l["total_land_area"] is not None else None
            if size is not None and size > LARGE_PARCEL_HA:
                self.issue("check", "land", l["id"], "total_land_area", size, f"over {LARGE_PARCEL_HA} ha: kept as is")
            year = l["year_of_acquisition"]
            kebele = self.geo.pcode("kebele", l["kebele_code"])
            row.update({
                "land_id": l["land_id"], "land_size": size, "unit": "HECTARE", "area_in_hectare": hectares(size, "HECTARE"),
                "land_ownership_type": self.code("land", l["id"], "ownership_type", l["ownership_type"], C.LAND_OWNERSHIP),
                # As Gen2 sets it on every save: whether the land has a certificate file
                "certificate_provided": bool(l["has_certificate"]),
                # Gen1's date as it is where the registry keeps a date; else its year
                "year_of_acquisition": (year if self.is_date_column("Land", "year_of_acquisition") else year.year)
                if isinstance(year, date) else None,
                **{column: l[column] or None for column in C.OPEN_TEXT["Land"]},  # as farmer profile has it
                "remark": l["remark"],
                # As the registry keeps it (derivations._name_kebele): the kebele's name, as Gen1 shows it; its P-code
                # is the land's location (geo_lowest_level_value_id) below
                "land_kebele": self.geo.nodes[kebele]["level_value_mnemonic"] if kebele else None,
            })
            if l["certficate_provided"] and not l["has_certificate"]:
                self.issue("check", "land", l["id"], "certficate_provided", True,
                           "Gen1 ticked certificate provided but has no certificate file: false in Gen2, as Gen2 sets it")
            # NRLAIS, as the Land API service answered Gen1: the answer as open text (reported while the registry has no
            # column for it); Gen1's own valid / invalid and the check's time only where NRLAIS found the land or said it
            # has none: an error, giving up, an ambiguous answer or no check leaves them empty, for Gen2 to check again
            response = _answer(l.get("api_response_status"))
            if response:
                if self.has_column("Land", "nrlais_response"):
                    row["nrlais_response"] = response
                else:
                    self.issue("dropped", "land", l["id"], "api_response_status", response,
                               "NRLAIS response (open text): this registry has no nrlais_response column yet")
            if self.has_column("Land", "nrlais_status"):
                checked = (response or "").lower() in ("found", "not_found") and _answer(l.get("integration_status"))
                row["nrlais_status"] = _answer(l.get("integration_status")) if checked else None
                row["nrlais_checked_at"] = l.get("api_last_attempted_at") if checked else None
            if l["kebele_code"] and not kebele:
                self.issue("dropped", "land", l["id"], "land_kebele", l["kebele_code"],
                           "no P-code in Master Data for this kebele: left empty, the land located at its farmer's location")
            # the kebele typed beside "Other": Gen1 keeps one per farmer, so every land of theirs without a kebele has it
            if typed_kebele and not l["kebele_code"]:
                row["other_land_kebele"] = typed_kebele
            # where the land is: its own kebele, else where its farmer is (as Gen2's land report reads it)
            pcode = kebele or farmer_row["geo_lowest_level_value_id"]
            row.update({"geo_lowest_level_value_id": pcode, "country_code": "ET",
                        "geo_code_hierarchy_json": self.geo.hierarchy(pcode) if kebele
                        else farmer_row["geo_code_hierarchy_json"]})
            row.update(self.shape(l))
            out.append(self.checked("Land", "land", l["id"], row))
        self.out.lands.extend(out)
        return out

    def shape(self, land) -> dict:
        """Odoo keeps [[lat, lon], ...], or on some lands text "lon,lat; lon,lat; ..." (x,y pairs, longitude first:
        read too, decided 10 Dec 2026); the registry a GeoJSON Polygon, [lon, lat], closed."""
        import json
        text = land["polygon_data"]
        if not text:
            return {}
        try:
            points = [[float(lon), float(lat)] for lat, lon in json.loads(text)]
        except (ValueError, TypeError):
            points = _xy_points(text)
            if points is None:
                self.issue("dropped", "land", land["id"], "polygon_data", text[:60],
                           "neither a list of [lat, lon] points nor 'lon,lat; lon,lat' text")
                return {}
            self.issue("check", "land", land["id"], "polygon_data", text[:60], "read from 'lon,lat; lon,lat' text")
        if len(points) < 3:
            self.issue("dropped", "land", land["id"], "polygon_data", len(points), "fewer than 3 points")
            return {}
        if points[0] != points[-1]:
            points.append(points[0])
        return {"shape_type": "POLYGON", "shape_coordinates_json": {"type": "Polygon", "coordinates": [points]}}

    def disease_codes(self, entity, odoo_id, illnesses, lookup, other):
        codes = []
        unknown = []
        for name in (illnesses or "").split(","):
            if not (name := name.strip()):
                continue
            code = lookup(name)
            if code is None:
                unknown.append(name)
            codes.append(code or other)
        if unknown:
            self.issue("check", entity, odoo_id, "illness_type", ", ".join(unknown),
                       f"{ADDED_AS_OTHER} ({other})")
        return list(dict.fromkeys(codes)) or None

    def crops(self, fid, farmer_row, rows, follows):
        """A crop belongs to the farmer, in Gen2 as in farmer profile."""
        for c in rows:
            row = _base("crop", c["id"], c["create_date"], c["write_date"], link=farmer_row["internal_record_id"],
                        creator=c["creator"], approval=follows[0], status=follows[1])
            row.update({
                "commodity": self.code("crop", c["id"], "crop", c["crop"], self.codes.crop),
                "season": self.code("crop", c["id"], "season", c["season"], self.codes.season),
                "planted_date": c["collected_gc"], "planted_date_ec": c["collected_ec"] or _ec(c["collected_gc"]),
                "is_diseased": C.yes_no(c["is_diseased"]),
                "disease_type": self.disease_codes("crop", c["id"], c["illnesses"],
                                                   self.codes.infestation_agent, "AGENT_OTHER"),
            })
            self.out.crops.append(self.checked("Crop", "crop", c["id"], row))

    def livestock(self, fid, farmer_row, rows, follows):
        """The farmer's livestock, one row per farmer profile record."""
        for r in rows:
            row = _base("livestock", r["id"], r["create_date"], r["write_date"], link=farmer_row["internal_record_id"],
                        creator=r["creator"], approval=follows[0], status=follows[1])
            row.update({
                "livestock_type": self.code("livestock", r["id"], "livestock_type", r["livestock_type"],
                                            self.codes.livestock_type),
                "head_count": r["number_of_livestock"],
                "season": self.code("livestock", r["id"], "season", r["season"], self.codes.season),
                "collected_date": r["collected_gc"],
                "collected_date_ec": r["collected_ec"] or _ec(r["collected_gc"]),
                "is_diseased": C.yes_no(r["is_diseased"]),
                "disease_type": self.disease_codes("livestock", r["id"], r["illnesses"],
                                                   self.codes.livestock_disease, "LIVESTOCK_DISEASE_OTHER_DISEASE"),
            })
            self.out.livestock.append(self.checked("Livestock", "livestock", r["id"], row))

    def farm_inputs(self, f, farmer_row, lists, follows):
        """The farmer's answers on inputs, water, machinery, irrigation and finance: one row, made only when
        the farmer answered something. Its id is the farmer's, as farmer profile keeps them on the farmer."""
        fid = f["id"]

        def coded(kind, lookup, field_):
            out = []
            for name in lists.get(kind, []):
                code = self.code("farm_inputs", fid, field_, name, lookup)
                if code and code not in out:
                    out.append(code)
            return out

        water = coded("crop_water", self.codes.water_source, "crop_water_sources")
        livestock_water = coded("livestock_water", self.codes.water_source, "livestock_water_sources")
        machinery = coded("machinery", self.codes.machinery_type, "type_of_machinery")
        finance = coded("finance", self.codes.finance_access_type, "finance_accesses")
        values = {
            "fertilizer_use": C.yes_no(f["do_you_use_fertilizer"]),
            "pesticide_use": C.yes_no(f["do_you_use_pesticide"]),
            "insecticide_use": C.yes_no(f["do_you_use_insecticide"]),
            "improved_seed_use": C.yes_no(f["do_you_use_improved_seed"]),
            "amount_fertilizer_utilized": _float(f["amount_fertilizer_utilized"]),
            "amount_pesticide_utilized": _float(f["amount_pesticide_utilized"]),
            "amount_insecticide_utilized": _float(f["amount_insecticide_utilized"]),
            "amount_improved_seed_utilized": _float(f["amount_improved_seed_utilized"]),
            "water_sources": water or None, "water_source": water[0] if water else None,
            "livestock_water_sources": livestock_water or None,
            "livestock_water_source": livestock_water[0] if livestock_water else None,
            "access_to_machinery": C.yes_no(f["access_to_machinery"]),
            "machinery_types": machinery or None, "machinery_type": machinery[0] if machinery else None,
            "irrigation_type": self.code("farm_inputs", fid, "irrigation_types", f["irrigation_types"],
                                         self.codes.irrigation_method),
            "access_to_finance": C.yes_no(f["has_finance_access"]),
            "finance_access_types": finance or None, "finance_access_type": finance[0] if finance else None,
        }
        if all(v is None for v in values.values()):
            return
        row = _base("farm_inputs", fid, f["create_date"], f["write_date"], link=farmer_row["internal_record_id"],
                    creator=f["creator"], approval=follows[0], status=follows[1])
        row.update(values)
        self.out.farm_inputs.append(self.checked("FarmInputs", "farm_inputs", fid, row))

    def membership_details(self, f, farmer_row, follows):
        """The farmer's answers on cooperative, union and cluster: one row, made only when the farmer answered
        something. Its id is the farmer's, as farmer profile keeps them on the farmer."""
        fid = f["id"]
        names, others = {}, {}
        for which, field_ in (("primary_cooperative", "primary_cooperatives"), ("cooperative_union", "cooperative_unions")):
            column = OTHER_COOPERATIVE_COLUMN[which]
            has_other = self.has_column("MembershipDetails", column)
            names[which], typed_name, left_out = cooperative_answer(f, which, has_other)
            picked_other = bool(f[which]) and str(f[which]).strip().lower() == OTHER_COOPERATIVE[which]
            if has_other:
                others[column] = typed_name
            if picked_other and has_other:
                if not typed_name:
                    self.issue("check", "membership", fid, field_, f[which],
                               f"'Other' chosen and no name typed: kept as the pick, {column} empty")
            elif left_out:  # the report names the field, not what was typed
                self.issue("dropped", "membership", fid, f"additional_g2p_info.{TYPED_COOPERATIVE[which]}", None,
                           "typed name beside a list answer that is not 'Other' (or beside none): left out")
            elif picked_other and not names[which]:
                self.issue("dropped", "membership", fid, field_, f[which], "'Other' chosen and no name typed: left empty")
        commodity = None
        if f["primary_commodity"] not in (None, ""):
            commodity = C.COMMODITY_ALIASES.get(str(f["primary_commodity"]).strip().lower(),
                                                str(f["primary_commodity"]).strip())
        values = {
            "is_primary_cooperative_member": C.yes_no(f["is_member_of_primary_cooperative"]),
            "primary_cooperative_name": self.named(fid, "primary_cooperatives", names["primary_cooperative"],
                                                   "PRIMARY_COOPERATIVE", f["primary_cooperative"]),
            "is_cooperative_union_member": C.yes_no(f["is_member_of_cooperative_union"]),
            "cooperative_union_name": self.named(fid, "cooperative_unions", names["cooperative_union"],
                                                 "COOPERATIVE_UNION", f["cooperative_union"]),
            "is_farmer_cluster_member": C.yes_no(f["is_member_in_farmer_cluster"]),
            "farmer_cluster_role": _answer(f["role_in_farmer_cluster"]),
            "primary_commodity": commodity,
            **others,
        }
        if not _member_answered(f):
            return
        row = _base("membership", fid, f["create_date"], f["write_date"], link=farmer_row["internal_record_id"],
                    creator=f["creator"], approval=follows[0], status=follows[1])
        row.update(values)
        self.out.memberships.append(self.checked("MembershipDetails", "membership", fid, row))

    def named(self, fid, field_, value, attribute, pick):
        """A cooperative's or union's name: the list pick, which is Gen1's code, its name and Master Data's code;
        or the name typed beside 'Other'. Gen2 keeps it as text, so a name Master Data does not list is kept and
        reported. A typed name is not in the list, so it is not reported for that."""
        name = _answer(value)
        known = self.master.codes.get(attribute) if self.master is not None else None
        if name and known and name not in known and name == _answer(pick):
            self.issue("check", "membership", fid, field_, name,
                       f"not in Master Data ({attribute}): kept as the name, which Gen2 holds as text")
        return name
