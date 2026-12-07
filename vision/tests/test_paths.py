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
            (root / "pyproject.toml").write_text("[project]\nname='closedsnow-vision'\n")
            original = Path.cwd()
            try:
                os.chdir(other_dir)
                paths = ProjectPaths.resolve(root)
            finally:
                os.chdir(original)
            self.assertEqual(paths.root, root.resolve())
            with patch.dict(os.environ, {}, clear=False):
                os.environ.pop("SNOWMAKING_DATA_DIR", None)
                self.assertEqual(paths.data_root, root.resolve() / "data")
                self.assertEqual(paths.legacy_root, paths.data_root)
                self.assertEqual(paths.models, root.resolve() / "data" / "models")
                self.assertEqual(paths.registry, root.resolve() / "config" / "registry.v1.json")
            with patch.dict(os.environ, {"SNOWMAKING_DATA_DIR": other_dir}):
                self.assertEqual(paths.data_root, Path(other_dir).resolve())
                self.assertEqual(paths.observations, Path(other_dir).resolve() / "observations")

    def test_agents_md_is_not_required_or_used(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "pyproject.toml").write_text("[project]\nname='closedsnow-vision'\n")
            self.assertFalse((root / "AGENTS.md").exists())
            self.assertEqual(ProjectPaths.resolve(root).root, root.resolve())

    def test_other_project_names_are_rejected(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "pyproject.toml").write_text("[project]\nname='something-else'\n")
            with self.assertRaises(RepositoryRootError):
                resolve_repository_root(root)

    def test_source_checkout_is_discovered(self) -> None:
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SNOWMAKING_REPO_ROOT", None)
            self.assertTrue((resolve_repository_root() / "pyproject.toml").is_file())

    def test_invalid_explicit_root_is_not_silently_replaced(self) -> None:
        with TemporaryDirectory() as temp_dir:
            with self.assertRaises(RepositoryRootError):
                resolve_repository_root(Path(temp_dir))

    def test_environment_root_is_supported(self) -> None:
        with TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            (root / "pyproject.toml").write_text("[project]\nname='closedsnow-vision'\n")
            with patch.dict(os.environ, {"SNOWMAKING_REPO_ROOT": str(root)}):
                self.assertEqual(resolve_repository_root(), root.resolve())


if __name__ == "__main__":
    unittest.main()
