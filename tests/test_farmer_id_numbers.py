"""A Gen1 Farmer ID as it goes to legacy_farmer_id: pure, no database."""
from farmer_profile import farmer_ids as F


def test_kept_as_it_is_without_spaces_around_it():
    assert F.clean(" FR-12345678\t") == "FR-12345678"
    assert F.clean("fr-0123456789") == "fr-0123456789"
    assert F.clean("  ") is None and F.clean(None) is None
