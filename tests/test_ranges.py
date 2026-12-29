import numpy as np
import pytest

from windowjoin import RangeIndex


def test_ranges_preserve_duplicates_and_validate_budget():
    idx = RangeIndex([2, 1, 1, 1, 1], [0, 5, 3, 3, 8])
    args = ([1, 2, 3, 1], [3, -1, 0, 5], [8, 1, 10, 5])
    assert idx.range_counts(*args).tolist() == [3, 1, 0, 0]
    with pytest.raises(ValueError):
        idx.ranges(*args, max_matches=3)
    got = idx.ranges(*args, max_matches=4)
    assert [r.tolist() for r in got] == [[2, 3, 1], [0], [], []]
    got[0][0] = 77
    assert idx.ranges(*args)[0][0] == 2
    assert idx.query([1], [4])[0] == 3
    with pytest.raises(ValueError):
        idx.ranges([1], [3], [2])


def test_ranges_units_nulls_and_signed_boundaries():
    idx = RangeIndex([1, 1], np.array([1, 2], dtype="datetime64[ms]"))
    with pytest.raises(TypeError):
        idx.ranges([1], [0], [3])
    starts = np.array([0, 0], dtype="datetime64[ms]")
    ends = np.array(["NaT", 2], dtype="datetime64[ms]")
    assert idx.range_counts([1, 1], starts, ends).tolist() == [0, 1]
    idx = RangeIndex([0, 0], [-(2**63), 2**63-1])
    assert idx.range_counts([0], [-(2**63)], [2**63-1]).tolist() == [1]
    assert idx.ranges([], [], []) == []
