# github-config

Infrastructure as Code (IaC) for managing GitHub repositories in this organization.

## Overview

This repository uses OpenTofu as the IaC engine to manage GitHub repository settings declaratively.
Repository configurations are stored as YAML files, a script generates the IaC
variable file, and GitHub Actions CI/CD pipelines validate and apply changes automatically.

## Directory Structure

```txt
.
├── .devcontainer/                  # Dev Container configuration (VS Code / GitHub Codespaces)
│   └── devcontainer.json
├── .github/
│   └── workflows/
│       ├── ci.yml                  # CI: schema validation + consolidated IaC checks and plan
│       └── cd.yml                  # CD: apply on CI success for main (or manual debug trigger)
├── config/                         # One YAML file per managed GitHub repository
│   ├── github-config.yaml
│   └── example-service.yaml
├── schemas/
│   └── repository.schema.json      # JSON Schema (draft-07) for config/ YAML files
├── scripts/
│   ├── generate_tfvars.py          # Generates src/repositories.auto.tfvars from config/
│   └── validate_config.py          # Validates config/ YAML files against the schema
├── sonar-project.properties        # SonarCloud project configuration
├── src/                            # Root IaC configuration
│   ├── main.tf                     # Calls github_repository module for every repository
│   ├── variables.tf                # Input variable definitions
│   ├── outputs.tf                  # Output definitions
│   ├── terraform.tf                # Provider + backend configuration
│   └── modules/
│       └── github_repository/      # Reusable module: manages one GitHub repository
│           ├── main.tf
│           ├── variables.tf
│           └── outputs.tf
└── test/                           # IaC native tests (.tftest.hcl)
    ├── github_repository.tftest.hcl
    └── root_module.tftest.hcl
```

## Prerequisites

- [OpenTofu](https://opentofu.org/docs/intro/install/) >= 1.6
- Python >= 3.10 with `pyyaml` and `jsonschema` installed (`pip install -r requirements.txt`)
- [pre-commit](https://pre-commit.com/) installed (`pip install pre-commit`)
- A GitHub token with repository administration permissions for local plan/apply operations

## Pre-commit

Install and enable Git hooks locally:

```bash
pre-commit install
```

Run all hooks manually:

```bash
pre-commit run --all-files
```

## YAML Schema Validation

Repository config files in `config/` are validated against `schemas/repository.schema.json`
(JSON Schema draft-07). Validation is **blocking** in CI and also runs automatically via
pre-commit on every staged `config/*.yaml` change.

### Run validation locally

```bash
python scripts/validate_config.py
```

To also produce a Sonar-compatible generic issue report:

```bash
python scripts/validate_config.py --report reports/sonar-issues.json
```

Note: files named `example*.yaml` are ignored by `scripts/generate_tfvars.py` and are treated as examples only.

All options:

| Option | Default | Description |
|--------|---------|-------------|
| `--config-dir DIR` | `config` | Directory with YAML config files |
| `--schema FILE` | `schemas/repository.schema.json` | Path to JSON Schema file |
| `--report FILE` | *(none)* | Write a Sonar-compatible generic issue report to FILE |

### Fixing validation errors

Each error line shows the YAML field path and a description, for example:

```txt
[FAIL] config/my-repo.yaml
       - visibility: 'staging' is not one of ['public', 'private', 'internal']
  - rulesets.0.rules.pull_request.required_approving_review_count: 10 is greater than the maximum of 6
```

Fix the flagged fields in the YAML file to match the allowed values described in the
[YAML Config Reference](#yaml-config-reference) below.

### Schema versioning

The schema version is noted in the `description` field of `schemas/repository.schema.json`.
Bump the version string whenever the schema gains new constraints or breaking changes.

### Sonar integration

SonarCloud is configured via `sonar-project.properties`. The CI `yaml-validate` job
produces `reports/sonar-issues.json` (Sonar Generic Issue Data format) and then runs
the SonarCloud scan, which picks up both Python analysis of `scripts/` and the external
YAML validation issues.

To enable the SonarCloud scan, add a `SONAR_TOKEN` secret to the repository
(Settings → Secrets and variables → Actions).

## Changelog and Versioning

This repository follows:

- [Keep a Changelog](https://keepachangelog.com/en/1.0.0/) in [CHANGELOG.md](CHANGELOG.md)
- [Semantic Versioning](https://semver.org/)
- Conventional Commit messages for automatic semantic bump detection

Version bump rules:

- `feat:` -> minor
- `feat!:` or `BREAKING CHANGE:` -> major
- `fix:` -> patch

Release flow on `main`:

1. CI succeeds.
2. Release workflow calculates next version with GitVersion.
3. Workflow validates that `CHANGELOG.md` contains `## [x.y.z]` for that version.
4. Workflow creates and pushes tag `vx.y.z`.
5. Workflow publishes a GitHub Release using the matching changelog section.

When preparing a release, move relevant entries from `## Unreleased` to a new dated version section in `CHANGELOG.md`.

## CI/CD Workflows

- CI (`.github/workflows/ci.yml`):
  - Validates YAML config schema.
  - Runs `generate-tfvars` to generate the tfvars artifact and perform `tofu fmt -check -recursive`.
  - Runs `iac` for init/validate, tests, and plan.
  - Uploads approved plan artifact as `tfplan-<sha>` when plan succeeds.
- CD (`.github/workflows/cd.yml`):
  - Auto-triggered by successful CI on `main` (`workflow_run`).
  - Can be started manually (`workflow_dispatch`) for debugging from other branches.
  - Manual trigger requires:
    - `ci_run_id`: CI run ID that produced the plan artifact.
    - Start the workflow from the same commit as the selected CI run (`head_sha`).
  - Optional manual input:
    - `plan_artifact_name`: artifact name. Usually omit this and let the workflow derive the default from the CI run's `head_sha` (typically `tfplan-<sha>`).

## Adding or Updating a Repository

To discover repositories owned by the authenticated GitHub user and create
missing YAML configurations, authenticate with `gh auth login` and run:

```bash
python scripts/discover_repositories.py --dry-run
python scripts/discover_repositories.py
```

Use `--owner ORGANIZATION` for an organization, and `--config-dir DIR` to choose
another existing configuration directory. The listing includes repositories
visible to the authenticated account; the token must have access to the private
repositories and their settings. Existing configurations are never overwritten.
Generated files preserve available repository settings, set `import_id: true`,
record a fork's immediate `fork_parent`, and use `rulesets: []` to avoid
creating the default ruleset. Existing GitHub
rulesets are not imported. Repository names beginning with `example` are not
supported because the tfvars generator ignores those files.
Existing configurations are not updated by discovery.

Review the generated files and run validation, tfvars generation and `tofu plan`
before applying: the module also manages settings and resources not fully
represented by the GitHub repository response. The script warns when merge
settings are unavailable; omitted settings use this project's defaults.

1. Create or edit a YAML file in `config/` (one file per repository):

```yaml
# config/my-new-repo.yaml
name: my-new-repo
description: "My new repository."
visibility: private          # public | private | internal
auto_init: true
import_id: true            # optional: set true when repo already exists and must be imported
topics:
  - my-topic
rulesets:
  - name: main
    target: branch
    enforcement: active
    conditions:
      ref_name:
        include:
          - "~DEFAULT_BRANCH"
        exclude: []
    rules:
      required_signatures: false
      pull_request:
        required_approving_review_count: 1
```

2. Regenerate the tfvars file:

```bash
python scripts/generate_tfvars.py
```

3. Preview the changes:

```bash
cd src
tofu init
tofu plan
```

4. Open a Pull Request — CI will run `tofu fmt`, `validate`, tests, and `plan` automatically.

5. Merge the PR — CD applies the changes to GitHub.

## YAML Config Reference

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | string | *filename* | Repository name (defaults to the YAML filename without extension) |
| `description` | string | `""` | Short description |
| `visibility` | string | `"private"` | `public`, `private`, or `internal` |
| `is_template` | bool | `false` | Mark as a template repository |
| `fork_parent` | string | *(none)* | Identifies a fork by its immediate parent in `owner/repository` format; informational only, not passed to OpenTofu |
| `auto_init` | bool | `true` | Initialize with a README |
| `gitignore_template` | string | `null` | e.g. `"Terraform"`, `"Python"` |
| `license_template` | string | `null` | e.g. `"mit"`, `"apache-2.0"` |
| `topics` | list | `[]` | Repository topics |
| `archived` | bool | `false` | Archive (make read-only) the repository |
| `import_id` | bool | `null` | Set to `true` to import an existing repo into OpenTofu state before apply |
| `allow_merge_commit` | bool | `false` | Allow merge commits on pull requests |
| `code_scanning.require_sonarcloud` | bool | `false` | Require the `SonarCloud Code Analysis` status check |
| `code_scanning.require_trivy` | bool | `false` | Require Trivy results uploaded to GitHub Code Scanning |
| `rulesets` | list | default `main` ruleset | Repository rulesets managed by `github_repository_ruleset` |

### Archived repositories

Discovery records the GitHub `archived` value and marks archived repositories in
its listing. With `archived: true`, OpenTofu continues to manage the repository
itself, but does not manage or import its rulesets or vulnerability alerts.
Other repository settings can still appear in the plan: review them separately.

**Before applying this change or archiving a managed repository**, pause
automation and migrate any existing rulesets and vulnerability alerts out of
OpenTofu state without deleting them on GitHub:

1. Make sure a recoverable, access-controlled state backup is available.
2. Run `tofu state list` from `src/` and identify only the archived
   repository's `github_repository_ruleset` and
   `github_repository_vulnerability_alerts` addresses.
3. Run `tofu state rm 'EXACT_ADDRESS'` separately for each identified address.
   Do not remove the `github_repository` resource itself. For vulnerability
   alerts, the existing address may be unindexed or end in `[0]`.
4. Run `tofu plan` and verify that no rulesets or vulnerability alerts will be
   destroyed or modified for archived repositories before resuming automation.

These resources have `prevent_destroy` enabled to block accidental destruction
if migration is missed. This protection also blocks intentional removal or
renaming of rulesets and removal of alert resources on active repositories;
those operations require a deliberate, reviewed migration or lifecycle change.
After unarchiving, existing rulesets and alerts must be imported again before
apply; set the appropriate repository and ruleset import IDs and review the plan.

### rulesets

When `rulesets` is omitted, a default `main` ruleset is applied (see `DEFAULT_MAIN_RULESET` in
`scripts/generate_tfvars.py`: no deletion, signed commits, resolved review threads, rebase/squash
only, and CodeQL code scanning). CodeQL remains required when customizing a `main` ruleset.
A ruleset named `main` in a config file is deep-merged over it (e.g. `- name: main` +
`import_id: 123`); use `rulesets: []` to opt out.

Optional scanners can be enabled independently per repository:

```yaml
code_scanning:
  require_sonarcloud: true
  require_trivy: false
```

`require_sonarcloud` adds the `SonarCloud Code Analysis` GitHub status check to the ruleset.
`require_trivy` adds `Trivy` to the required code-scanning tools. GitHub treats every enabled
requirement as mandatory in addition to CodeQL; the native code-scanning rule does not provide
an OR between tools. CodeQL's `analyze` action uploads SARIF to GitHub Code Scanning. Trivy must
also upload SARIF with `security-events: write`; SonarCloud must publish its analysis status check.
Only enable an optional scanner after its GitHub result is available for that repository.

| Field | Type | Default | Description |
|-------|------|---------|-------------|
| `name` | string | *(required)* | Ruleset name |
| `target` | string | `"branch"` | `branch` or `tag` |
| `enforcement` | string | `"active"` | `disabled`, `active`, or `evaluate` |
| `import_id` | number | `null` | Existing GitHub ruleset ID for import |
| `conditions.ref_name.include` | list | `["~DEFAULT_BRANCH"]` | Refs included by the ruleset |
| `conditions.ref_name.exclude` | list | `[]` | Refs excluded from the ruleset |
| `rules.required_signatures` | bool | `null` | Require signed commits |
| `rules.pull_request.required_approving_review_count` | number | `0` | Minimum approvals required |

## Running Tests

Tests use the IaC built-in test framework (OpenTofu >= 1.6 required):

```bash
cd src
tofu init -backend=false
cp ../test/*.tftest.hcl .
tofu test
```

## GitHub Actions Secrets & Variables

| Name | Type | Description |
|------|------|-------------|
| `GH_APP_ID` | Secret | GitHub App ID used to mint short-lived installation tokens |
| `GH_APP_PRIVATE_KEY` | Secret | GitHub App private key (PEM) used by `actions/create-github-app-token` |
| `TF_API_TOKEN` | Secret | HCP Terraform API token, exported as `TF_TOKEN_app_terraform_io` for the remote state backend |

### Remote state (HCP Terraform)

The state is stored in the `github-config` workspace of the `jasonouellet`
organization (see `src/backend.tf`). The workspace **must use the Local
execution mode** (Settings → General → Execution Mode): HCP only stores the
state, while `plan` and `apply` run on the GitHub Actions runner.

To migrate an existing local state, run `tofu login` then
`cd src && tofu init -migrate-state`. Locally, `tofu init -backend=false` is
still available for validation and tests.

## Dev Container

Open the repository in VS Code and choose **Reopen in Container** (or use GitHub Codespaces).
The dev container includes:

- IaC tooling (OpenTofu) + TFLint
- Python 3.12 + PyYAML + jsonschema + Ruff
- GitHub CLI
- VS Code extensions: HashiCorp Terraform, Python, Ruff, YAML, GitHub Actions, GitLens
