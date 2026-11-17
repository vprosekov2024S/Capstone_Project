# GitHub repository and local data

This repository contains the project's source code, tests, method documentation,
pipeline configuration examples and empty reviewed-input templates. The active
implementation is `space_launch_data/`. The earlier implementation under
`impact_modeling/space_launch_data/` is retained because the active pipeline still
uses its restriction-window filter.

Downloaded flight observations, cleaned data, request caches, archived source
records, the Python environment and generated reports/figures remain on the
original computer. They are excluded by `.gitignore`; uploading the code does not
publish the project's more than 260 GB of local data. Dated artifact links in the
research documentation refer to that original workspace, not files in this clone.
No distribution license for external datasets is implied.

## Set up a clone

From the repository root, create an environment and install the dependencies:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r space_launch_data/requirements.txt
.venv/bin/python -m unittest discover -s space_launch_data/tests -v
.venv/bin/python space_launch_data/pipeline.py --help
```

The active suite had 174 passing tests when the repository was prepared on
November 16, 2026. Tests create synthetic fixtures and do not require the original
downloaded datasets or credentials.

## Run an analysis

Read `space_launch_data/PIPELINE.md` for the commands and configurations, then
provide the local input paths and source snapshots required by the selected
configuration. The existing July configurations describe the original workspace;
they are examples, not a promise that a new clone contains those datasets.
Public acquisition can retrieve some sources; surveillance acquisition may need
authorized access. Keep credentials in environment variables rather than tracked
files. Never commit session cookies, tokens or private keys.

The latest circling and fixed-segment method is documented in
`space_launch_data/CIRCLING_REVIEW.md`. Published-window distance comparisons are
descriptive. Verified launch effects and forecasts still require the evidence
specified in `AGENTS.md` and `space_launch_data/MEMO_IMPLEMENTATION.md`. Do not
turn scientific review flags on solely to obtain a model result.

## Add changes

The ignore rules deliberately allow source files and templates while excluding
generated datasets. When adding a new source directory, update `.gitignore`
explicitly. Check the staged paths before every push:

```bash
git status --short
git diff --cached --stat
```

Keep observations and analysis outputs in a separate, appropriately authorized
data store. The repository contains code and documentation, not a data backup.

## Codex pull-request reviews

Codex's native GitHub integration can review pull requests without a Gemini API
key or a custom Actions reviewer. Account-side activation is separate from the
repository guidance: in [Codex code review settings](https://chatgpt.com/codex/settings/code-review),
select `vprosekov2024S/Capstone_Project` and enable automatic code review. Choose
the desired pull-request/review trigger in those settings. Scope any new GitHub
connection to this repository when possible.

For an on-demand review on an open pull request, add a conversation comment:

```text
@codex review
```

The `Code Review Rules` section of `AGENTS.md` supplies project-specific checks
for evidence integrity, track QC, comparison selection, time boundaries and
credentials. These rules guide reviews; they do not grant scientific approval or
replace tests and human review. Confirm a Codex response on a real pull request
before assuming the account-side integration works. Access and usage depend on
the connected account's available Code Review entitlement and limits.

See the [official Codex GitHub review guide](https://learn.chatgpt.com/docs/third-party/github)
for current settings and troubleshooting.
