"""Differential tests use Python integers, with no ordering assumption."""
from concurrent.futures import ThreadPoolExecutor
from itertools import product

import numpy as np
import pytest

from windowjoin import Index

LO, HI = -(2**63), 2**63 - 1


def reference(right, q, direction, exact, policy, tolerance):
    group, time, valid = q
    if not valid:
        return -1
    candidates = []
    for i, (g, t, ok) in enumerate(right):
        delta = int(t) - int(time)
        if not ok or g != group or (not exact and not delta):
            continue
        if direction == "backward" and delta > 0 or direction == "forward" and delta < 0:
            continue
        if tolerance is not None and abs(delta) > tolerance:
            continue
        last = policy == "last" or (policy == "directional" and delta <= 0 and direction != "forward")
        candidates.append((abs(delta), delta > 0, -i if last else i, i))
    return min(candidates)[-1] if candidates else -1


def test_randomized():
    rng = np.random.default_rng(739047)
    choices = np.array([LO, LO + 1, -1003, -1, 0, 1, 1, 4, 10, 255, 256, HI - 1, HI])
    for _ in range(65):
        n = rng.integers(0, 65)
        g = rng.choice([LO, -1, 0, 3, HI], n)
        t = rng.choice(choices, n)
        valid = rng.random(n) > .17
        right = list(zip(g, t, valid))
        idx = Index(np.ma.array(g, mask=~valid), t)
        assert len(idx) == valid.sum()
        assert idx.nbytes <= 24 * n
        left = rng.choice([LO, -1, 0, 3, 4, HI], 24)
        q = rng.choice(choices, 24)
        present = rng.random(24) > .1
        probes = list(zip(left, q, present))
        for d, allow, dupe in product(("backward", "forward", "nearest"), (True, False),
                                      ("first", "last", "directional")):
            tol = [None, 0, 1, 256, HI, HI + 1, 2**64 - 1][rng.integers(7)]
            expected = [reference(right, row, d, allow, dupe, tol) for row in probes]
            got = idx.query(left, np.ma.array(q, mask=~present), direction=d,
                            allow_exact_matches=allow, duplicates=dupe, tolerance=tol)
            np.testing.assert_array_equal(got, expected)


def test_distance_endpoints():
    idx = Index([0], [LO])
    assert idx.query([0], [HI], tolerance=2**64 - 2)[0] == -1
    assert idx.query([0], [HI], tolerance=2**64 - 1)[0] == 0
    assert Index([0, 0], [LO, HI]).query([0], [0], direction="nearest")[0] == 1


def test_sorted_snapshot_and_chunks():
    times = np.array([1, 2, 2, 7, 8], dtype=">i8")
    idx = Index([0] * 5, times, sorted=True)
    times[:] = 0
    g = np.zeros(11, dtype=np.int16)
    t = np.arange(11)[::-1]
    parts = list(idx.chunks(g, t, size=4))
    assert [start for start, _ in parts] == [0, 4, 8]
    assert np.concatenate([x for _, x in parts]).tolist() == [4, 4, 4, 3, 2, 2, 2, 2, 2, 0, -1]
    with pytest.raises(ValueError):
        Index([0, 0], [5, 1], sorted=True)
    with pytest.raises(ValueError):
        list(idx.chunks(g, t, size=0))


def test_units_and_masked():
    d = np.array([4, "NaT", 10], dtype="datetime64[ms]")
    idx = Index([1, 1, 1], d)
    assert idx.unit == "ms"
    assert idx.query([1, 1, 1], d).tolist() == [0, -1, 2]
    with pytest.raises(TypeError):
        idx.query([1], np.array([4], dtype="datetime64[s]"))
    with pytest.raises(TypeError):
        idx.query([1], [4])
    assert Index([], []).query([1], [0]).tolist() == [-1]
    assert Index([1], [1]).query([], []).size == 0


def test_arrow():
    pa = pytest.importorskip("pyarrow")
    import pyarrow.compute as pc
    g = pa.chunked_array([[0, None], [0, 0]])
    t = pa.array([1, 3, None, 8], type=pa.timestamp("us", tz="UTC"))
    idx = Index(g, t)
    assert len(idx) == 2
    rows = idx.query_arrow(g, t)
    assert rows.to_pylist() == [0, None, None, 3]
    assert pc.take(pa.array(list("abcd")), rows).to_pylist() == ["a", None, None, "d"]
    assert [a.tolist() for _, a in idx.chunks(g, t, size=2)] == [[0, -1], [-1, 3]]


def test_validation():
    with pytest.raises(OverflowError):
        Index(np.array([2**63], dtype="uint64"), [0])
    with pytest.raises(ValueError):
        Index([0], [])
    with pytest.raises(ValueError):
        Index([[1]], [1])
    with pytest.raises(TypeError):
        Index([1.2], [1])
    for kwargs in (dict(direction="up"), dict(duplicates="all"), dict(tolerance=-1),
                   dict(tolerance=2**64), dict(allow_exact_matches=2)):
        with pytest.raises((TypeError, ValueError)):
            Index([1], [1]).query([1], [0], **kwargs)


def test_concurrent():
    g = np.arange(5000) % 29
    t = np.arange(5000)
    idx = Index(g, t)
    with ThreadPoolExecutor(6) as pool:
        answers = list(pool.map(lambda _: idx.query(g, t), range(48)))
    for answer in answers:
        np.testing.assert_array_equal(answer, t)


def test_pandas_differential():
    pd = pytest.importorskip("pandas")
    rng = np.random.default_rng(981)
    for _ in range(12):
        g = rng.integers(-4, 5, 300)
        t = rng.integers(-10, 11, len(g))
        r = pd.DataFrame(dict(g=g, t=t, rid=np.arange(len(g)))).sort_values("t", kind="stable")
        l = pd.DataFrame(dict(g=rng.integers(-5, 6, 80), t=np.sort(rng.integers(-15, 16, 80))))
        idx = Index(g, t)
        for d, a in product(("backward", "forward", "nearest"), (False, True)):
            opts = dict(direction=d, allow_exact_matches=a, tolerance=4)
            expected = pd.merge_asof(l, r, on="t", by="g", **opts).rid.fillna(-1)
            np.testing.assert_array_equal(idx.query(l.g, l.t, **opts), expected)

def test_int64_min_vs_nat():
    raw = np.array([LO, 7], dtype=np.int64)
    times = raw.view("datetime64[ms]")
    groups = [1, 1]

    int_idx = Index(groups, raw)
    assert len(int_idx) == 2
    assert int_idx.query(groups, raw).tolist() == [0, 1]

    dt_idx = Index(groups, times)
    assert len(dt_idx) == 1
    assert dt_idx.query(groups, times).tolist() == [-1, 1]

def test_lazy_arrow_batches_preserve_offsets_and_nulls():
    pa = pytest.importorskip("pyarrow")
    idx = Index([2, 1, 1], [10, 3, 8])
    seen = []
    batch = pa.record_batch({"g": [1, None, 2, 1], "t": [3, 8, 9, None]})
    def source():
        yield batch
        seen.append(True)
        yield batch.slice(0, 0)
        yield batch.slice(2)
    result = idx.query_batches(source(), "g", "t", size=3, direction="forward",
                               allow_exact_matches=False, tolerance=5)
    start, first = next(result)
    assert start == 0 and not seen
    assert first.column(2).to_pylist() == [2, None, 0]
    rest = list(result)
    assert [i for i, _ in rest] == [3, 4]
    assert rest[1][1].column(2).to_pylist() == [0, None]
    with pytest.raises(ValueError):
        list(idx.query_batches([batch], "g", "missing"))
    with pytest.raises(ValueError):
        list(idx.query_batches([first], "g", "t"))

def test_enrich_batches_original_payloads():
    pa = pytest.importorskip("pyarrow")
    idx = Index(pa.array([1, None, 1, 2]), [8, 7, 2, 3])
    history = pa.table({"label": pa.chunked_array([["new", "skip"], ["old", None]]),
                        "price": [10, 0, 4, 1]})
    batch = pa.record_batch({"g": [1, 1, 2, 9], "t": [4, 9, 3, 5]}).replace_schema_metadata({b"k": b"v"})
    out = list(idx.enrich_batches([batch], "g", "t", history, ["label", "price"], size=3))
    assert [b.num_rows for b in out] == [3, 1]
    assert out[0].schema.metadata == batch.schema.metadata
    assert pa.Table.from_batches(out)["right_label"].to_pylist() == ["old", "new", None, None]
    assert pa.Table.from_batches(out)["right_price"].to_pylist() == [4, 10, 1, None]
    with pytest.raises(ValueError):
        list(idx.enrich_batches(out, "g", "t", history, ["label"]))
    with pytest.raises(ValueError):
        list(idx.enrich_batches([batch], "g", "t", history.slice(1), ["label"]))
    with pytest.raises(ValueError):
        list(idx.enrich_batches([batch], "g", "t", history, ["label"], size=0))

def test_brackets_have_independent_horizons_and_original_positions():
    idx = Index([1, 1, 1, 1], [10, 3, 10, 20])
    assert idx.bracket([1, 1, 2], [10, 12, 10], before=2, after=7).tolist() == [
        [2, 0], [2, -1], [-1, -1]]
    assert idx.bracket([1], [10], allow_exact_matches=False).tolist() == [[1, 3]]
    assert idx.bracket([1], [10], duplicates="first").tolist() == [[0, 0]]
    assert idx.bracket([], []).shape == (0, 2)
    assert Index([1, 1], [LO, HI]).bracket([1], [0]).tolist() == [[0, 1]]


def test_bracket_arrow():
    pa = pytest.importorskip("pyarrow")
    probe = pa.record_batch({"g": [1, None, 2], "t": [5, 9, 2]})
    idx = Index([1, 1], [10, 3])
    parts = list(idx.bracket_batches([probe, probe.slice(0, 1)], "g", "t", size=2))
    assert [start for start, _ in parts] == [0, 2, 3]
    assert parts[0][1].column(2).to_pylist() == [1, None]
    assert parts[0][1].column(3).to_pylist() == [0, None]
    with pytest.raises(ValueError):
        list(idx.bracket_batches([probe], "g", "t", names=("t", "next")))

def test_interval_index():
    from windowjoin import IntervalIndex
    ends = np.array([25, 7, 20, 99], dtype=np.int64)
    idx = IntervalIndex([1, 1, 1, 2], [20, 0, 10, 0], ends)
    ends[:] = 0
    assert idx.query([1]*8, [-1, 0, 6, 7, 10, 19, 20, 25]).tolist() == [-1,1,1,-1,2,2,0,-1]
    assert idx.query([2, 3], [24,24]).tolist() == [3,-1]
    for starts, stops in [([2,1],[5,3]), ([1,1],[7,9]), ([3,4],[3,5])]:
        with pytest.raises(ValueError):
            IntervalIndex([1,1], starts, stops)
    edge = IntervalIndex([2], [LO], [HI])
    assert edge.query([2,2],[LO,HI]).tolist() == [0,-1]


def test_arrow_interval_missing():
    from windowjoin import IntervalIndex
    pa = pytest.importorskip("pyarrow")
    ticks = lambda a: pa.array(a, type=pa.timestamp("ms", tz="UTC"))
    idx = IntervalIndex([1], ticks([0]), ticks([10]))
    assert idx.query_arrow(pa.array([1,None,1,1]),ticks([0,2,None,10])).to_pylist()==[0,None,None,None]
    with pytest.raises(TypeError):
        idx.query([1],[1])
