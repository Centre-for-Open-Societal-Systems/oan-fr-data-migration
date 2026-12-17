"""Reads farmer profile records from the Odoo database (read-only).

select_farmers picks the farmers to migrate; units() groups them into the
smallest pieces that can be migrated on their own (a household with all its
members, or a farmer in none); read() returns everything about some farmers as
plain dicts keyed by Odoo id; read_units() does so per unit.
"""
import collections
import hashlib
import json

import psycopg2

# Raised when the fingerprint's contents change, so that older ones are not compared
# (3: the household's address, disabled, archived and kind are read, issue 41; 4: PSUT and the disease lists, #62;
# 5: archived people are read and loaded ARCHIVED, only a yes is a farmer, the status follows the approval state,
# issue 31: every household again; 6: a farmer in no household gets one of their own only when marked household
# head, someone alone who is not a farmer is not migrated, decided 9 Dec 2026; 7: a rejected farmer is a rejected
# submission of the farmer intake form, decided 10 Dec 2026; 8: land shapes in 'lon,lat' text are read;
# 9: the FAN before the UID; 10: no translation of Gen1's words to codes of this branch's own any more)
FINGERPRINT_VERSION = 10

# key: "household-<lowest group id>" or "solo-<partner id>"
Unit = collections.namedtuple("Unit", "key farmers households")

# Odoo keeps a selection's label, in the language of the user who made the change, as the
# tracked value: 'Approved' and every translation of it
APPROVED_LABELS = """
approved AS (
  SELECT 'Approved'::text AS label
  UNION
  SELECT t.value FROM ir_model_fields_selection s
    JOIN ir_model_fields f ON f.id = s.field_id AND f.model = 'res.partner' AND f.name = 'state',
         jsonb_each_text(s.name) t
   WHERE s.value = 'approved')"""
# ... and 'Rejected': who rejected a farmer, and when (a rejected farmer goes to Gen2's intake form, REJECTED)
REJECTED_LABELS = """
rejected AS (
  SELECT 'Rejected'::text AS label
  UNION
  SELECT t.value FROM ir_model_fields_selection s
    JOIN ir_model_fields f ON f.id = s.field_id AND f.model = 'res.partner' AND f.name = 'state',
         jsonb_each_text(s.name) t
   WHERE s.value = 'rejected')"""

# A Gen1 list item's code: the code Master Data has for it (the name when the list has no code column)
def _code(alias):
    return (f"coalesce(to_jsonb({alias})->>'code', to_jsonb({alias})->'name'->>'en_US', "
            f"to_jsonb({alias})->>'name')")


FARMERS = "WITH " + APPROVED_LABELS + "," + REJECTED_LABELS + """
SELECT p.id, p.given_name, p.family_name, p.gf_name_eng, p.first_name_amh, p.family_name_amh, p.gf_name_amh,
       p.gender, p.birthdate, p.birthdate_not_exact, p.age_int, p.martial_status, p.education, p.is_disabled, p.farming_type,
       p.has_personal_phone, p.has_national_id, p.hh_is_household_head, p.is_psnp_user, p.email,
       p.registration_date, p.partner_latitude, p.partner_longitude, p.farmer_id, p.state, p.rejection_reason,
       p.odk_instance_id, {is_duplicated} AS is_duplicated, p.size_of_family, p.number_of_children_in_family,
       p.number_of_males_in_family, p.number_of_females_in_family, p.other_family_member_own_land,
       p.other_farmer_in_hh, p.father_included, p.mother_included, p.create_date, p.write_date,
       p.is_farmer, p.occupation, p.address, p.first_name_other, p.family_name_other, p.gf_name_other,
       p.disabled, p.disabled_reason, p.active, p.additional_g2p_info::text AS additional_g2p_info,
       p.do_you_use_fertilizer, p.do_you_use_pesticide, p.do_you_use_insecticide, p.do_you_use_improved_seed,
       p.amount_fertilizer_utilized, p.amount_pesticide_utilized, p.amount_insecticide_utilized,
       p.amount_improved_seed_utilized, p.access_to_machinery, p.irrigation_types, p.has_finance_access,
       p.is_member_of_primary_cooperative, p.is_member_of_cooperative_union, p.is_member_in_farmer_cluster,
       p.role_in_farmer_cluster, """ + _code("pc") + " AS primary_cooperative, " + _code("cu_") + """ AS cooperative_union,
       """ + _code("pcm") + """ AS primary_commodity,
       e.name AS enumerator_name, e.enumerator_user_id, e.data_collection_date, e.enum_latitude, e.enum_longitude,
       e.enum_altitude, e.enum_accuracy,
       lang.name AS language, src.name AS import_source, p.is_orphan,
       (SELECT array_agg(d.name ORDER BY d.name) FROM (
          SELECT coalesce(to_jsonb(s)->'name'->>'en_US', to_jsonb(s)->>'name') AS name
            FROM g2p_res_partner_source_rel rel JOIN g2p_imported_record_source s ON s.id = rel.source_id
           WHERE rel.partner_id = p.id) d) AS source_dbs,
       r.code AS region_code, r.name AS region_name, z.code AS zone_code, z.name AS zone_name,
       w.code AS woreda_code, w.name AS woreda_name, k.code AS kebele_code, k.name AS kebele_name,
       cu.login AS creator, ap.approved_at, ap.approved_by, rj.rejected_at, rj.rejected_by
  FROM res_partner p
  LEFT JOIN res_users cu ON cu.id = p.create_uid
  -- The latest change of the farmer's state to Approved, from Odoo's field tracking
  LEFT JOIN LATERAL (
       SELECT m.date AS approved_at, u.login AS approved_by
         FROM mail_message m
         JOIN mail_tracking_value v ON v.mail_message_id = m.id
         JOIN ir_model_fields f ON f.id = v.field_id AND f.model = 'res.partner' AND f.name = 'state'
         LEFT JOIN res_users u ON u.id = v.create_uid
        WHERE m.model = 'res.partner' AND m.res_id = p.id AND v.new_value_char IN (SELECT label FROM approved)
        ORDER BY m.date DESC, v.id DESC LIMIT 1) ap ON true
  -- ... and to Rejected
  LEFT JOIN LATERAL (
       SELECT m.date AS rejected_at, u.login AS rejected_by
         FROM mail_message m
         JOIN mail_tracking_value v ON v.mail_message_id = m.id
         JOIN ir_model_fields f ON f.id = v.field_id AND f.model = 'res.partner' AND f.name = 'state'
         LEFT JOIN res_users u ON u.id = v.create_uid
        WHERE m.model = 'res.partner' AND m.res_id = p.id AND v.new_value_char IN (SELECT label FROM rejected)
        ORDER BY m.date DESC, v.id DESC LIMIT 1) rj ON true
  LEFT JOIN g2p_lang lang ON lang.id = p."primary_Language"
  LEFT JOIN g2p_import_source src ON src.id = p.rec_import_source
  LEFT JOIN g2p_enumerator e ON e.id = p.enumerator_id
  LEFT JOIN g2p_region r ON r.id = p.region
  LEFT JOIN g2p_zone z ON z.id = p.zone
  LEFT JOIN g2p_woreda w ON w.id = p.woreda
  LEFT JOIN g2p_kebele k ON k.id = p.kebele
  LEFT JOIN g2p_primary_cooperative pc ON pc.id = p.primary_cooperatives
  LEFT JOIN g2p_cooperative_union cu_ ON cu_.id = p.cooperative_unions
  LEFT JOIN g2p_primary_commodity pcm ON pcm.id = p.primary_commodity
 WHERE p.id = ANY(%s) AND p.is_registrant AND NOT p.is_group
"""


def _is_duplicated(cur) -> str:
    """What FARMERS reads for {is_duplicated}: the column where res_partner has it (production does), else empty (a
    farmer profile without it, such as the dev one). Looked up in the catalogue, so no row is read for it."""
    cur.execute("SELECT 1 FROM pg_attribute WHERE attrelid = to_regclass('res_partner') AND attname = 'is_duplicated' "
                "AND attnum > 0 AND NOT attisdropped")
    return "p.is_duplicated" if cur.fetchone() else "NULL::boolean"


def _rows(cur, sql, params=()):
    cur.execute(sql, params)
    names = [d[0] for d in cur.description]
    return [dict(zip(names, row)) for row in cur.fetchall()]


# Who is a farmer: Gen1's "Are you a farmer?" answered yes, and nothing else (an empty answer is not a yes;
# decided 8 Dec 2026). Anyone else is a household member only (transform.is_farmer). {p} is the res_partner alias.
FARMER = "lower(btrim(coalesce({p}.is_farmer, ''))) = 'yes'"

# The people in scope: registrants that are people. Archived ones too: they are loaded ARCHIVED (decided 8 Dec 2026)
IN_SCOPE = "p.is_registrant AND NOT p.is_group"


# The households to migrate: the ones farmer profile has one head for, the only Head membership, or else the only member
# marked household head (decided 11 Dec 2026). Any other is not migrated, and its people are read as in no household
# ("headless"), so a farmer in it is migrated without one. Add a condition on m to look at some households only.
_HOUSEHOLDS = """
    SELECT m."group" FROM g2p_group_membership m JOIN res_partner p ON p.id = m.individual
     WHERE NOT coalesce(m.is_ended, false) AND m."group" IS NOT NULL AND """ + IN_SCOPE + """{}
     GROUP BY 1
    HAVING """
_ONE_HEAD = """(count(*) FILTER (WHERE EXISTS (
                 SELECT 1 FROM g2p_group_membership_g2p_group_membership_kind_rel rel
                   JOIN g2p_group_membership_kind k ON k.id = rel.g2p_group_membership_kind_id
                  WHERE rel.g2p_group_membership_id = m.id AND lower(k.name) = 'head')) = 1
        OR count(*) FILTER (WHERE lower(btrim(p.hh_is_household_head)) IN ('yes', 'true', '1')) = 1)"""
HEADED = _HOUSEHOLDS + _ONE_HEAD


def headless(conn) -> list[int]:
    """The households with people in scope in them that are not migrated: farmer profile does not have one head for them.
    In one pass over the memberships: NOT IN (HEADED) can be worked out anew for each of them."""
    with conn.cursor() as cur:
        cur.execute(_HOUSEHOLDS.format("") + "NOT " + _ONE_HEAD + " ORDER BY 1")
        return [r[0] for r in cur.fetchall()]


def select_farmers(conn, limit=None, ids=None, complete=False) -> list[int]:
    """Odoo ids of the farmers to migrate: the given ids, or every farmer in
    scope (the first `limit` of them; with complete, only those with a
    household, a land and a crop, to try every part). Ordered by household, so
    a batch carries whole households."""
    with conn.cursor() as cur:
        if ids:
            return sorted(int(i) for i in ids)
        extra = """ AND EXISTS (SELECT 1 FROM g2p_group_membership m WHERE m.individual = p.id)
                    AND EXISTS (SELECT 1 FROM g2p_land_information l WHERE l.partner_id = p.id)
                    AND EXISTS (SELECT 1 FROM g2p_crop_information c WHERE c.partner_id = p.id)""" if complete else ""
        cur.execute("SELECT p.id FROM res_partner p WHERE " + IN_SCOPE + extra
                    + " ORDER BY (SELECT min(m.\"group\") FROM g2p_group_membership m WHERE m.individual = p.id) NULLS LAST, p.id"
                    + (" LIMIT %s" if limit else ""), (limit,) if limit else ())
        return [r[0] for r in cur.fetchall()]


def copies(conn, households: list[int]) -> dict[int, tuple[int, dict[int, int]]]:
    """The households without one head that are a copy of one the migration places: every person in them (in scope,
    now) has a twin there, one for one, with the same given, family and grandfather name, gender, birth date and
    role. Gen1 production's 24764 is 24757 imported twice from ODK, its head lost (17 Dec 2026): its people are in Gen2
    through 24757. household -> (the household it copies, {person: their twin})."""
    if not households:
        return {}
    kinds = lambda m: ("(SELECT string_agg(k.name, ',' ORDER BY k.name) FROM g2p_group_membership_g2p_group_membership_kind_rel r "  # noqa: E731
                       f"JOIN g2p_group_membership_kind k ON k.id = r.g2p_group_membership_kind_id WHERE r.g2p_group_membership_id = {m}.id)")
    with conn.cursor() as cur:
        cur.execute('SELECT m."group", m.individual FROM g2p_group_membership m JOIN res_partner p ON p.id = m.individual '
                    'WHERE m."group" = ANY(%s) AND NOT coalesce(m.is_ended, false) AND ' + IN_SCOPE, (households,))
        people = {}
        for h, pid in cur.fetchall():
            people.setdefault(h, set()).add(pid)
        cur.execute(f"""
            SELECT m."group", m.individual, t."group", t.individual
              FROM g2p_group_membership m JOIN res_partner p ON p.id = m.individual
              JOIN res_partner q ON q.id <> p.id AND q.is_registrant AND NOT q.is_group
               AND q.given_name IS NOT DISTINCT FROM p.given_name AND q.family_name IS NOT DISTINCT FROM p.family_name
               AND q.gf_name_eng IS NOT DISTINCT FROM p.gf_name_eng AND q.gender IS NOT DISTINCT FROM p.gender
               AND q.birthdate IS NOT DISTINCT FROM p.birthdate
              JOIN g2p_group_membership t ON t.individual = q.id AND NOT coalesce(t.is_ended, false)
               AND t."group" IS NOT NULL AND t."group" <> m."group"
             WHERE m."group" = ANY(%s) AND NOT coalesce(m.is_ended, false) AND {IN_SCOPE}
               AND {kinds('m')} IS NOT DISTINCT FROM {kinds('t')}""", (households,))
        twins = {}  # (household, other household) -> {person: [their twins there]}
        for h, pid, other, twin in cur.fetchall():
            twins.setdefault((h, other), {}).setdefault(pid, []).append(twin)
        others = sorted({o for _, o in twins})
        cur.execute(HEADED.format(' AND m."group" = ANY(%s)'), (others,))
        placed = {r[0] for r in cur.fetchall()}
    out = {}
    for (h, other), by_person in sorted(twins.items()):
        if h in out or other not in placed or set(by_person) != people.get(h, set()):
            continue
        pairs, used = {}, set()
        for pid in sorted(by_person, key=lambda p: len(by_person[p])):  # one twin each, the scarce first
            twin = next((t for t in sorted(by_person[pid]) if t not in used), None)
            if twin is None:
                break
            pairs[pid] = twin
            used.add(twin)
        if len(pairs) == len(people[h]):
            out[h] = (other, pairs)
    return out


def read(conn, farmer_ids: list[int]) -> dict:
    with conn.cursor() as cur:
        # The households of these farmers that are migrated, and every member of them
        theirs = '(SELECT "group" FROM g2p_group_membership WHERE individual = ANY(%s))'
        headed = HEADED.format(f' AND m."group" IN {theirs}')
        memberships = _rows(cur, """
            SELECT m.id, m."group" AS household_id, m.individual AS farmer_id, m.start_date, m.status, m.is_ended,
                   (SELECT string_agg(k.name, ',' ORDER BY k.name)
                      FROM g2p_group_membership_g2p_group_membership_kind_rel rel
                      JOIN g2p_group_membership_kind k ON k.id = rel.g2p_group_membership_kind_id
                     WHERE rel.g2p_group_membership_id = m.id) AS kinds
              FROM g2p_group_membership m
             WHERE m."group" IN (""" + headed + """)
               AND NOT coalesce(m.is_ended, false)
             ORDER BY m."group", m.id""", (farmer_ids,))
        no_head = _rows(cur, """
            SELECT m."group" AS household_id, m.individual AS farmer_id
              FROM g2p_group_membership m
             WHERE m.individual = ANY(%s) AND NOT coalesce(m.is_ended, false) AND m."group" IS NOT NULL
               AND m."group" NOT IN (""" + headed + """)
             ORDER BY 1, 2""", (farmer_ids, farmer_ids))
        # the ones that are a copy of a household the migration places: which household, and each person's twin there
        copy = copies(conn, sorted({r["household_id"] for r in no_head}))
        for r in no_head:
            if r["household_id"] in copy:
                other, pairs = copy[r["household_id"]]
                r["copy_of"], r["twin"] = other, pairs.get(r["farmer_id"])
        everyone = sorted(set(farmer_ids) | {m["farmer_id"] for m in memberships})
        # The household (group) itself: its address, whether it is disabled or archived, and its kind
        households = _rows(cur, """
            SELECT p.id, p.name, p.create_date, p.write_date, u.login AS creator,
                   p.address, p.disabled, p.disabled_reason, p.active, k.name AS kind
              FROM res_partner p LEFT JOIN res_users u ON u.id = p.create_uid
              LEFT JOIN g2p_group_kind k ON k.id = p.kind
             WHERE p.id = ANY(%s)""", (sorted({m["household_id"] for m in memberships}),))
        farmers = _rows(cur, FARMERS.replace("{is_duplicated}", _is_duplicated(cur)), (everyone,))
        ids = _rows(cur, """
            SELECT r.partner_id, t.name AS id_type, r.value, r.status, r.description, r.expiry_date, r.fayda_processed,
                   r.fayda_response_status
              FROM g2p_reg_id r JOIN g2p_id_type t ON t.id = r.id_type
             WHERE r.partner_id = ANY(%s) ORDER BY r.id""", (everyone,))
        incomes = _rows(cur, """
            SELECT rel.res_partner_id AS partner_id, i.name
              FROM g2p_hh_income_res_partner_rel rel JOIN g2p_hh_income i ON i.id = rel.g2p_hh_income_id
             WHERE rel.res_partner_id = ANY(%s)""", (everyone,))
        phones = _rows(cur, """
            SELECT n.id, n.partner_id, n.phone_no, n.phone_type, n.disabled, n.date_collected, n.create_date, n.write_date,
                   u.login AS creator
              FROM g2p_phone_number n LEFT JOIN res_users u ON u.id = n.create_uid
             WHERE n.partner_id = ANY(%s) ORDER BY n.partner_id, n.id""", (everyone,))
        lands = _rows(cur, """
            SELECT l.id, l.partner_id, l.land_id, l.ownership_type, l.total_land_area, l.certficate_provided,
                   l.land_certificate IS NOT NULL AS has_certificate,
                   l.year_of_acquisition, l.polygon_data, l.current_land_use, l.soil_fertility,
                   l.means_of_acquisition, l.remark, l.create_date, l.write_date, k.code AS kebele_code,
                   l.integration_status, l.api_response_status, l.api_last_attempted_at,
                   u.login AS creator
              FROM g2p_land_information l LEFT JOIN g2p_kebele k ON k.id = l.land_kebele
              LEFT JOIN res_users u ON u.id = l.create_uid
             WHERE l.partner_id = ANY(%s) ORDER BY l.partner_id, l.id""", (everyone,))
        crops = _rows(cur, """
            SELECT c.id, c.partner_id, g.name AS crop, s.name AS season, c.collected_gc, c.collected_ec,
                   c.is_diseased, c.create_date, c.write_date, u.login AS creator,
                   (SELECT string_agg(t.name, ',' ORDER BY t.name)
                      FROM g2p_crop_information_g2p_illness_type_rel rel
                      JOIN g2p_illness_type t ON t.id = rel.g2p_illness_type_id
                     WHERE rel.g2p_crop_information_id = c.id) AS illnesses
              FROM g2p_crop_information c
              LEFT JOIN g2p_crop g ON g.id = c.crop
              LEFT JOIN g2p_season s ON s.id = c.season
              LEFT JOIN res_users u ON u.id = c.create_uid
             WHERE c.partner_id = ANY(%s) ORDER BY c.partner_id, c.id""", (everyone,))
        livestock = _rows(cur, """
            SELECT l.id, l.partner_id, t.name AS livestock_type, l.number_of_livestock, s.name AS season,
                   l.collected_gc, l.collected_ec, l.is_diseased, l.create_date, l.write_date, u.login AS creator,
                   (SELECT string_agg(i.name, ',' ORDER BY i.name)
                      FROM g2p_illness_type_g2p_livestock_information_rel rel
                      JOIN g2p_illness_type i ON i.id = rel.g2p_illness_type_id
                     WHERE rel.g2p_livestock_information_id = l.id) AS illnesses
              FROM g2p_livestock_information l
              LEFT JOIN g2p_livestock_type t ON t.id = l.livestock_type
              LEFT JOIN g2p_season s ON s.id = l.season
              LEFT JOIN res_users u ON u.id = l.create_uid
             WHERE l.partner_id = ANY(%s) ORDER BY l.partner_id, l.id""", (everyone,))
        # The farm inputs' many-valued answers: the crops' and the livestock's water sources, the
        # machinery and the finance used
        inputs = _rows(cur, """
            SELECT r.crop_water_source_rel AS partner_id, 'crop_water' AS kind, w.name
              FROM crop_water r JOIN g2p_water_source w ON w.id = r.g2p_water_source_id
             WHERE r.crop_water_source_rel = ANY(%(p)s)
            UNION ALL
            SELECT r.livestock_water_source_rel, 'livestock_water', w.name
              FROM livestock_water r JOIN g2p_water_source w ON w.id = r.g2p_water_source_id
             WHERE r.livestock_water_source_rel = ANY(%(p)s)
            UNION ALL
            SELECT r.res_partner_id, 'machinery', m.name
              FROM g2p_machinery_res_partner_rel r JOIN g2p_machinery m ON m.id = r.g2p_machinery_id
             WHERE r.res_partner_id = ANY(%(p)s)
            UNION ALL
            SELECT r.res_partner_id, 'finance', a.name
              FROM g2p_finance_access_res_partner_rel r JOIN g2p_finance_access a ON a.id = r.g2p_finance_access_id
             WHERE r.res_partner_id = ANY(%(p)s)
             ORDER BY 1, 2, 3""", {"p": everyone})
    return {"farmers": farmers, "households": households, "memberships": memberships, "ids": ids,
            "incomes": incomes, "phones": phones, "lands": lands, "crops": crops, "livestock": livestock,
            "inputs": inputs, "headless": no_head}


# -- units --------------------------------------------------------------------------------

def database_uuid(conn) -> str | None:
    """Odoo's own id of this database, None when it has none."""
    with conn.cursor() as cur:
        cur.execute("SELECT to_regclass('ir_config_parameter')")
        if cur.fetchone()[0] is None:
            return None
        cur.execute("SELECT value FROM ir_config_parameter WHERE key = 'database.uuid'")
        row = cur.fetchone()
        return row[0] if row else None


def units(conn, farmer_ids: list[int]) -> tuple[list[Unit], list[int]]:
    """The units these farmers belong to, each whole, and the ids that are no
    person in scope (IN_SCOPE). Households that share a member are one unit: the member's
    records depend on both. Archived people are in their units: they are loaded ARCHIVED."""
    with conn.cursor() as cur:
        cur.execute("SELECT id FROM res_partner p WHERE id = ANY(%s) AND " + IN_SCOPE, (farmer_ids,))
        people = {r[0] for r in cur.fetchall()}
        cur.execute("""
            SELECT m."group", m.individual FROM g2p_group_membership m JOIN res_partner p ON p.id = m.individual
             WHERE NOT coalesce(m.is_ended, false) AND """ + IN_SCOPE + """ AND m."group" IN (""" + HEADED.format("") + """)
             ORDER BY 1, 2""")
        parent, members, groups_of = {}, collections.defaultdict(list), collections.defaultdict(list)

        def root(g):
            while parent[g] != g:
                parent[g] = parent[parent[g]]
                g = parent[g]
            return g

        for group, person in cur.fetchall():
            parent.setdefault(group, group)
            members[group].append(person)
            groups_of[person].append(group)
    for groups in groups_of.values():
        for other in groups[1:]:
            a, b = root(groups[0]), root(other)
            parent[max(a, b)] = min(a, b)  # the root is the lowest group id
    together = collections.defaultdict(list)
    for group in parent:
        together[root(group)].append(group)

    out, done, solo = [], set(), []
    for fid in farmer_ids:
        if fid not in people:
            continue
        if fid not in groups_of:
            solo.append(fid)
            continue
        top = root(groups_of[fid][0])
        if top not in done:
            done.add(top)
            households = tuple(sorted(together[top]))
            out.append(Unit(f"household-{top}", tuple(sorted({p for g in households for p in members[g]})), households))
    out.sort(key=lambda u: u.households[0])
    out += [Unit(f"solo-{fid}", (fid,), ()) for fid in dict.fromkeys(solo)]
    return out, [f for f in farmer_ids if f not in people]


def batches(all_units: list[Unit], size: int) -> list[list[Unit]]:
    """Whole units, about `size` farmers per batch (a larger unit is a batch of its own)."""
    out, current, n = [], [], 0
    for unit in all_units:
        if current and n + len(unit.farmers) > size:
            out.append(current)
            current, n = [], 0
        current.append(unit)
        n += len(unit.farmers)
    return out + [current] if current else out


class SourceChanged(Exception):
    """Farmer profile's households changed between planning the run and reading them."""


def split(data: dict, some_units: list[Unit]) -> dict:
    """read()'s result per unit: key -> the same dict, holding that unit's rows only."""
    out = {u.key: {part: [] for part in data} for u in some_units}
    of_farmer = {f: u.key for u in some_units for f in u.farmers}
    of_household = {h: u.key for u in some_units for h in u.households}
    for row in data["farmers"]:
        if row["id"] in of_farmer:
            out[of_farmer[row["id"]]]["farmers"].append(row)
    for part, owner in (("households", "id"), ("memberships", "household_id")):
        for row in data[part]:
            if row[owner] in of_household:
                out[of_household[row[owner]]][part].append(row)
    for part in ("ids", "incomes", "phones", "lands", "crops", "livestock", "inputs"):
        for row in data[part]:
            if row["partner_id"] in of_farmer:
                out[of_farmer[row["partner_id"]]][part].append(row)
    for row in data["headless"]:
        if row["farmer_id"] in of_farmer:
            out[of_farmer[row["farmer_id"]]]["headless"].append(row)
    return out


def merge(parts: list[dict]) -> dict:
    """The opposite of split."""
    keys = ("farmers", "households", "memberships", "ids", "incomes", "phones", "lands", "crops", "livestock", "inputs",
            "headless")
    return {k: [row for p in parts for row in p[k]] for k in keys}


def _check_unit(unit: Unit, data: dict, everything: dict):
    """The unit as read must be the unit as planned."""
    mine = {f["id"] for f in data["farmers"]}
    households = {m["household_id"] for m in everything["memberships"] if m["farmer_id"] in mine}
    if mine != set(unit.farmers) or households != set(unit.households):
        raise SourceChanged("farmer profile changed while the migration was running: rerun to migrate it")


def read_units(conn, some_units: list[Unit]) -> list[tuple]:
    """(unit, its data, None) or (unit, None, the error) for each unit. One value the
    driver cannot read (e.g. a date in the year 20023) fails its unit only. A
    lost connection or a missing table is raised: it is nobody's record."""
    def one(group):
        data = read(conn, sorted({f for u in group for f in u.farmers}))
        per_unit, out = split(data, group), []
        for u in group:
            try:
                _check_unit(u, per_unit[u.key], data)
                out.append((u, per_unit[u.key], None))
            except SourceChanged as exc:
                out.append((u, None, exc))
        return out

    try:
        return one(some_units)
    except (psycopg2.DataError, ValueError, OverflowError) as exc:
        conn.rollback()
        if len(some_units) == 1:
            return [(some_units[0], None, exc)]
        middle = len(some_units) // 2
        return read_units(conn, some_units[:middle]) + read_units(conn, some_units[middle:])


# -- fingerprints: has a unit changed since it was migrated? ------------------------------
# Only what the migration uses counts. Left out: Odoo's own dates, the age Odoo
# recomputes from the birth date, and a location's name when it has a code
# (renaming a region is not a change to every farmer in it).
_NOT_COUNTED = {"create_date", "write_date", "start_date", "status", "is_ended"}


_COUNTED_WHEN_SET = ("is_duplicated", "is_orphan", "source_dbs", "expiry_date", "fayda_processed",
                     "fayda_response_status", "date_collected", "description")


def fingerprint(data: dict) -> dict:
    """part -> a hash of its rows, e.g. {"farmers": "9f..", "phones": "07.."}."""
    out = {}
    for part, rows in data.items():
        if part == "headless":  # not migrated: no value of it is in Gen2
            continue
        lines = []
        for row in rows:
            kept = {k: v for k, v in row.items() if k not in _NOT_COUNTED}
            # is_duplicated counts only when set: a record loaded before the flag was read has it empty in Gen2,
            # and one without a flag is not a change (so the flagged ones are written again, the others are not)
            # ... and so do the fields read since then
            for field in _COUNTED_WHEN_SET:
                if kept.get(field) is None:
                    kept.pop(field, None)
            if part == "ids" and row.get("status"):  # the Fayda ID's status; a membership's does not count
                kept["status"] = row["status"]
            if part == "households":
                kept.pop("name", None)
            if part == "farmers":
                if kept.get("birthdate"):
                    kept.pop("age_int", None)
                for level in ("region", "zone", "woreda", "kebele"):
                    if kept.get(f"{level}_code"):
                        kept.pop(f"{level}_name", None)
            lines.append(json.dumps(kept, sort_keys=True, ensure_ascii=True, default=str))
        out[part] = hashlib.sha256("\n".join(sorted(lines)).encode()).hexdigest()[:16]
    # The Gen1 row ids written as legacy_id. A fingerprint kept before the field was written has no such part, so
    # the records that are in differ from it, and the next run writes it onto them (no version bump: that would
    # leave them "not comparable", untouched).
    ids = sorted(f"{part}:{row['id']}" for part in ("farmers", "households") for row in data.get(part, ()))
    out["legacy_id"] = hashlib.sha256("\n".join(ids).encode()).hexdigest()[:16]
    return out


def changed_parts(before: dict, now: dict) -> list[str]:
    return sorted(k for k in {*before, *now} if before.get(k) != now.get(k))
