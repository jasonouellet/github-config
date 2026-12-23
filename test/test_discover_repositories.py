import contextlib
import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import yaml

from scripts import discover_repositories
from scripts.generate_tfvars import load_repo_config


def repository(name: str) -> dict:
    return {
        "name": name,
        "owner": {"login": "alice"},
        "description": None,
        "visibility": "private",
        "is_template": False,
        "fork": False,
        "topics": ["python"],
        "archived": False,
        "has_projects": False,
        "has_wiki": True,
        "delete_branch_on_merge": False,
        "has_issues": True,
        "allow_merge_commit": True,
        "allow_rebase_merge": False,
    }


class DiscoverRepositoriesTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config_dir = Path(self.temp.name)

    def run_script(self, api, *arguments: str) -> tuple[int, str]:
        output = io.StringIO()
        with (
            patch.object(discover_repositories, "github_api", side_effect=api),
            patch(
                "sys.argv",
                ["discover_repositories.py", "--config-dir", str(self.config_dir)]
                + list(arguments),
            ),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            result = discover_repositories.main()
        return result, output.getvalue()

    def test_creates_only_missing_config_and_preserves_settings(self) -> None:
        existing = self.config_dir / "different.yml"
        existing.write_text("name: Existing\n", encoding="utf-8")
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[repository("existing")], [repository("new-repo")]],
            repository("new-repo"),
        ]
        result, output = self.run_script(responses)

        self.assertEqual(result, 0, output)
        self.assertEqual(existing.read_text(encoding="utf-8"), "name: Existing\n")
        path = self.config_dir / "new-repo.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertTrue(data["import_id"])
        self.assertNotIn("fork", data)
        self.assertNotIn("fork_parent", data)
        self.assertEqual(data["rulesets"], [])
        self.assertTrue(data["allow_merge_commit"])
        self.assertFalse(data["delete_branch_on_merge"])
        name, config = load_repo_config(path)
        self.assertEqual(name, "new-repo")
        self.assertEqual(config["rulesets"], [])
        self.assertNotIn("fork", config)

    def test_fork_is_identified_without_changing_tfvars(self) -> None:
        details = repository("forked-repo")
        details["fork"] = True
        details["parent"] = {"full_name": "upstream/parent"}
        details["source"] = {"full_name": "original/source"}
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[details]],
            details,
        ]
        result, output = self.run_script(responses)
        self.assertEqual(result, 0, output)
        path = self.config_dir / "forked-repo.yaml"
        config = yaml.safe_load(path.read_text(encoding="utf-8"))
        self.assertNotIn("fork", config)
        self.assertEqual(config["fork_parent"], "upstream/parent")
        tf_config = load_repo_config(path)[1]
        self.assertNotIn("fork", tf_config)
        self.assertNotIn("fork_parent", tf_config)

    def test_missing_fork_parent_fails_without_writing(self) -> None:
        details = repository("forked-repo")
        details["fork"] = True
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[details]],
            details,
        ]
        result, output = self.run_script(responses)
        self.assertEqual(result, 1)
        self.assertIn("did not provide the parent", output)
        self.assertEqual(list(self.config_dir.iterdir()), [])

    def test_archived_repository_remains_archived_in_config_and_tfvars(self) -> None:
        details = repository("archived-repo")
        details["archived"] = True
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[details]],
            details,
        ]
        result, output = self.run_script(responses)
        self.assertEqual(result, 0, output)
        path = self.config_dir / "archived-repo.yaml"
        self.assertTrue(yaml.safe_load(path.read_text(encoding="utf-8"))["archived"])
        self.assertTrue(load_repo_config(path)[1]["archived"])

    def test_invalid_fork_parent_fails_without_writing(self) -> None:
        details = repository("forked-repo")
        details["fork"] = True
        details["parent"] = {"full_name": "invalid-parent"}
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[details]],
            details,
        ]
        result, output = self.run_script(responses)
        self.assertEqual(result, 1)
        self.assertIn("Invalid GitHub data", output)
        self.assertEqual(list(self.config_dir.iterdir()), [])

    def test_dry_run_does_not_fetch_details_or_write(self) -> None:
        responses = [
            {"login": "alice"},
            {"login": "my-org", "type": "Organization"},
            [[{"name": "new", "owner": {"login": "my-org"}, "archived": False}]],
        ]
        result, output = self.run_script(responses, "--owner", "my-org", "--dry-run")

        self.assertEqual(result, 0, output)
        self.assertIn("my-org/new: missing", output)
        self.assertEqual(list(self.config_dir.iterdir()), [])

    def test_dry_run_identifies_archived_repositories(self) -> None:
        details = repository("archived-repo")
        details["archived"] = True
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[details]],
        ]
        result, output = self.run_script(responses, "--dry-run")
        self.assertEqual(result, 0, output)
        self.assertIn("alice/archived-repo: missing (archived)", output)
        self.assertEqual(list(self.config_dir.iterdir()), [])

    def test_api_failure_does_not_create_partial_files(self) -> None:
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[repository("first"), repository("second")]],
            repository("first"),
            RuntimeError("access denied"),
        ]
        result, output = self.run_script(responses)

        self.assertEqual(result, 1)
        self.assertIn("access denied", output)
        self.assertEqual(list(self.config_dir.iterdir()), [])

    def test_never_overwrites_a_file_with_a_different_name_field(self) -> None:
        existing = self.config_dir / "new.yaml"
        existing.write_text("name: another\n", encoding="utf-8")
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[repository("new")]],
            repository("new"),
        ]
        result, output = self.run_script(responses)

        self.assertEqual(result, 1, output)
        self.assertEqual(existing.read_text(encoding="utf-8"), "name: another\n")

    def test_github_api_requests_all_pages_and_surfaces_errors(self) -> None:
        response = subprocess.CompletedProcess([], 0, stdout="[[], []]", stderr="")
        with patch("subprocess.run", return_value=response) as run:
            self.assertEqual(
                discover_repositories.github_api("user/repos", paginate=True), [[], []]
            )
        self.assertEqual(
            run.call_args.args[0], ["gh", "api", "--paginate", "--slurp", "user/repos"]
        )
        response = subprocess.CompletedProcess([], 1, stdout="", stderr="denied")
        with (
            patch("subprocess.run", return_value=response),
            self.assertRaisesRegex(RuntimeError, "denied"),
        ):
            discover_repositories.github_api("user")

    def test_invalid_repo_data_is_not_written(self) -> None:
        invalid = repository("new")
        invalid["visibility"] = "invalid"
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[repository("new")]],
            invalid,
        ]
        result, output = self.run_script(responses)
        self.assertEqual(result, 1)
        self.assertIn("Invalid GitHub data", output)
        self.assertEqual(list(self.config_dir.iterdir()), [])

    def test_invalid_fork_value_is_rejected(self) -> None:
        details = repository("new")
        details["fork"] = "yes"
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[repository("new")]],
            details,
        ]
        result, output = self.run_script(responses)
        self.assertEqual(result, 1)
        self.assertIn("Invalid GitHub data", output)
        self.assertEqual(list(self.config_dir.iterdir()), [])

    def test_missing_merge_settings_are_reported_and_not_invented(self) -> None:
        details = repository("new")
        for field in discover_repositories.MERGE_FIELDS:
            del details[field]
        responses = [
            {"login": "alice"},
            {"login": "alice", "type": "User"},
            [[repository("new")]],
            details,
        ]
        result, output = self.run_script(responses)
        self.assertEqual(result, 0, output)
        self.assertIn("did not expose", output)
        data = yaml.safe_load(
            (self.config_dir / "new.yaml").read_text(encoding="utf-8")
        )
        self.assertNotIn("allow_merge_commit", data)

    def test_other_user_rejected(self) -> None:
        responses = [
            {"login": "alice"},
            {"login": "bob", "type": "User"},
        ]
        result, output = self.run_script(responses, "--owner", "bob")
        self.assertEqual(result, 1)
        self.assertIn("authenticated user or an organization", output)


if __name__ == "__main__":
    unittest.main()
