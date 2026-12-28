# Contributing

Use small, reviewable changes with tests. The core belongs in `native/`.
Bindings should handle data representation, lifetimes and errors. Keep algorithms
out of the Python and JavaScript adapters.

1. Build as described in the README. Branch from main under your GitHub handle.
   Send changes through a pull request, including release updates.
2. Add a deterministic regression case for a bug. Preserve original indices
   and validate any match-rule change against the independent Python oracle.
3. Run `python scripts/build.py`, `python -m pytest -q` and the browser smoke test.
4. Describe behavior changes, affected platforms and measured costs in the pull
   request. Include a matching API or changelog update. See the
   [release checklist](docs/MAINTENANCE.md).

Use [issues](https://github.com/Bloodstride-Labs/windowjoin/issues) for bugs
and requests. Follow [the private process](SECURITY.md) for vulnerabilities.

## Pull request requirements

Use the [PR template](.github/pull_request_template.md) for every change. Include verification results and an explicit AI disclosure even when no AI was used. See the [submission rules](AGENTS.md#pull-requests).
