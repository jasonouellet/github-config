#!/usr/bin/env python3
"""List GitHub repositories and create missing repository configurations."""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

import yaml
from jsonschema import Draft7Validator

ROOT = Path(__file__).resolve().parent.parent
REPO_NAME = re.compile(r"^[A-Za-z0-9_.-]+$")
REPOSITORY_FIELDS = (
    "visibility",
    "is_template",
    "topics",
    "archived",
    "has_projects",
    "has_wiki",
    "has_issues",
)
MERGE_FIELDS = (
    "delete_branch_on_merge",
    "allow_merge_commit",
    "allow_rebase_merge",
)
OPTIONAL_FIELDS = (
    "merge_commit_title",
    "merge_commit_message",
    "squash_merge_commit_title",
    "squash_merge_commit_message",
)


def github_api(endpoint: str, *, paginate: bool = False):
    command = ["gh", "api"]
    if paginate:
        command.extend(["--paginate", "--slurp"])
    command.append(endpoint)
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    if result.returncode:
        raise RuntimeError(f"GitHub API {endpoint}: {result.stderr.strip()}")
    return json.loads(result.stdout)


def existing_names(config_dir: Path) -> set[str]:
    names = set()
    files = sorted(config_dir.glob("*.yaml")) + sorted(config_dir.glob("*.yml"))
    for path in files:
        if path.name.startswith("example"):
            continue
        with path.open(encoding="utf-8") as file:
            data = yaml.safe_load(file)
        if not isinstance(data, dict):
            raise TypeError(f"{path}: expected a YAML mapping")
        name = data.get("name") or path.stem
        if not isinstance(name, str):
            raise TypeError(f"{path}: repository name must be a string")
        names.add(name.casefold())
    return names


def list_repositories(owner: str | None) -> tuple[str, list[dict]]:
    authenticated_user = github_api("user")["login"]
    owner = owner or authenticated_user
    account = github_api(f"users/{owner}")
    owner = account["login"]
    if account["type"] == "Organization":
        endpoint = f"orgs/{owner}/repos?per_page=100&type=all"
    elif (
        account["type"] == "User" and owner.casefold() == authenticated_user.casefold()
    ):
        endpoint = "user/repos?per_page=100&affiliation=owner"
    else:
        raise ValueError("Owner must be the authenticated user or an organization")
    pages = github_api(endpoint, paginate=True)
    repositories = [repo for page in pages for repo in page]
    return owner, sorted(repositories, key=lambda repo: repo["name"].casefold())


def build_config(owner: str, name: str, validator: Draft7Validator) -> dict:
    if not REPO_NAME.fullmatch(name) or name.startswith("example"):
        raise ValueError(f"Repository name cannot be managed as a config file: {name}")
    repo = github_api(f"repos/{owner}/{name}")
    if not isinstance(repo["fork"], bool):
        raise TypeError(f"Invalid GitHub data for {name}: fork must be a boolean")
    config = {
        "name": name,
        "description": repo["description"] or "",
        **{field: repo[field] for field in REPOSITORY_FIELDS},
        "import_id": True,
        "rulesets": [],
    }
    if repo["fork"] is True:
        parent = repo.get("parent")
        if not isinstance(parent, dict) or not parent.get("full_name"):
            raise ValueError(f"GitHub did not provide the parent of {owner}/{name}")
        config["fork_parent"] = parent["full_name"]
    missing_fields = [field for field in MERGE_FIELDS if field not in repo]
    if missing_fields:
        print(
            f"Warning: {owner}/{name} did not expose {', '.join(missing_fields)}; "
            "configuration defaults will apply. Review the plan before applying.",
            file=sys.stderr,
        )
    config.update({field: repo[field] for field in MERGE_FIELDS if field in repo})
    config.update({field: repo[field] for field in OPTIONAL_FIELDS if field in repo})
    errors = list(validator.iter_errors(config))
    if errors:
        raise ValueError(f"Invalid GitHub data for {name}: {errors[0].message}")
    return config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--owner", help="Authenticated user (default) or organization login"
    )
    parser.add_argument(
        "--config-dir", type=Path, default=ROOT / "config", help="Config directory"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="List missing repositories without writing",
    )
    args = parser.parse_args()

    try:
        if not args.config_dir.is_dir():
            raise ValueError(f"Config directory does not exist: {args.config_dir}")
        names = existing_names(args.config_dir)
        owner, repositories = list_repositories(args.owner)
        missing = []
        for repo in repositories:
            name = repo["name"]
            if repo["owner"]["login"].casefold() != owner.casefold():
                raise ValueError(f"Unexpected repository owner for {name}")
            if not isinstance(repo["archived"], bool):
                raise TypeError(
                    f"Invalid GitHub data for {name}: archived must be a boolean"
                )
            present = name.casefold() in names
            status = "configured" if present else "missing"
            print(
                f"{owner}/{name}: {status}{' (archived)' if repo['archived'] else ''}"
            )
            if not present:
                missing.append(name)
                names.add(name.casefold())

        if args.dry_run:
            print(f"{len(missing)} missing; no files written.")
            return 0

        with (ROOT / "schemas/repository.schema.json").open(encoding="utf-8") as file:
            validator = Draft7Validator(json.load(file))
        configs = [(name, build_config(owner, name, validator)) for name in missing]
        for name, _ in configs:
            path = args.config_dir / f"{name}.yaml"
            if path.exists() or path.is_symlink():
                raise FileExistsError(f"Config file already exists: {path}")
        for name, config in configs:
            path = args.config_dir / f"{name}.yaml"
            with path.open("x", encoding="utf-8") as file:
                yaml.safe_dump(config, file, sort_keys=False, allow_unicode=True)
            print(f"Created: {path}")
        print(f"{len(configs)} configuration file(s) created.")
        return 0
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        json.JSONDecodeError,
        yaml.YAMLError,
    ) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except RuntimeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
