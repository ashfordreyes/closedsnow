"""Tests for canonical repository path resolution."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from snowmaking.paths import ProjectPaths, RepositoryRootError, resolve_repository_root


class ProjectPathTests(unittest.TestCase):
    def test_explicit_root_is_independent_of_cwd(self) -> None:
        with TemporaryDirectory() as temp_dir, TemporaryDirectory() as other_dir:
            root = Path(temp_dir)
            (root / "pyproject.toml").write_text("[project]\nname='example'\n")
            (root / "AGENTS.md").write_text("instructions\n")
            original = Path.cwd()
            try:
                os.chdir(other_dir)
                paths = ProjectPaths.resolve(root)
            finally:
                os.chdir(original)
            self.assertEqual(paths.root, root.resolve())
            self.assertEqual(paths.legacy_root, root.resolve() / "older-files")
            self.assertEqual(
                paths.legacy_scripts,
                root.resolve() / "older-files" / "snowmaking analysis",
            )
            self.assertEqual(
                paths.labels_json,
                root.resolve() / "older-files" / "snowmaking_roi_labels.json",
            )
            self.assertEqual(paths.runtime_data, root.resolve() / "data")
            self.assertEqual(
                paths.legacy_runtime_data,
                root.resolve() / "older-files" / "data",
            )

    def test_invalid_explicit_root_is_not_silently_replaced(self) -> None:
        with TemporaryDirectory() as temp_dir:
            with self.assertRaises(RepositoryRootError):
                resolve_repository_root(Path(temp_dir))

    def test_environment_root_is_supported(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "pyproject.toml").write_text("[project]\nname='example'\n")
            (root / "AGENTS.md").write_text("instructions\n")
            with patch.dict(os.environ, {"SNOWMAKING_REPO_ROOT": str(root)}):
                self.assertEqual(resolve_repository_root(), root.resolve())


if __name__ == "__main__":
    unittest.main()
