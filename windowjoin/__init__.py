"""Immutable grouped as-of lookups. All indexing and matching run in Blood."""
import ctypes as C
import operator
from pathlib import Path
import sys
from time import perf_counter_ns

import numpy as np

__all__ = ["Index", "IntervalIndex", "RangeIndex"]
__version__ = "0.6.0"
_EXT = {"win32": ".dll", "darwin": ".dylib"}.get(sys.platform, ".so")
_lib = C.CDLL(str(Path(__file__).with_name("_windowjoin" + _EXT)))
_slice = [C.c_void_p, C.c_size_t]
_lib.wj_order.argtypes = _slice * 3 + [C.c_uint32] + _slice * 2
_lib.wj_order.restype = C.c_int64
_lib.wj_gather.argtypes = _slice * 5
_lib.wj_gather.restype = C.c_int32
_lib.wj_query.argtypes = _slice * 6 + [C.c_uint32] * 3 + [C.c_uint64] + _slice
_lib.wj_query.restype = C.c_int32
_lib.wj_ranges.argtypes = _slice * 7
_lib.wj_ranges.restype = C.c_int32
_lib.wj_packed_size.argtypes = [C.c_uint64]
_lib.wj_packed_size.restype = C.c_uint64
_lib.wj_extended_size.argtypes = [C.c_uint64]
_lib.wj_extended_size.restype = C.c_uint64
_lib.wj_strategy.argtypes = _slice
_lib.wj_strategy.restype = C.c_int32
_lib.wj_pack.argtypes = _slice * 3
_lib.wj_pack.restype = C.c_int32
_lib.wj_probe.argtypes = _slice * 4 + [C.c_uint32] * 3 + [C.c_uint64] + _slice
_lib.wj_probe.restype = C.c_int32
_ALL = np.empty(0, dtype=np.uint8)
_MAX = (1 << 64) - 1


def _buffers(*arrays):
    return tuple(v for a in arrays for v in (a.ctypes.data, a.size))


def _check(result):
    if result == -2:
        raise ValueError("expected ascending (group, timestamp) order")
    if result <= 0:
        raise RuntimeError(f"Blood call failed (status {result}, trap {_lib.blood_last_trap_code()})")
    return result


def _column(x, timestamp):
    valid = None
    unit = None
    if type(x).__module__.startswith("pyarrow."):
        import pyarrow as pa
        if isinstance(x, pa.ChunkedArray):
            x = x.chunk(0) if x.num_chunks == 1 else x.combine_chunks()
        if timestamp and pa.types.is_timestamp(x.type):
            unit = x.type.unit
            x = x.cast(pa.int64())
        if not pa.types.is_integer(x.type):
            raise TypeError("expected an Arrow integer or timestamp column")
        if x.null_count:
            valid = x.is_valid().to_numpy(zero_copy_only=False)
            x = x.fill_null(0)
        x = x.to_numpy(zero_copy_only=False)
    if np.ma.isMaskedArray(x):
        valid = ~np.ma.getmaskarray(x)
        x = x.data
    a = np.asarray(x)
    if a.ndim != 1:
        raise ValueError("each column must be one-dimensional")
    if timestamp and a.dtype.kind == "M":
        unit, step = np.datetime_data(a.dtype)
        if step != 1 or unit not in ("s", "ms", "us", "ns"):
            raise TypeError("use datetime64[s], [ms], [us] or [ns]")
        missing = np.isnat(a)
        if missing.any():
            valid = ~missing if valid is None else valid & ~missing
        a = a.astype("=M8[" + unit + "]", copy=False).view(np.int64)
    if a.size and a.dtype.kind not in "iu":
        raise TypeError("expected integer codes or ticks, use a masked array for nulls")
    if a.dtype.kind == "u" and a.size and a.max() > np.uint64(2**63 - 1):
        raise OverflowError("value exceeds signed int64")
    return np.require(a, dtype=np.int64, requirements=["C", "A"]), valid, unit


def _columns(groups, times):
    g, gv, _ = _column(groups, False)
    t, tv, unit = _column(times, True)
    if len(g) != len(t):
        raise ValueError("groups and times must have equal lengths")
    valid = gv if tv is None else tv if gv is None else gv & tv
    return g, t, _ALL if valid is None else np.ascontiguousarray(valid, dtype=np.uint8), unit


def _boolean(value):
    if not isinstance(value, (bool, np.bool_)):
        raise TypeError("expected a boolean flag")
    return int(value)


class Index:
    """Own a snapshot of integer groups and timestamps. Null rows are skipped.

    Set sorted=True to require ascending (group, time) input. By default the
    native builder detects ordering and sorts only the necessary columns.
    """
    __slots__ = ("_data", "_unit", "_order_ns", "_size")
    _allow_packed = True

    def __init__(self, groups, times, *, sorted=False):
        g, t, mask, self._unit = _columns(groups, times)
        self._size = g.size
        verify = _boolean(sorted)
        if self._allow_packed and not verify and not mask.size:
            for words in (_lib.wj_packed_size(g.size), _lib.wj_extended_size(g.size)):
                if not words:
                    break
                # Keep unused page slots deterministic if the object is serialized.
                data = np.zeros(words, dtype=np.int64)
                if _check(_lib.wj_pack(*_buffers(g, t, data))) == 2:
                    data.flags.writeable = False
                    self._data = (data,)
                    self._order_ns = 0
                    return
                del data
        keys = np.empty_like(g)
        ids = np.empty_like(g)
        start = perf_counter_ns()
        n = _check(_lib.wj_order(*_buffers(g, t, mask), verify, *_buffers(keys, ids))) - 1
        self._order_ns = perf_counter_ns() - start
        ticks = np.empty(n, dtype=np.int64)
        keys, ids = keys[:n], ids[:n]
        _check(_lib.wj_gather(*_buffers(g, t, ids, keys, ticks)))
        self._data = keys, ticks, ids
        for a in self._data:
            a.flags.writeable = False

    def __len__(self):
        return self._size if len(self._data) == 1 else self._data[0].size

    @property
    def layout(self):
        """Storage layout selected at construction, 'packed' or 'columns'."""
        return "packed" if len(self._data) == 1 else "columns"

    @property
    def strategy(self):
        """Native storage path used for this snapshot."""
        if self.layout == "columns":
            return "columns"
        kind = _check(_lib.wj_strategy(*_buffers(*self._data)))
        return ("pages", "extended", "schedule", "rounds", "stream")[kind - 1]

    @property
    def unit(self):
        """Timestamp unit, or None for integer ticks."""
        return self._unit

    @property
    def nbytes(self):
        """Bytes retained by native columns, excluding array headers."""
        if len(self._data) == 1:
            return self._data[0].nbytes
        return 16 * self._size + 8 * len(self)

    @property
    def order_ns(self):
        """Separate ordering time in nanoseconds. Zero for a fused build."""
        return self._order_ns

    def query(self, groups, times, *, direction="backward", allow_exact_matches=True,
              duplicates="directional", tolerance=None):
        """Return int64 original row positions, with -1 for every miss.

        Directions are backward, forward and nearest. Tolerance is inclusive
        in the original tick unit. Duplicates can be directional, first or last.
        """
        d = ("backward", "forward", "nearest").index(direction)
        dup = ("directional", "first", "last").index(duplicates)
        exact = _boolean(allow_exact_matches)
        limit = _MAX if tolerance is None else operator.index(tolerance)
        if isinstance(tolerance, (bool, np.bool_)) or not 0 <= limit <= _MAX:
            raise ValueError("tolerance must be an unsigned 64-bit tick count")
        g, t, valid, unit = _columns(groups, times)
        if unit != self._unit:
            raise TypeError(f"expected timestamp unit {self._unit!r}, got {unit!r}")
        out = np.empty_like(g)
        run = _lib.wj_probe if len(self._data) == 1 else _lib.wj_query
        _check(run(*_buffers(*self._data, g, t, valid), d, exact, dup, limit, *_buffers(out)))
        return out

    def bracket(self, groups, times, *, before=None, after=None,
                allow_exact_matches=True, duplicates="directional"):
        """Return adjacent history positions with independent time limits."""
        prior = self.query(groups, times, direction="backward", tolerance=before,
                           duplicates=duplicates, allow_exact_matches=allow_exact_matches)
        following = self.query(groups, times, direction="forward", tolerance=after,
                               duplicates=duplicates, allow_exact_matches=allow_exact_matches)
        return np.column_stack((prior, following))

    def bracket_batches(self, batches, group, timestamp, *, size=65536,
                        names=("previous", "following"), **policy):
        """Append two nullable int64 positions to bounded Arrow probe batches."""
        import pyarrow as pa
        size = operator.index(size)
        if (size < 1 or not isinstance(names, (tuple, list)) or len(names) != 2
                or not all(isinstance(k, str) and k for k in (group, timestamp, *names))
                or len(set((group, timestamp, *names))) != 4):
            raise ValueError("expected a positive size and four distinct names")
        offset = 0
        for batch in batches:
            if not isinstance(batch, pa.RecordBatch):
                raise TypeError("expected Arrow record batches")
            fields = batch.schema.names
            if (fields.count(group) != 1 or fields.count(timestamp) != 1
                    or any(name in fields for name in names)):
                raise ValueError("missing, conflicting or ambiguous columns")
            for start in range(0, batch.num_rows, size):
                piece = batch.slice(start, size)
                pairs = self.bracket(piece.column(fields.index(group)),
                                     piece.column(fields.index(timestamp)), **policy)
                for i, name in enumerate(names):
                    values = np.ascontiguousarray(pairs[:, i])
                    piece = piece.append_column(name, pa.array(values, mask=values < 0))
                yield offset + start, piece
            offset += batch.num_rows

    def query_arrow(self, groups, times, **options):
        """Return nullable Arrow int64 positions suitable for Arrow take."""
        import pyarrow as pa
        rows = self.query(groups, times, **options)
        return pa.array(rows, mask=rows < 0)

    def query_batches(self, batches, group, timestamp, *, size=65536,
                      output="right_index", **options):
        """Yield (absolute offset, RecordBatch) with nullable original history positions."""
        import pyarrow as pa
        size = operator.index(size)
        if size < 1 or not all(isinstance(key, str) and key for key in (group, timestamp, output)):
            raise ValueError("expected a positive size and nonempty column names")
        if len({group, timestamp, output}) != 3:
            raise ValueError("group, timestamp and output must be distinct")
        offset = 0
        for batch in batches:
            if not isinstance(batch, pa.RecordBatch):
                raise TypeError("expected an iterable of Arrow RecordBatch instances")
            names = batch.schema.names
            if names.count(group) != 1 or names.count(timestamp) != 1 or output in names:
                raise ValueError("missing, ambiguous or conflicting Arrow field")
            for first in range(0, batch.num_rows, size):
                piece = batch.slice(first, size)
                positions = self.query_arrow(piece.column(names.index(group)),
                                             piece.column(names.index(timestamp)), **options)
                yield offset + first, piece.append_column(output, positions)
            offset += batch.num_rows

    def enrich_batches(self, batches, group, timestamp, history, columns, *,
                       prefix="right_", size=65536, **options):
        """Append selected payloads from the original, unsorted history to each probe."""
        import pyarrow as pa
        import pyarrow.compute as pc
        if not isinstance(history, (pa.Table, pa.RecordBatch)) or history.num_rows != self._size:
            raise ValueError("history must contain every original row in original order")
        if (not isinstance(columns, (list, tuple)) or not columns or not isinstance(prefix, str)
                or not all(isinstance(k, str) and k for k in columns)
                or len(set(columns)) != len(columns)):
            raise ValueError("expected distinct history columns and a string prefix")
        size = operator.index(size)
        if size < 1 or not isinstance(group, str) or not isinstance(timestamp, str) or group == timestamp:
            raise ValueError("expected a positive size and distinct probe field names")
        sources = []
        for key in columns:
            matches = history.schema.get_all_field_indices(key)
            if len(matches) != 1:
                raise ValueError(f"missing or ambiguous history column: {key}")
            sources.append((prefix + key, history.column(matches[0])))
        for batch in batches:
            if not isinstance(batch, pa.RecordBatch):
                raise TypeError("expected Arrow record batches")
            if any(batch.schema.names.count(key) != 1 for key in (group, timestamp)):
                raise ValueError("missing or ambiguous probe field")
            if any(name in batch.schema.names for name, _ in sources):
                raise ValueError("output column already exists")
            for start in range(0, batch.num_rows, size):
                piece = batch.slice(start, size)
                positions = self.query_arrow(piece.column(piece.schema.names.index(group)),
                                             piece.column(piece.schema.names.index(timestamp)), **options)
                for name, values in sources:
                    data = pc.take(values, positions)
                    if isinstance(data, pa.ChunkedArray):
                        data = data.combine_chunks()
                    piece = piece.append_column(name, data)
                yield piece

    def chunks(self, groups, times, *, size=65536, **options):
        """Yield (start, positions) blocks. Only the current slices are converted."""
        size = operator.index(size)
        if size < 1 or len(groups) != len(times):
            raise ValueError("positive size and equally long columns required")
        for start in range(0, len(groups), size):
            end = start + size
            yield start, self.query(groups[start:end], times[start:end], **options)

class IntervalIndex:
    """Locate each observation in nonoverlapping [start, end) intervals per group."""

    __slots__ = ("_index", "_ends")

    def __init__(self, groups, starts, ends):
        g, start, valid, unit = _columns(groups, starts)
        end, end_valid, end_unit = _column(ends, True)
        if end_unit != unit:
            raise TypeError("start and end timestamp units must match")
        if len(g) != len(end):
            raise ValueError("one end per start required")
        if ((valid.size and not valid.all()) or (end_valid is not None and not end_valid.all())
                or np.any(start >= end)):
            raise ValueError("history needs complete, positive-length intervals")
        # Ask the same native index for the next strictly later start in each group.
        self._index = Index(groups, starts)
        own = self._index.query(groups, starts, duplicates="first")
        if not np.array_equal(own, np.arange(len(g))):
            raise ValueError("duplicate start in a group")
        following = self._index.query(groups, starts, direction="forward", allow_exact_matches=False)
        hit = following >= 0
        if np.any(end[hit] > start[following[hit]]):
            raise ValueError("overlapping intervals in a group")
        self._ends = end.copy()
        self._ends.flags.writeable = False

    def query(self, groups, times):
        """Return original row positions, using -1 for gaps or missing probes."""
        positions = self._index.query(groups, times)
        ticks, _, _ = _column(times, True)
        hits = np.flatnonzero(positions >= 0)
        expired = ticks[hits] >= self._ends[positions[hits]]
        positions[hits[expired]] = -1
        return positions

    def query_arrow(self, groups, times):
        import pyarrow as pa
        positions = self.query(groups, times)
        return pa.array(positions, mask=positions < 0)

class RangeIndex(Index):
    """Index all matches in grouped half-open windows using sorted columns."""

    __slots__ = ()
    _allow_packed = False

    def _bounds(self, groups, starts, ends):
        g, lo, valid, unit = _columns(groups, starts)
        hi, present, end_unit = _column(ends, True)
        if unit != self._unit or end_unit != unit:
            raise TypeError("Window timestamps must use the history unit")
        if len(hi) != len(g):
            raise ValueError("Window columns need equal lengths")
        if present is not None:
            valid = np.ascontiguousarray(valid & present if valid.size else present, dtype=np.uint8)
        keys, ticks, _ = self._data
        pairs = np.empty(2*len(g), dtype=np.int64)
        if _lib.wj_ranges(*_buffers(keys, ticks, g, lo, hi, valid, pairs)) != 1:
            raise ValueError("Window end must be at least start")
        return pairs.reshape(-1, 2)

    def range_counts(self, groups, starts, ends):
        """Count every match without expanding row IDs."""
        bounds = self._bounds(groups, starts, ends)
        return bounds[:, 1] - bounds[:, 0]

    def ranges(self, groups, starts, ends, *, max_matches=1_000_000):
        """Return a list of independent original row ID arrays, one per window."""
        limit = operator.index(max_matches)
        if isinstance(max_matches, (bool, np.bool_)) or not 0 <= limit <= 10_000_000:
            raise ValueError("Invalid match budget")
        bounds = self._bounds(groups, starts, ends)
        if sum(int(end)-int(start) for start, end in bounds) > limit:
            raise ValueError("Exceeded max_matches")
        ids = self._data[2]
        return [ids[start:end].copy() for start, end in bounds]
