# Windowjoin 0.6.0 API

## Prepare a snapshot

```python
import numpy as np
from windowjoin import Index

group = np.array([7, 3, 7, 7, 7])
ticks = np.array([40, 9, 10, 20, 20])
values = np.array(["d", "x", "a", "b", "c"])
index = Index(group, ticks)
rows = index.query([7, 7, 3, 8], [20, 30, 5, 100], direction="nearest")
assert rows.tolist() == [4, 4, 1, -1]
print(values[rows[rows >= 0]])  # c, c, x

# One payload value per probe, keeping misses as a placeholder:
def gather(values, rows):
    result = np.full(len(rows), None, dtype=object)
    matched = rows >= 0
    result[matched] = values[rows[matched]]
    return result

assert gather(values, rows).tolist() == ["c", "c", "x", None]
misses = index.query([99, 99], [10, 20])
assert gather(values, misses).tolist() == [None, None]
```

**Always mask misses before NumPy indexing.** NumPy interprets `-1` as the last row.
Returned positions are zero-based offsets into the original right input,
including rows skipped for nulls. Map positions to custom IDs by gathering
from a parallel array. Results are in probe order.

`Index(groups, times, *, sorted=False)` takes equal-length, one-dimensional
columns. Groups are signed integer codes. Use the same dictionary for both
sides of categorical or string data. Unsigned columns must fit in int64.
For a single time series pass a vector of zero group codes. Inputs can be
strided and need not share a dtype. The index retains its own copy and never
reads the source arrays again. Construct a new index to publish a changed
snapshot. Keep the payload and IDs consistent with that snapshot.

- Default construction detects lexicographic and chronological order, including
  when input is empty. Global time order allows the builder to skip time sorting.
- `sorted=True` verifies nondecreasing **(group, timestamp)** order on valid
  rows and raises `ValueError` on the first invalid ordering detected by the scan.
  Globally time-sorted, interleaved groups should use the default.
- `len(index)` counts valid rows. `index.nbytes` reports retained column buffers.
  `index.layout` reports `"packed"` or `"columns"`. `index.strategy` gives the
  specific storage method. `index.order_ns` measures
  the separate native ordering call. A packed build fuses validation and
  materialization, so this property is zero. Time the entire constructor to
  compare costs across layouts.
  `index.unit` is the timestamp unit or `None` for integer ticks.

## Match rules

```python
rows = index.query([7], [20], direction="nearest", allow_exact_matches=False,
                   duplicates="directional", tolerance=10)
assert rows.tolist() == [2]
```

| Direction | Eligible timestamp | Directional duplicate rule |
|---|---|---|
| `backward` (default) | Greatest time at or before probe | Last original position |
| `forward` | Least time at or after probe | First original position |
| `nearest` | Smallest absolute distance, earlier time on a tie | Backward rule for earlier or equal, forward rule for later |

With `allow_exact_matches=False` the entire equal-time run is ineligible.
Default is `True`. Set `duplicates="first"` or `"last"` to choose a fixed
original position within the winning timestamp. Equal times across different
groups never interact. A missing group, invalid probe, absent candidate or
out-of-tolerance distance produces a miss.

`tolerance=None` allows the full range. Integer tolerance is **inclusive**,
in the snapshot's own ticks, from 0 through 2⁶⁴−1. A negative, floating-point,
boolean or out-of-range tolerance is invalid. An integer time has no implicit
epoch or scale. Choose a common unit before construction. NumPy datetime64
and Arrow timestamp columns use single-step s, ms, us or ns. Both sides must
use the same unit, including the distinction between integer ticks and typed
timestamps. Arrow timezone-aware inputs use their stored UTC instants.
No timezone or calendar arithmetic is performed. Normalize naive times yourself.
A datetime64 NaT is missing. The same signed bit pattern in an integer or
valid Arrow timestamp column is a real value. Distances use unsigned 64-bit
arithmetic after signed ordering, including the distance 2⁶⁴−1 between the
two signed extremes. The kernel never forms probe plus or minus tolerance.

### Two stations, millisecond timestamps

Find the latest reading from the **same station** no more than 5 ms before
each probe. Both time columns are `datetime64[ms]`, so `tolerance=5` means
five milliseconds, including a reading exactly that far away.

```python
import numpy as np
from windowjoin import Index

start = np.datetime64("2026-01-01T09:00:00", "ms")
# Original rows: station 2 at +4 ms, station 1 at +0 ms, station 2 at +8 ms.
reading_times = start + np.array([4, 0, 8], dtype="timedelta64[ms]")
index = Index([2, 1, 2], reading_times)

probe_stations = [2, 1, 1, 1]
probe_times = start + np.array([8, 5, "NaT", 6], dtype="timedelta64[ms]")
rows = index.query(probe_stations, probe_times, direction="backward", tolerance=5)
assert rows.tolist() == [2, 1, -1, -1]

# Without the age limit the last probe finds station 1's row, but NaT still misses.
assert index.query(probe_stations, probe_times).tolist() == [2, 1, -1, 1]
```

The first match is exact; the second is 5 ms old. The third probe has no
timestamp. The fourth has a timestamp, but its station's reading is 6 ms old;
the newer reading from station 2 is not eligible.

## Nulls, Arrow and streams

Use masked integer arrays, NumPy NaT or typed Arrow nulls. A missing key in
either right column drops that row. The left side preserves missing rows.
Floating NaN and object arrays (including Python lists with None) are rejected.
Convert to a typed nullable column first.

```python
import pyarrow as pa
import pyarrow.compute as pc
from windowjoin import Index

g = pa.chunked_array([[7, None], [7, 7]])
t = pa.array([12, 14, None, 28], type=pa.int64())
idx = Index(g, t)
ids = idx.query_arrow(pa.array([7, 4]), pa.array([21, 30]))
assert pc.take(pa.array(["a", "b", "c", "d"]), ids).to_pylist() == ["a", None]
```

`query_arrow` accepts all query options and returns a nullable int64 Arrow
array. `query` always returns an int64 ndarray. Contiguous, aligned native
int64 NumPy columns pass through. Arrow conversion may combine chunks,
fill null slots and allocate validity bytes. Use bounded batches for large probes.

```python
for start, positions in idx.chunks(g, t, size=2, direction="forward"):
    print(start, positions)
```

`chunks` yields the left offset and an ndarray, with a default size of 65,536.
Columns must support length and slicing. Process and discard each block to keep
memory bounded. For an Arrow RecordBatchReader, iterate record batches and
call `query_arrow(batch.column(0), batch.column(1))` per batch.

## Memory and threads

### Packed chronological snapshots

Use the default constructor with a globally nondecreasing time column.
The builder tries packed storage for 4,096 through 2³²−1 rows with no
validity buffer. Masked arrays use columns even if their mask is all false.
The key range never determines the allocation size. Signed int64 endpoints
and zero are valid keys. Inspect `index.strategy` to see which path succeeded.

| Strategy | Eligible history | Lookup |
|---|---|---|
| `schedule` | Repeated, verified order of unique groups, with an optional partial final round | Original tick array plus one position per group within a round |
| `rounds` | Every complete round visits the same 4,096 to L distinct groups exactly once, in any order | One packed word for each group in each round |
| `pages` | Up to C = min(4,096, floor(N/128)) groups | 32 events per page |
| `stream` | Uneven visits, 32,768 to 65,536 groups, within the block limits below | Chronological records with per-group checkpoints |
| `extended` | Up to L groups for N ≥ 65,536 after the standard allocation declines | 8 events per page |
| `columns` | All other inputs, including `sorted=True` | Three stable ordered columns |

For N ≥ 65,536, L is the largest power of two no greater than
`min(65536, floor(N/8))`. It reaches 65,536 at 524,288 rows. Below
65,536 rows there is no schedule, shuffled-round or extended-page attempt.

#### Verified schedules

For an ordered panel of sensors, a round can visit the same groups in
the same order each time. The first recurrence of the first key gives a
candidate period P. Blood checks that P ≤ L, the first P keys are unique,
every later key equals the key P rows earlier, and every time is at least
the preceding time. Unequal time gaps, repeated ticks and partial last
rounds are valid. One mismatch rejects this representation. The constructor
then tries shuffled rounds and the page paths.

A group first seen at position j occurs at j, j+P, j+2P and so on. A sparse
probe binary-searches this subsequence. For dense probes, a single chronological
cursor finds the eligibility boundary. Blood checks up to four ticks together
and aligns the boundary to the requested group. A decrease in probe time
returns the remaining eligible probes to independent searches. Strict nearest
and duplicate overrides can require extra searches. The snapshot stores
the original int64 times, so the full timestamp range is supported here.

#### Shuffled rounds

The `rounds` strategy applies when stations can arrive in a new order on
each pass. The first repeated label, or the group limit L, ends the candidate
first round. Its size P must be between 4,096 and L. Every full block of P
rows must contain exactly the same groups, one visit each. A final partial
block may contain any subset, with no repeated group. Times can tie across
rounds. The implementation checks every key and the chronological order of
every tick before accepting the index. It does not need a round column or
a caller-specified P.

Blood assigns dense IDs using a bounded directory. Within each bucket it
selects a bit field that distinguishes all the recorded labels. Counting the
occupied bits below the selected bit gives a candidate position. The full
signed label at that position must match before it can be used. This check
also handles labels absent from the history. If a bucket cannot be resolved
within the bounded search, a group is repeated or omitted, or a new key
appears, construction falls back to the page or column paths.

Each cell stores a time offset and the original zero-based position within
that round. The lower 16 bits hold the position. Adding one to the packed
word reserves zero for an absent visit in the partial suffix. The supported
span is at most 2⁴⁷−2 ticks. Wider spans decline this representation without
rounding. A failed attempt can add work to construction.

For R = ceil(N/P) rounds, an ordered backward query with exact matches,
unlimited tolerance and the last-duplicate rule advances through round
starts when B ≥ R. It checks the current round and, when needed, its
immediate predecessor. Complete earlier rounds are guaranteed to have
a visit for every indexed group. The cost is O(B + R) with constant
per-call kernel scratch. A descending probe switches the remaining rows
to independent searches. Other queries use binary search down the group's
column of visits, O(B log(R+1)). Empty cells in a partial tail are excluded.
Explicit duplicate policies search across equal ticks, including ties that
cross round boundaries. Query chunks are independent.

The retained directory, labels, round starts and matrix occupy
`4 + L/2 + P + R + R × P` words inside the standard reservation. Directory
construction uses two temporary arrays totaling 12L bytes. The builder
rejects a shape that cannot fit. No extra matrix is allocated on query.

#### Random visits with replacement

When a group can occur repeatedly or be absent in a time window, the
`stream` index can keep events in chronological order. It requires
524,288 through 2³¹−1 rows, 32,768 through 65,536 distinct keys and the
usual unmasked, ordered input. The builder can discover labels that first
appear late in the history. A prepopulated dictionary is unnecessary.

The index divides the history into blocks of 65,536 rows. The last block
can be shorter. Each block has its own signed time origin. An event word
holds a 31-bit tick delta, a 16-bit internal group ID and a 16-bit link to
the previous visit within that block. The first visit links to itself.
A checkpoint at each block end records the last original row for every
group, carrying forward earlier positions across any number of empty blocks.
The zero checkpoint represents a group with no prior event. Original
positions in the public API remain zero-based.

The builder checks the full key after each directory lookup. It declines
this representation if a block spans more than 2³¹−1 ticks, a group
appears more than 64 times within one block, or the bounded directory
cannot resolve the keys. For example, a very hot group can select pages
or columns. All declines preserve query semantics. Times can cross the
int64 sign boundary or have very large gaps **between** blocks.

For S blocks, independent queries binary-search the monotone last-visit
checkpoints and walk at most 64 links per boundary. Strict nearest and
explicit duplicate overrides can request additional boundaries. This
needs O(log S + 64) time per boundary, without scanning empty blocks.

A dense unmasked backward query can instead advance a chronological cursor
in O(N + B) time. The sweep requires at least floor(N/8) probes, the first
tick no later than the last, exact matches allowed, last-duplicate semantics
and unlimited tolerance. Each reader uses a private 512 KiB last-position
array and the output buffer as temporary group IDs. On the first time
reversal the remaining probes use independent checkpoint searches. There
is no shared reader state. Other modes use the checkpoint path directly.

The Python and C entry points can build this layout using up to four
disjoint Blood tasks. Local checkpoints are reconciled after all workers
join. This correction matters for a group whose most recent visit belongs
to a different partition. Queries run on the calling thread. The browser
build runs tasks inline.

#### Page indexes

Each group owns a sequence of pages. Eight-row pages reduce unused space
when many groups have short histories. Each word in a page combines an
original position and a time offset. With `b = ceil(log2(N))`, the span
from first to last time must fit in `63 − b` bits. At 10M rows that is
549,755,813,887 ticks, about 550 seconds at nanosecond resolution. A wider
span selects the column path if neither round-based strategy qualified. No rounding
occurs.

Groups with small codes use direct addressing. For other keys, the builder
tries a low-bit projection and checks the entire signed key. On a collision,
it uses an open-addressed dictionary with one-based tags and full key checks.
Insertion inspects at most 64 consecutive slots. A failed candidate is discarded.
The larger page allocation is tried only after the standard allocation fails.
Too many groups or a long collision chain can still select columns. Unknown
groups return misses in every strategy.

Independent page probes binary-search only their group. Dense unmasked
queries walk one cursor per group, up to 512 KiB of private scratch on
the extended path. The output buffer doubles as temporary storage for
resolved keys. A time reversal switches the remaining probes to binary search.
On the page and fixed-schedule paths a sweep can start when B ≥ floor(N/8) and
the last probe tick is no earlier than the first. The ordinary ordered backward
case costs O(N + B + L) with extended pages and O(N + B) with a schedule.
A narrow probe range near the end of a history can pay for earlier rows.
Chunk size determines eligibility independently for each call.

#### Storage budget

Define S(K) as the smallest power of two at least max(64, 2K). For group
capacity K and page width W, let Q = ceil(N/W) + K. Page storage in int64
words is `round_up(5 + K + Q, 32) + W × Q + 2 × S(K)`. Temporary cursor
and owner arrays use 8(K + Q) bytes. The standard buffer reserves the greater
of its page size (K=C, W=32) and `N + 3 + 2 × S(L)` words, using L=0 for
short inputs. This reserves space for the schedule dictionary even if fewer
groups are present. The extended buffer uses K=L and W=8. For stream-sized
inputs it reserves the greater of that page count in words and
`98308 + N + 32769 × ceil(N / 65536)` words. The latter covers the
dictionary, block time origins, checkpoints and records. Only one extended
buffer is retained even when the stream attempt declines. Stream setup uses
a temporary directory, bounded discovery buffers and 512 KiB of head state
per active build task. Failed attempts can add scans and allocations. The Python adapter discards a rejected buffer
before allocating the next one. Use `index.nbytes` for retained storage and
the benchmark RSS for process peaks. Rebuild packed buffers on upgrade.

### General column layout

Other histories, including `sorted=True`, use the existing stable builder.
This also handles arbitrary signed codes and spans, null rows and unsorted
input. A late eligibility failure discards the candidate before building the
columns and can cost an extra scan. For N original rows and V valid rows,
the columns retain 16N + 8V bytes. ID and group buffers alternate as
permutations for at most 16 stable radix passes with 256 counters per pass,
followed by a gather. Queries take O(B log(V+1)) with constant kernel scratch.

All builders require O(N) memory and do not spill. A query writes 8B result
bytes. Budget separately for source columns, array headers, runtime allocations,
masks, Arrow temporaries and up to 8B bytes per converted input column.

### Concurrent readers

Concurrent readers can share a fully built index. The ctypes calls release
the GIL. The index has no shared mutable cursor. Each call owns its output and all
buffer owners must stay alive and unmodified until the call returns. Do not
reinitialize the object, mutate private arrays or change caller buffers while
another thread is using them. Serialize iterator advancement or use one
iterator per reader. Each reader needs its own batch memory.

## Blood and C

For Blood callers, `build` returns an owned `Index`. Reuse it with `search` and
a caller-sized result vector. This example runs inside a Blood test with
the package available as `windowjoin`.

```blood
let g: Vec<i64> = [1, 2, 1]
let t: Vec<i64> = [10, 12, 20]
let valid: Vec<u8> = []
let index = windowjoin.build(g, t, valid, false)?
let out = Vec.filled<i64>(3, -1)
assert windowjoin.search(index, g, t, valid, 0, true, 0, std.u64.MAX, mut out)
assert out[2] == 2
```

For multi-core construction use `windowjoin.build_parallel` with
`std.tasks.Tasks` in scope. The corresponding buffer-level call is
`windowjoin.pack_parallel`. The ordinary `build` and `pack` remain serial.

```blood
let index = provide { std.tasks.PoolTasks } {
    windowjoin.build_parallel(g, t, valid, false)?
}
```

For finer control over allocations use the [Blood functions](../native/lib.blood)
directly or the [generated C header](../windowjoin.h).
The native interface takes signed int64 group and time slices. A validity
slice is empty for all valid, otherwise one byte per row, zero for missing.
For an unmasked history, `wj_packed_size(N)` returns a word count. Zero
selects the column path. Otherwise allocate that many int64 words and pass
them to `wj_pack`. Status 2 means the buffer is ready to pass unchanged to
`wj_probe`. Status 1 means discard it. Optionally retry `wj_pack` with
`wj_extended_size(N)` words if nonzero, then use the column path on status 1.
After a successful pack, `wj_strategy` returns 1 for standard pages, 2 for
extended pages, 3 for a verified fixed schedule, 4 for shuffled rounds or 5 for a stream.
A negative status or trap is an error. Only use a buffer from a successful
pack call in the same library version. `wj_probe` returns 1 on success.

For the column path prepare with `order` (`wj_order`) using group and ID buffers of length N.
It returns V+1, −2 for an incorrect order assertion, −1 for invalid dimensions,
or zero for a trapped ABI call. Slice IDs and group storage to V, allocate V
ticks, then call `gather` (`wj_gather`). Keep the three materialized slices
unchanged and pass them to `query` (`wj_query`) with one output slot per probe.
Both calls return 1 on success. Reject every other result. Do not use outputs
after a failure. For a trapped native call read `blood_last_trap_code()` on the
calling thread immediately. Respect the header's disjoint mutable buffer rule.

| Option | 0 | 1 | 2 |
|---|---|---|---|
| direction | backward | forward | nearest |
| exact | exclude | allow | invalid |
| duplicates | directional | first | last |
| sorted | detect | verify | invalid |

The [native tests](../native/lib_tests.blood) give executable examples.
