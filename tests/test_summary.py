"""summary.txt: the plain-text summary a run ends with."""
import collections

from farmer_profile import summary

INFO = {"Status": "COMPLETED_WITH_FAILURES", "Run": "run-1", "Duration (s)": 1, "Arguments": "--all"}


def lines(failed):
    data = {"households": {"planned": 2, "failed": len(failed), "remaining": 0}, "counts": {}, "failed": failed,
            "overall": {}, "changed": [], "after_load": {}}
    return summary.migration(INFO, data, [], [], collections.Counter(), [])


def test_a_failed_household_without_an_error_message_is_listed():
    out = lines([{"household_key": "household-1", "farmer_ids": [1], "error_class": "DataError", "error": None},
                 {"household_key": "household-2", "farmer_ids": [2], "error_class": "DataError", "error": " \n"},
                 {"household_key": "household-3", "farmer_ids": [3], "error_class": "DataError",
                  "error": "value too long\nDETAIL: ..."}])
    assert "  household-1 (farmers 1): DataError" in out
    assert "  household-2 (farmers 2): DataError" in out
    assert "  household-3 (farmers 3): DataError: value too long" in out
