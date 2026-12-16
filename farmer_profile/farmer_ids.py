"""Gen1 Farmer IDs: kept in Gen2's legacy_farmer_id, as Gen1 has them.

The Gen2 Farmer ID (functional_record_id) is Gen2's to give: the migration queues every farmer
for one at the end of the load (finalize.py), and Gen2's ID worker gives it. A farmer's Gen1
Farmer ID goes to legacy_farmer_id only, a draft's too, spaces around it left out, whatever
its shape: it can be on cards and in other systems.
"""
DIGITS = 10
PREFIX = "FR-"
SPACES = " \t\r\n"  # left out around a Farmer ID


def trimmed_sql(column) -> str:
    """The SQL for a Farmer ID as the load carries it over (clean()), NULL when empty."""
    return f"nullif(btrim({column}, E' \\t\\r\\n'), '')"


def clean(farmer_id) -> str | None:
    """As the load carries it over: as Gen1 has it, without spaces around it."""
    return (farmer_id or "").strip(SPACES) or None
