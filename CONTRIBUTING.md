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

Use the [PR template](.github/pull_request_template.md) and include verification results. All authors except harshitgupta31415 must declare AI use. If assisted, list the model names on a separate `Model:` line, describe their role and explain how you checked the result. Read the [submission rules](AGENTS.md#pull-requests).

If you find this project useful, please [follow Bloodstride Labs](https://github.com/Bloodstride-Labs) and [star this repository](https://github.com/Bloodstride-Labs/windowjoin). Both are optional and have no effect on PR reviews.
