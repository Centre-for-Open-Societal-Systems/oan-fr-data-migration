"""Which numbers are Gen1's: pure, no database."""
from farmer_profile import farmer_ids as F


def person(odoo_id, farmer_id=None, unique_id=None, archived=False, is_farmer="yes"):
    return {"odoo_id": odoo_id, "farmer_id": farmer_id, "unique_id": unique_id, "archived": archived,
            "is_farmer": is_farmer}


def test_a_farmer_id_is_fr_and_ten_digits():
    assert F.number_of("FR-0123456789") == "0123456789"
    for wrong in ("FR-123", "FR-012345678901", "0123456789", "FR 0123456789", "fr-0123456789", "", None):
        assert F.number_of(wrong) is None, wrong


def test_a_number_however_it_is_written():
    for written in ("FR-0123456789", "fr-0123456789", "FR 0123456789", "0123456789", " FR-0123456789\t"):
        assert F.digits_of(written) == "0123456789", written
    for other in ("FR-12345678", "FR-012345678901", "FR-01234x6789", "XX-0123456789", "", None):
        assert F.digits_of(other) is None, other


def test_carried_over_as_it_is_without_spaces_around_it():
    assert F.clean(" FR-12345678\t") == "FR-12345678"
    assert F.clean("fr-0123456789") == "fr-0123456789"
    assert F.clean("  ") is None and F.clean(None) is None


def test_a_number_written_otherwise_is_reserved():
    got = F.numbers([person(1, "fr-1000000001"), person(2, "1000000002"), person(3, "FR-12345678")])
    assert got == {"1000000001": {1}, "1000000002": {2}}


def test_only_farmer_ids_are_reserved():
    """A unique_id without a Farmer ID never becomes a Gen2 Farmer ID: a migrated record keeps its Gen2 number.
    An archived farmer's Farmer ID is reserved: they can be restored in Gen1 and loaded."""
    got = F.numbers([person(1, "FR-1000000001", "1000000001"),
                     person(2, None, "1000000002", is_farmer="no"),
                     person(3, None, "1000000003", archived=True),
                     person(4, "FR-1000000004", None),
                     person(5, "FR-1000000005", "1000000005", archived=True)])
    assert got == {"1000000001": {1}, "1000000004": {4}, "1000000005": {5}}


def test_a_farmer_id_is_reserved_not_a_unique_id_that_differs():
    assert F.numbers([person(1, "FR-1000000001", "1000000009")]) == {"1000000001": {1}}


def test_owners_are_read_from_the_farmer_id_and_the_unique_id():
    """To check the Farmer IDs: a number two people have, one of them only as their unique_id."""
    rows = [person(1, "FR-1000000001", "1000000001"), person(2, None, "1000000001", is_farmer="no"),
            person(3, "FR-1000000003", "1000000009")]
    assert F.owners(rows) == {"1000000001": {1, 2}, "1000000003": {3}, "1000000009": {3}}
    assert F.numbers(rows) == {"1000000001": {1}, "1000000003": {3}}


def test_what_is_no_number_is_not_reserved():
    rows = [person(1, "FR-12", "12"), person(2, "FR-ABCDEFGHIJ", "1000000x02")]
    assert F.numbers(rows) == {} and F.owners(rows) == {}


def test_not_configured_without_the_setting(monkeypatch):
    monkeypatch.setenv(F.SETTING, " ")
    assert not F.configured()
    try:
        F.pool_connection()
        raise AssertionError("it should refuse")
    except F.PoolUnavailable as exc:
        assert F.SETTING in str(exc)
