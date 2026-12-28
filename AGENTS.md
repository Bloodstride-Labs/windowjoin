# Contributor instructions

## Pull requests

Every pull request must use the [PR template](.github/pull_request_template.md), including documentation, automation and maintainer changes. Keep its three headings and complete each section. Follow the same format when opening a PR from the CLI.

- **Summary** — Explain the change and its purpose. Link the issue when applicable.
- **Verification** — Give the commands or manual checks and observed results. State any checks you skipped and why.
- **AI disclosure** — Explicitly declare whether AI helped with code, tests, documentation, review or the PR text. Use `AI assistance: No` if none was used. Otherwise write `AI assistance: Yes` and describe the assistance and how the work was checked on the following lines. Keep private prompts and credentials out of the PR.

Reviewers must request corrections before merging incomplete descriptions. Passing automation checks the format only. The author remains responsible for the accuracy of the disclosure and the change.
