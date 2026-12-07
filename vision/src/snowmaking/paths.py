"""Component-root and data-root path resolution for ``vision/``.

The *vision root* is the folder holding ``pyproject.toml`` with project name
``closedsnow-vision``.  Resolution order: explicit argument, then
``SNOWMAKING_REPO_ROOT`` (name kept for compatibility; it names the vision
root), then a walk up from this file.  No other marker file is required.

Generated data (images, labels, models, SQLite) lives in the *data root*:
``SNOWMAKING_DATA_DIR`` or ``<vision root>/data`` (gitignored).  See ADR-0038.
"""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import tomllib


ROOT_ENVIRONMENT_VARIABLE = "SNOWMAKING_REPO_ROOT"
DATA_ENVIRONMENT_VARIABLE = "SNOWMAKING_DATA_DIR"
PROJECT_NAME = "closedsnow-vision"


class RepositoryRootError(FileNotFoundError):
    """Raised when the vision root cannot be resolved unambiguously."""


def _is_vision_root(path: Path) -> bool:
    manifest = path / "pyproject.toml"
    if not manifest.is_file():
        return False
    try:
        data = tomllib.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, tomllib.TOMLDecodeError):
        return False
    return data.get("project", {}).get("name") == PROJECT_NAME


def find_repository_root(start: Path) -> Path | None:
    """Return the nearest parent that is the vision project root."""

    candidate = start.expanduser().resolve()
    if candidate.is_file():
        candidate = candidate.parent
    for path in (candidate, *candidate.parents):
        if _is_vision_root(path):
            return path
    return None


def resolve_repository_root(explicit: Path | str | None = None) -> Path:
    """Resolve the vision root without making behavior CWD-dependent.

    An explicit or environment path must be a ``closedsnow-vision`` project; it
    is never silently replaced by another folder.
    """

    if explicit is not None:
        root = Path(explicit).expanduser().resolve()
        if not _is_vision_root(root):
            raise RepositoryRootError(
                f"configured root is not a {PROJECT_NAME} project: {root}"
            )
        return root

    environment_root = os.environ.get(ROOT_ENVIRONMENT_VARIABLE)
    if environment_root:
        root = Path(environment_root).expanduser().resolve()
        if not _is_vision_root(root):
            raise RepositoryRootError(
                f"{ROOT_ENVIRONMENT_VARIABLE} is not a {PROJECT_NAME} project: {root}"
            )
        return root

    source_root = find_repository_root(Path(__file__))
    if source_root is not None:
        return source_root
    cwd_root = find_repository_root(Path.cwd())
    if cwd_root is not None:
        return cwd_root
    raise RepositoryRootError(
        f"could not find a {PROJECT_NAME} pyproject.toml; pass --root or set "
        f"{ROOT_ENVIRONMENT_VARIABLE}"
    )


def resolve_data_root(root: Path) -> Path:
    """Return the data root: ``SNOWMAKING_DATA_DIR`` or ``<root>/data``."""

    configured = os.environ.get(DATA_ENVIRONMENT_VARIABLE)
    if configured:
        return Path(configured).expanduser().resolve()
    return root / "data"


@dataclass(frozen=True, slots=True)
class ProjectPaths:
    """Canonical paths shared by the staged pipeline and governance commands."""

    root: Path

    @classmethod
    def resolve(cls, root: Path | str | None = None) -> "ProjectPaths":
        """Build canonical paths from a validated vision root."""

        return cls(resolve_repository_root(root))

    @property
    def data_root(self) -> Path:
        return resolve_data_root(self.root)

    @property
    def legacy_root(self) -> Path:
        """Alias of :attr:`data_root` kept for preflight's historical names."""

        return self.data_root

    @property
    def raw(self) -> Path:
        return self.data_root / "raw"

    @property
    def quarantine(self) -> Path:
        return self.data_root / "quarantine"

    @property
    def crops(self) -> Path:
        return self.data_root / "crops"

    @property
    def labels_dir(self) -> Path:
        return self.data_root / "labels"

    @property
    def datasets(self) -> Path:
        return self.data_root / "datasets"

    @property
    def models(self) -> Path:
        return self.data_root / "models"

    @property
    def observations(self) -> Path:
        return self.data_root / "observations"

    @property
    def metadata_db(self) -> Path:
        return self.data_root / "metadata.sqlite3"

    @property
    def roi_config(self) -> Path:
        return self.root / "config" / "roi_config.json"

    @property
    def timestamp_roi_config(self) -> Path:
        return self.root / "config" / "timestamp_roi_config.json"

    @property
    def labels_json(self) -> Path:
        return self.labels_dir / "snowmaking_roi_labels.json"

    @property
    def labels_csv(self) -> Path:
        return self.labels_dir / "snowmaking_roi_labels.csv"

    @property
    def scene_labels_json(self) -> Path:
        """Whole-frame box labels (skier, snowcat, debris); ADR-0042."""

        return self.labels_dir / "scene_labels.json"

    @property
    def timestamp_labels_json(self) -> Path:
        return self.labels_dir / "timestamp_labels.json"

    @property
    def weather_csv(self) -> Path:
        return self.data_root / "weather" / "massanutten-historical-weather-data.csv"

    @property
    def runtime_data(self) -> Path:
        return self.data_root

    @property
    def legacy_runtime_data(self) -> Path:
        """Review-evidence area ``<data>/data``.

        Label keys written by the review tools are ``data/reviewed/images/...``
        relative to the data root, so this folder name is part of that contract.
        """

        return self.data_root / "data"

    @property
    def reviewed_images(self) -> Path:
        return self.legacy_runtime_data / "reviewed" / "images"

    @property
    def registry(self) -> Path:
        return self.root / "config" / "registry.v1.json"
