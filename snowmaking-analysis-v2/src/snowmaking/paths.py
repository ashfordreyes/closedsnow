"""Repository-root and runtime-path resolution.

Legacy scripts historically mixed their own directory with the caller's
working directory.  Shared-core commands use an explicit root when supplied,
then a narrowly scoped environment setting, and finally marker-based discovery.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path


ROOT_ENVIRONMENT_VARIABLE = "SNOWMAKING_REPO_ROOT"
ROOT_MARKERS = ("pyproject.toml", "AGENTS.md")


class RepositoryRootError(FileNotFoundError):
    """Raised when a repository root cannot be resolved unambiguously."""


def _has_markers(path: Path) -> bool:
    return all((path / marker).is_file() for marker in ROOT_MARKERS)


def find_repository_root(start: Path) -> Path | None:
    """Return the nearest parent containing all canonical root markers."""

    candidate = start.expanduser().resolve()
    if candidate.is_file():
        candidate = candidate.parent
    for path in (candidate, *candidate.parents):
        if _has_markers(path):
            return path
    return None


def resolve_repository_root(explicit: Path | str | None = None) -> Path:
    """Resolve the repository root without making behavior CWD-dependent.

    Resolution order is explicit argument, ``SNOWMAKING_REPO_ROOT``, the
    source checkout containing this module, then the current directory.  An
    explicit or environment path must contain both root markers; it is never
    silently replaced by another checkout.
    """

    if explicit is not None:
        root = Path(explicit).expanduser().resolve()
        if not _has_markers(root):
            raise RepositoryRootError(
                f"configured repository root lacks {ROOT_MARKERS}: {root}"
            )
        return root

    environment_root = os.environ.get(ROOT_ENVIRONMENT_VARIABLE)
    if environment_root:
        root = Path(environment_root).expanduser().resolve()
        if not _has_markers(root):
            raise RepositoryRootError(
                f"{ROOT_ENVIRONMENT_VARIABLE} lacks {ROOT_MARKERS}: {root}"
            )
        return root

    source_root = find_repository_root(Path(__file__))
    if source_root is not None:
        return source_root
    cwd_root = find_repository_root(Path.cwd())
    if cwd_root is not None:
        return cwd_root
    raise RepositoryRootError(
        f"could not find repository markers {ROOT_MARKERS}; pass --root or set "
        f"{ROOT_ENVIRONMENT_VARIABLE}"
    )


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    """Canonical repository paths shared by compatibility and core commands."""

    root: Path

    @classmethod
    def resolve(cls, root: Path | str | None = None) -> "ProjectPaths":
        """Build canonical paths from a validated repository root."""

        return cls(resolve_repository_root(root))

    @property
    def legacy_root(self) -> Path:
        """Return the isolated root of the archived script-based prototype."""

        return self.root / "older-files"

    @property
    def legacy_scripts(self) -> Path:
        return self.legacy_root / "snowmaking analysis"

    @property
    def roi_config(self) -> Path:
        return self.legacy_root / "roi_config.json"

    @property
    def timestamp_roi_config(self) -> Path:
        return self.legacy_root / "timestamp_roi_config.json"

    @property
    def labels_json(self) -> Path:
        return self.legacy_root / "snowmaking_roi_labels.json"

    @property
    def labels_csv(self) -> Path:
        return self.legacy_root / "snowmaking_roi_labels.csv"

    @property
    def timestamp_labels_json(self) -> Path:
        return self.legacy_root / "timestamp_labels.json"

    @property
    def weather_csv(self) -> Path:
        return self.root / "dataset" / "massanutten-historical-weather-data.csv"

    @property
    def models(self) -> Path:
        return self.legacy_root / "models"

    @property
    def runtime_data(self) -> Path:
        return self.root / "data"

    @property
    def legacy_runtime_data(self) -> Path:
        """Return generated evidence owned by the archived prototype."""

        return self.legacy_root / "data"

    @property
    def reviewed_images(self) -> Path:
        return self.legacy_runtime_data / "reviewed" / "images"

    @property
    def registry(self) -> Path:
        return self.root / "config" / "registry.v1.json"
