import csv
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from stellawiki.repository_tasks import (
    checkout_default_branch, load_repository_specs, repository_name_from_ssh,
    repository_spec_from_ssh, validate_ssh_url,
)


class RepositoryTaskTests(unittest.TestCase):
    def test_builds_single_scan_spec_from_ssh_url(self) -> None:
        spec = repository_spec_from_ssh(
            " ssh://git@dev.nbcb.com:30004/team/mobilebank-bff-service.git "
        )

        self.assertEqual("mobilebank-bff-service", spec.name)
        self.assertEqual(
            "ssh://git@dev.nbcb.com:30004/team/mobilebank-bff-service.git",
            spec.ssh_url,
        )

    def test_derives_display_name_from_ssh_url(self) -> None:
        self.assertEqual(
            "project-service",
            repository_name_from_ssh(
                "ssh://git@dev.nbcb.com:30004/enterprise/enterprise__AM/project-service.git",
                "m7-large-repo",
            ),
        )
        self.assertEqual(
            "project-service",
            repository_name_from_ssh(
                "git@dev.nbcb.com:enterprise/project-service.git", "temporary"
            ),
        )

    def test_imports_csv_and_yaml(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            csv_file = root / "repos.csv"
            with csv_file.open("w", encoding="utf-8", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=["name", "ssh_url"])
                writer.writeheader()
                writer.writerow({"name": "Demo", "ssh_url": "git@git.example:team/demo.git"})
            yaml_file = root / "repos.yaml"
            yaml_file.write_text(
                "repositories:\n  - name: Demo\n    ssh_url: git@git.example:team/demo.git\n",
                encoding="utf-8",
            )

            self.assertEqual(load_repository_specs(csv_file), load_repository_specs(yaml_file))

    def test_rejects_non_ssh_and_duplicate_repositories(self) -> None:
        with self.assertRaises(ValueError):
            validate_ssh_url("https://git.example/team/demo.git")
        with self.assertRaises(ValueError):
            validate_ssh_url("-oProxyCommand=bad")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "repos.yaml"
            path.write_text(
                "- {name: A, ssh_url: 'git@git.example:team/demo.git'}\n"
                "- {name: B, ssh_url: 'git@git.example:team/demo.git'}\n",
                encoding="utf-8",
            )
            with self.assertRaisesRegex(ValueError, "duplicate"):
                load_repository_specs(path)

    def test_checkout_records_default_branch_and_commit(self) -> None:
        class Result:
            returncode = 0
            stdout = ""

        commit = "a" * 40
        with tempfile.TemporaryDirectory() as directory:
            with patch("stellawiki.repository_tasks.subprocess.run") as run:
                results = [Result(), Result(), Result()]
                results[1].stdout = "main\n"
                results[2].stdout = commit + "\n"
                run.side_effect = results
                checkout, branch, sha = checkout_default_branch(
                    "git@git.example:team/demo.git", Path(directory)
                )
            self.assertEqual((branch, sha), ("main", commit))
            self.assertTrue(checkout.is_dir())
            self.assertEqual("clone", run.call_args_list[0].args[0][3])
            ssh_command = run.call_args_list[0].kwargs["env"]["GIT_SSH_COMMAND"]
            self.assertIn("StrictHostKeyChecking=accept-new", ssh_command)
            self.assertIn("UserKnownHostsFile=/tmp/stellawiki-known_hosts", ssh_command)
            self.assertIn("-i /run/secrets/stellawiki-git-ssh/id_rsa", ssh_command)

    def test_failed_checkout_removes_only_its_temporary_directory(self) -> None:
        class Result:
            returncode = 128
            stdout = ""

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            sentinel = root / "keep.txt"
            sentinel.write_text("keep", encoding="utf-8")
            with patch("stellawiki.repository_tasks.subprocess.run", return_value=Result()):
                with self.assertRaisesRegex(RuntimeError, "git clone failed"):
                    checkout_default_branch("git@git.example:team/demo.git", root)
            self.assertEqual([sentinel], list(root.iterdir()))


if __name__ == "__main__":
    unittest.main()
