<p align="center"><img src="site/logo.svg" alt="Windowjoin folded timelines" width="80"></p>

# Windowjoin

[![Star windowjoin on GitHub](https://img.shields.io/github/stars/Bloodstride-Labs/windowjoin?style=flat&label=Star%20on%20GitHub&color=ef4b37)](https://github.com/Bloodstride-Labs/windowjoin)

[![Check](https://github.com/Bloodstride-Labs/windowjoin/actions/workflows/check.yml/badge.svg?branch=main)](https://github.com/Bloodstride-Labs/windowjoin/actions/workflows/check.yml)
[Playground](https://windowjoin.vercel.app/#lookup) · [Downloads](https://github.com/Bloodstride-Labs/windowjoin/releases/latest) · [API](docs/API.md) · [Measurements](benchmarks/README.md)

**Build a grouped time-series index once and query it across batches.** Windowjoin
returns original row positions from a fixed snapshot. The Blood kernel sorts,
indexes and matches. Small Python bindings accept NumPy and Apache Arrow columns.
The [browser demo](https://windowjoin.vercel.app/) runs the same kernel in WebAssembly.

Use it for repeated event lookups such as finding the most recent quote for a
symbol or the closest sensor reading for a station. Keep the payload separate
and gather only what you need. For SQL joins, [Iceblood](https://github.com/nicosuave/iceblood)
already supports ASOF. See [prior work](docs/PRIOR_ART.md).

**Try it offline** · [Attach a recent quote to each trade](examples/first-run.mjs) · [Find an open starter task](https://github.com/Bloodstride-Labs/windowjoin/issues?q=is%3Aissue+is%3Aopen+no%3Aassignee+-linked%3Apr+label%3A%22good+first+issue%22)

Use the last quote for the correct symbol and discard stale values. From this checkout with Node.js 22+, run `node examples/first-run.mjs`. Expect `101, missing, 0`.

**[Open the workbench · Match events to readings](https://windowjoin.vercel.app/workbench/)**

Attach readings from the same station, inspect the age of each result and see why a probe missed. Use a JSON object with history and events arrays. Each row needs a string group and an integer time in the same unit. Age is event time minus reading time. Limit 1 MiB.

For a local preview, run `python -m http.server 8000 --bind 127.0.0.1 --directory site` from this checkout and open [the local workbench](http://127.0.0.1:8000/workbench/). Run `node tests/workbench.mjs` to exercise the sample and error cases.

## Attach the last known reading to each event

Join a time-ordered or unsorted measurement history to event records by group and timestamp. The Blood index resolves source row IDs. Each result preserves the original event and matched payload, including explicit misses.

~~~sh
node tools/join.mjs examples/input.json
~~~

Run from the repository root with Node.js 22 or newer. The result goes to standard output. Redirect it to a new file to use it in another tool. The command accepts regular files up to 8 MiB. Use string group names and safe integer times in one common unit. Choose backward, forward or nearest, set exact to false to skip equal times, and use an inclusive tolerance in ticks. The default tolerance is 9007199254740991 ticks. A miss gives index −1 and a null reading. Each input array is limited to 100,000 records.

Import the named function `run` from `./tools/join.mjs` for programmatic use. See [the workflow tests](tests/workflow.mjs) for input and output examples.

## Install 0.6.0

Use **64-bit Python 3.10+ and an x86-64-v3 CPU**. The release includes Windows
x64 and Linux x64 wheels tested on Windows Server 2022 and Ubuntu 24.04.
The Linux wheel is platform-specific and makes no manylinux portability claim.
Choose the matching command. Packages are distributed via GitHub Releases.

```sh
# Windows
python -m pip install https://github.com/Bloodstride-Labs/windowjoin/releases/download/v0.6.0/windowjoin-0.6.0-py3-none-win_amd64.whl

# Linux
python -m pip install https://github.com/Bloodstride-Labs/windowjoin/releases/download/v0.6.0/windowjoin-0.6.0-py3-none-linux_x86_64.whl
```

NumPy is a dependency. For Arrow use `python -m pip install "pyarrow>=16"`.

## One history, many probes

```python
from windowjoin import Index

# Unsorted station codes and event times, with two readings at tick 20.
idx = Index([7, 3, 7, 7, 7], [40, 9, 10, 20, 20])

assert idx.query([7, 3, 8], [21, 12, 15]).tolist() == [4, 1, -1]
assert idx.query([7], [20], direction="forward").tolist() == [3]
assert idx.query([7], [30], direction="nearest").tolist() == [4]
assert idx.query([7], [20], allow_exact_matches=False, tolerance=5).tolist() == [-1]

for offset, rows in idx.chunks([7, 3, 7], [15, 9, 41], size=2):
    print(offset, rows)  # 0 [2 1], then 2 [0]
```

- A NumPy miss is **−1**. Mask misses before indexing a payload. Arrow's
  `idx.query_arrow(...)` returns null for a miss and can feed `pyarrow.compute.take`.
- Backward takes the last duplicate, forward the first. Nearest breaks ties
  toward the earlier time. Override with `duplicates="first"` or `"last"`.
- Missing keys skip a history row or produce a probe miss. Use Arrow nulls,
  masked integer columns or NumPy NaT. Times must share a unit. Distances
  remain exact between the signed int64 endpoints.
- An index retains at most 24 bytes per input row in column storage. Share it
  across readers. Size query chunks to bound conversion and output memory.

## Random visits with replacement in 0.6.0

Sensors can report several times, skip a time window or appear late in a
history. The new `stream` index stores ordered visits with links to earlier
rows of the same group. Per-group checkpoints carry the latest position across
blocks with missing visits. Every lookup uses the original signed int64 key.

```python
import numpy as np
from windowjoin import Index

rng = np.random.default_rng(61073)
labels = rng.integers(-(2**63), 2**63, 65_536, dtype=np.int64)
labels[:3] = [-(2**63), 2**63 - 1, 0]
choices = np.random.default_rng(4109).integers(0, len(labels), 1_000_000)
station = labels[choices]
idx = Index(station, np.arange(station.size))
assert idx.strategy == "stream"
assert idx.query([station[123456]], [123456]).tolist() == [123456]
```

The stream path requires a globally time-ordered unmasked snapshot of at
least 524,288 rows with 32,768 through 65,536 groups. Each block of 65,536
events can span up to 2³¹−1 ticks and contain up to 64 visits to any one
group. The builder validates these limits. Hot groups or large time spans
may use another path. Inspect `idx.strategy` and `idx.nbytes` on your data.
See [eligibility and memory bounds](docs/API.md#random-visits-with-replacement)
or [try 524,288 events in the browser](https://windowjoin.vercel.app/#lookup).

## First call, including setup

Median milliseconds over five fresh snapshots, with the released 0.5.0
wheel rerun on the same host as 0.6.0 for each row. Times include conversion,
construction and the first backward query. **Initial sweep** preserves the
original 0.5.0 benchmark. It visits every group once, then draws with
replacement. **Random from start** draws with replacement from row zero.
Both use 65,536 irregular signed IDs. Windowjoin 0.6.0 can run up to four
Blood build tasks. Each query runs on one thread.

| Visit pattern | History / probes | Distribution | 0.6.0 | 0.5.0 | pandas | Polars |
|---|---|---|---:|---:|---:|---:|
| Initial sweep | 1M / 1,024 | Uniform | **11.62** | 23.45 | 28.47 | 16.57 |
| Initial sweep | 1M / 1M | Uniform | **25.32** | 68.72 | 68.33 | 61.26 |
| Initial sweep | 10M / 1,024 | Uniform | **52.66** | 198.09 | 105.95 | 106.38 |
| Random from start | 1M / 1,024 | Uniform | **13.08** | 21.02 | 25.02 | 16.49 |
| Random from start | 1M / 1M | Uniform | **28.25** | 65.24 | 71.11 | 61.66 |
| Random from start | 10M / 1,024 | Uniform | **54.78** | 191.33 | 109.44 | 121.36 |

**Tradeoffs.** At 10M rows the initial-sweep index retained 115.30 MiB,
up from 92.83 MiB. Median warm latency for 1,024 probes was 0.135 ms,
up from 0.127 ms. A million dense warm probes on 1M rows fell from 49.07
to 15.89 ms. These are separate measurements from the first-call trials.
Use the same hardware and visit distribution when comparing results.

[First-call ranges](benchmarks/FIRST.md) · [Release comparison](benchmarks/CHANGES.md) ·
[1, 10 and 100 batches](benchmarks/RESULTS.md) · [Other match rules](benchmarks/MODES.md) ·
[Protocol and raw data](benchmarks/README.md)

### Compare with DuckDB and Iceblood

The [interactive chart](https://windowjoin.vercel.app/#cost) includes pandas and Polars for every visit pattern. DuckDB and Iceblood also ran on 1,024 compact codes. Their results below apply only to that key layout. Each row is the median first-call total in milliseconds over five fresh snapshots.

| History / probes | Windowjoin 0.6.0 | pandas | Polars | DuckDB | Iceblood | Windowjoin 0.5.0 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| 1M / 1,024 · uniform | 1.454 | 10.253 | 8.449 | 72.146 | 93.571 | 1.476 |
| 1M / 1M · uniform | 8.661 | 33.735 | 28.068 | 201.492 | 202.307 | 7.262 |
| 10M / 1,024 · uniform | 12.056 | 59.454 | 106.217 | 528.509 | 731.901 | 12.157 |

[Full first-call measurements](benchmarks/FIRST.md) · [Protocol](benchmarks/README.md)

## Build and test

Install [Blood 0.0.25](https://github.com/anomalyco/blood/releases/tag/v0.0.25)
and Clang 16+ on PATH. On Windows use Visual Studio C++ Build Tools, the Windows
SDK and LLVM with lld-link. Use a fresh Python 3.12 environment.

```sh
python -m pip install build pytest numpy pandas pyarrow
python scripts/build.py
python -m pytest -q
python -m build
```

The build runs Blood check, lint and native tests, then emits a shared library
and [C header](windowjoin.h). Blood callers can use the [owned Index](native/index.blood)
directly. For the website, install Node.js and LLVM with wasm-ld.

```sh
cd native
blood build windowjoin --target wasm32-unknown-unknown --emit cdylib -o ../site/windowjoin.wasm
cd ..
node scripts/smoke.mjs site/windowjoin.wasm
python -m http.server 8000 --bind 127.0.0.1 --directory site
```

Open [the local demo](http://127.0.0.1:8000/). The site has no runtime CDN dependency.

[Contributing](CONTRIBUTING.md) · [Maintenance and releases](docs/MAINTENANCE.md) · [Security](SECURITY.md) · [MIT license](LICENSE)

## More from Bloodstride Labs

[Explore all Bloodstride libraries](https://bloodstride-labs.vercel.app/#projects)

## Install a local release candidate

Use Node.js 22+ and npm. From this checkout run `npm pack --ignore-scripts`. In a separate project install the resulting file with `npm install --offline --ignore-scripts /path/to/package.tgz`, replacing the path with the printed tarball name. The package is marked private to prevent accidental publication. No registry release is implied.

~~~js
import {join} from '@bloodstride-labs/windowjoin'
console.log(join({history:[{group:'A',time:1}],events:[{group:'A',time:3}]}))
~~~

The workflow subpath exports run for the file workflow. Use `python tests/package_check.py` for a clean offline installation and consumer check.

## Reuse an index across batches in Node

```js
import {prepare} from './node.mjs'
const session = prepare([{group:'A',time:10,price:42}], {capacity:1000})
try {
  const [match] = session.query([{group:'A',time:12}], {tolerance:2})
  console.log(match.index, match.reading.price) // 0 42
} finally {
  session.close()
}
```

Prepare up to 100,000 rows once. Each batch uses a fixed arena and one Blood query for nonempty inputs. The capacity is 1–100,000 events, default 4,096. Use plain records with string groups and safe integer times in the same unit. Rows are shallow snapshots, so treat nested payloads as immutable. Results retain original row indices, with -1 and a null reading on misses. Use backward, forward or nearest with optional exact matches and nonnegative tolerance. Close is idempotent and releases the index. `memoryBytes` reports Wasm linear memory only.

## Enforce freshness per observation

Each event may override the batch tolerance with its own `maxAge`, in the same integer units as time. `maxAge` replaces `tolerance` for that event rather than combining with it; an event without `maxAge` uses the batch tolerance. Exactly equal ages are permitted. A match includes the original index, matchedTime and signed age (event minus reading). Negative ages represent future readings. Unknown groups, missing eligible readings and stale readings produce distinct reasons with null payloads. The Blood index applies direction and exact-match policy before freshness checks. Time offsets larger than the safe integer range are outside the supported lookup horizon.

```js
import {prepare} from './node.mjs'
const session = prepare([{group:'A',time:10,price:42}])
try {
  const [fresh, stale] = session.explain([
    {group:'A',time:12,maxAge:2},
    {group:'A',time:12,maxAge:1},
  ], {tolerance:10, direction:'backward'})
  console.log(fresh.reason, fresh.age, fresh.matchedTime, fresh.reading.price)
  // matched 2 10 42
  console.log(stale.reason, stale.index, stale.age)
  // outside-budget -1 null
} finally {
  session.close()
}
```

Both events are 2 ticks after the reading at time 10. The first matches exactly at its budget, with signed age 2 (12 minus 10). The second is outside its budget even though the batch tolerance of 10 would allow it.

## Join Arrow readers lazily

```python
from windowjoin import Index
import pyarrow as pa
index = Index([2, 1, 1], [10, 3, 8])
probes = pa.record_batch({"device": [1, None, 2], "tick": [4, 8, 9]})
for start, batch in index.query_batches([probes], "device", "tick", size=2):
    print(start, batch.column(2).to_pylist())
# 0 [1, None]
# 2 [None]
```

Pass an Arrow RecordBatchReader or any iterable of record batches. The output appends a nullable int64 right_index suitable for Arrow take. It preserves the original history positions, probe order and absolute input offsets. Empty batches add no output. Select distinct input names and an unused output name. The size limit bounds probes per Blood call. Arrow slices can retain their parent buffers, so also configure the upstream reader’s batch size and consume results incrementally.

## Enrich Arrow probes with history columns

```python
from windowjoin import Index
import pyarrow as pa
history = pa.table({"sensor":[1,1], "tick":[20,10], "value":[8,5]})
idx = Index(history["sensor"], history["tick"])
events = pa.record_batch({"sensor":[1,2], "tick":[12,11]})
for batch in idx.enrich_batches([events], "sensor", "tick", history, ["value"]):
    print(batch.column(2).to_pylist())  # [5, None]
```

Pass the original history in exactly the order used to build the index, including excluded rows. Row counts are checked, but reordered payloads cannot be detected. The Blood lookup produces nullable positions and Arrow takes only selected fields. Missing matches yield null. Set prefix to avoid collisions and size to bound probes per output batch. For an explicit match indicator use query_batches instead.

## Find both neighboring measurements

```python
from windowjoin import Index
index = Index([1, 1, 1], [20, 5, 12])
print(index.bracket([1, 1], [10, 15], before=4, after=5).tolist())
# [[-1, 2], [2, 0]]
```

Each row holds the original history positions immediately before and after the observation. A missing side is −1. Both tolerance bounds are inclusive in the timestamp unit. Two Blood lookups reuse the index. Exact matches are allowed by default, so a duplicated timestamp may return the last tie on the left and the first on the right. Use allow_exact_matches=False for strict neighbors. The Arrow iterator bracket_batches yields an absolute offset and record batch with nullable previous and following columns. Set size to bound each call.

## Join observations to validity intervals

```python
from windowjoin import IntervalIndex
prices = IntervalIndex([1,1], [20,0], [30,10])
print(prices.query([1,1,1], [8,10,20]).tolist())  # [1, -1, 0]
```

Each history row is valid from its start up to the exclusive end. Blood checks the next start within each group and looks up each probe. Histories can be unordered but must have complete keys, unique starts and no overlaps within a group. Touching boundaries are allowed. Gaps and missing probes yield −1, or null through query_arrow. Inputs with timestamp units must all use the same unit. Original row positions are preserved.

## Inspect both sides of a timestamp in Node

Use <code>prepare(history)</code> once and call <code>session.brackets(events, {before: 30, after: 5})</code>. Both tolerances include the endpoint and use the input time unit. Blood performs two queries on the same index. Each row preserves the event, original left and right row IDs, previous and next records, and beforeTicks and afterTicks. Missing sides use ID −1 and null data.

Status is exact, bracketed, previous-only, next-only or missing. Exact timestamps choose the last duplicate on the left and the first on the right. Set exact to false to exclude all exact matches. Close the session after the last batch. See [the tested example](tests/workflow.mjs).

## Find all rows in a time window

Use these range queries when one as-of match per event would lose information. The snapshot sorts the history once. Each window uses two binary searches in Blood.

~~~python
from windowjoin import RangeIndex
index = RangeIndex([1, 1, 1, 2], [5, 3, 3, 1])
print(index.range_counts([1], [3], [6]))  # [3]
print(index.ranges([1], [3], [6])[0])     # [1 2 0]
~~~

~~~js
import {prepare} from './node.mjs'
const db = prepare([{group:'a',time:5}, {group:'a',time:3}, {group:'a',time:3}])
try {
  const windows = [{group:'a', start:3, end:6}]
  console.log([...db.rangeCounts(windows)]) // [3]
  console.log([...db.ranges(windows, {maxMatches:3})[0]]) // [1, 2, 0]
} finally {
  db.close()
}
~~~

The start is inclusive and the end is exclusive. Original row IDs are returned in time order with stable ties. Empty windows and unknown groups give zero hits. Reversed endpoints are invalid. Python skips masked history and treats missing probe fields as empty windows. Keep timestamp units consistent.

Count first when many windows overlap. The default expansion budget is one million matches, adjustable through max_matches in Python or maxMatches in Node up to ten million. The total counts duplicates across windows. Budget checks run before allocating the ID arrays. Outputs own their data. Native wj_ranges writes two signed int64 positions per window into a separate buffer. Use the sorted group and time arrays returned by wj_gather and slice the ordered row IDs between those positions.
