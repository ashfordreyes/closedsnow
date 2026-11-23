"""Framework-neutral Eventarc handling and optional Cloud Run composition.

The handler parses a finalized Cloud Storage event and passes a *lazy* source
loader into the shared processor.  Because the processor claims the object
generation first, duplicate Eventarc deliveries do not download the image or
repeat downstream model/provider calls.  Google SDK imports occur only while a
cloud runtime is explicitly constructed.
"""

from __future__ import annotations

import importlib
import json
import os
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol, runtime_checkable

from .storage_events import FinalizedObjectEvent, parse_finalized_event


class CloudRuntimeConfigurationError(RuntimeError):
    """Raised when an optional cloud runtime lacks explicit configuration."""


@runtime_checkable
class EventProcessor(Protocol):
    """Shared processing-core shape required by the CloudEvent handler."""

    def process(
        self,
        event: FinalizedObjectEvent,
        image_loader: Callable[[], bytes],
    ) -> Any:
        """Process one normalized event while invoking ``image_loader`` lazily."""


SourceObjectLoader = Callable[[FinalizedObjectEvent], bytes]


def handle_finalized_cloud_event(
    event: Mapping[str, Any] | Any,
    processor: EventProcessor,
    source_loader: SourceObjectLoader,
) -> Any:
    """Parse a finalized event and delegate with an exact-generation loader.

    The source loader is wrapped but not called by this function.  The shared
    processor decides whether to invoke it only after its idempotent event claim
    succeeds.
    """

    if not isinstance(processor, EventProcessor):
        raise TypeError("processor must expose process(event, image_loader)")
    if not callable(source_loader):
        raise TypeError("source_loader must be callable")
    normalized = parse_finalized_event(event)
    return processor.process(normalized, lambda: source_loader(normalized))


@dataclass(frozen=True, slots=True)
class CloudEventRuntime:
    """Composed processor and exact-generation source loader for Cloud Run."""

    processor: EventProcessor
    source_loader: SourceObjectLoader

    def __post_init__(self) -> None:
        """Validate injected runtime boundaries without importing cloud SDKs."""

        if not isinstance(self.processor, EventProcessor):
            raise TypeError("processor must expose process(event, image_loader)")
        if not callable(self.source_loader):
            raise TypeError("source_loader must be callable")

    def handle(self, event: Mapping[str, Any] | Any) -> Any:
        """Handle one framework CloudEvent through the shared processor."""

        return handle_finalized_cloud_event(
            event,
            processor=self.processor,
            source_loader=self.source_loader,
        )

    __call__ = handle


def _required_environment(environ: Mapping[str, str], name: str) -> str:
    """Return one non-empty, narrowly named runtime setting."""

    value = environ.get(name)
    if not isinstance(value, str) or not value.strip():
        raise CloudRuntimeConfigurationError(
            f"missing required cloud runtime setting: {name}"
        )
    return value.strip()


def _load_factory(specification: str, setting_name: str) -> Callable[[], Any]:
    """Load a zero-argument factory from a reviewed ``module:attribute`` value."""

    module_name, separator, attribute_name = specification.partition(":")
    if not separator or not module_name or not attribute_name:
        raise CloudRuntimeConfigurationError(
            f"{setting_name} must use module:callable syntax"
        )
    try:
        module = importlib.import_module(module_name)
        factory = getattr(module, attribute_name)
    except (ImportError, AttributeError) as exc:
        raise CloudRuntimeConfigurationError(
            f"cannot load {setting_name}={specification!r}: {exc}"
        ) from exc
    if not callable(factory):
        raise CloudRuntimeConfigurationError(
            f"{setting_name}={specification!r} does not name a callable"
        )
    return factory


def create_cloud_runtime(
    *,
    environ: Mapping[str, str] | None = None,
    services: Any | None = None,
    storage_client: Any | None = None,
    firestore_client: Any | None = None,
    processor: EventProcessor | None = None,
    source_loader: SourceObjectLoader | None = None,
) -> CloudEventRuntime:
    """Compose the optional Google Cloud runtime from explicit inputs/settings.

    Supplying ``processor`` and ``source_loader`` creates a dependency-free
    runtime, which is useful for tests and custom deployments.  Otherwise the
    following settings are read and no other application-specific environment
    variables are consulted:

    - ``SNOWMAKING_EVIDENCE_BUCKET`` (required)
    - exactly one of ``SNOWMAKING_REGISTRY_OBJECT`` (a content-addressed object
      in the evidence bucket) or ``SNOWMAKING_REGISTRY_PATH`` (local/testing)
    - ``SNOWMAKING_PROCESSING_SERVICES_FACTORY`` (required unless ``services``
      is injected; ``module:callable`` returning configured inference services)
    - ``SNOWMAKING_GCP_PROJECT`` (optional)
    - ``SNOWMAKING_FIRESTORE_DATABASE`` (optional)
    - ``SNOWMAKING_FIRESTORE_PREFIX`` (optional; defaults to ``snowmaking``)

    Credentials remain the concern of standard Google application-default
    authentication.  This factory never reads credential values itself.
    """

    if processor is not None or source_loader is not None:
        if processor is None or source_loader is None:
            raise CloudRuntimeConfigurationError(
                "processor and source_loader must be supplied together"
            )
        return CloudEventRuntime(processor, source_loader)

    settings = os.environ if environ is None else environ
    evidence_bucket = _required_environment(
        settings, "SNOWMAKING_EVIDENCE_BUCKET"
    )
    registry_object = settings.get("SNOWMAKING_REGISTRY_OBJECT") or None
    registry_path = settings.get("SNOWMAKING_REGISTRY_PATH") or None
    if (registry_object is None) == (registry_path is None):
        raise CloudRuntimeConfigurationError(
            "configure exactly one of SNOWMAKING_REGISTRY_OBJECT or "
            "SNOWMAKING_REGISTRY_PATH"
        )
    project = settings.get("SNOWMAKING_GCP_PROJECT") or None
    database = settings.get("SNOWMAKING_FIRESTORE_DATABASE") or None
    prefix = settings.get("SNOWMAKING_FIRESTORE_PREFIX") or "snowmaking"

    if services is None:
        factory_specification = _required_environment(
            settings, "SNOWMAKING_PROCESSING_SERVICES_FACTORY"
        )
        services_factory = _load_factory(
            factory_specification, "SNOWMAKING_PROCESSING_SERVICES_FACTORY"
        )
        services = services_factory()
        if services is None:
            raise CloudRuntimeConfigurationError(
                "SNOWMAKING_PROCESSING_SERVICES_FACTORY returned no services"
            )

    try:
        from .adapters.cloud import FirestoreMetadataStore, GoogleCloudStorage
        from .processing import ImageProcessor
        from .registry import ConfigurationRegistry
    except CloudRuntimeConfigurationError:
        raise
    except Exception as exc:
        raise CloudRuntimeConfigurationError(
            f"cannot construct cloud runtime: {type(exc).__name__}: {exc}"
        ) from exc

    try:
        evidence_storage = GoogleCloudStorage(
            evidence_bucket,
            client=storage_client,
            project=project,
        )
        if registry_object is not None:
            raw_registry = evidence_storage.get_bytes(registry_object)
            payload = json.loads(raw_registry)
            if not isinstance(payload, Mapping):
                raise ValueError("registry root must be an object")
            registry = ConfigurationRegistry.from_dict(payload)
        else:
            registry = ConfigurationRegistry.load(Path(registry_path))
        metadata = FirestoreMetadataStore(
            client=firestore_client,
            project=project,
            database=database,
            collection_prefix=prefix,
        )
    except Exception as exc:
        raise CloudRuntimeConfigurationError(
            f"cannot load cloud adapters or registry: {type(exc).__name__}: {exc}"
        ) from exc
    shared_processor = ImageProcessor(
        metadata=metadata,
        evidence_storage=evidence_storage,
        registry=registry,
        services=services,
    )

    def load_exact_generation(event: FinalizedObjectEvent) -> bytes:
        return evidence_storage.get_source_bytes(
            event.bucket,
            event.object_name,
            event.generation,
        )

    return CloudEventRuntime(shared_processor, load_exact_generation)


def _runtime_from_environment(
    environ: Mapping[str, str] | None = None,
) -> CloudEventRuntime:
    """Load a custom runtime factory or use the standard cloud composition."""

    settings = os.environ if environ is None else environ
    runtime_factory_specification = settings.get("SNOWMAKING_RUNTIME_FACTORY")
    if runtime_factory_specification:
        factory = _load_factory(
            runtime_factory_specification, "SNOWMAKING_RUNTIME_FACTORY"
        )
        runtime = factory()
        if not isinstance(runtime, CloudEventRuntime):
            raise CloudRuntimeConfigurationError(
                "SNOWMAKING_RUNTIME_FACTORY must return CloudEventRuntime"
            )
        return runtime
    return create_cloud_runtime(environ=settings)


_runtime_lock = threading.Lock()
_cached_runtime: CloudEventRuntime | None = None


def functions_framework_entrypoint(event: Mapping[str, Any] | Any) -> Any:
    """Functions Framework/Eventarc entrypoint with lazy runtime composition.

    Functions Framework imports this module and targets this callable; the
    framework package itself is not imported here.  A configured runtime is
    cached per Cloud Run instance after its first invocation.
    """

    global _cached_runtime
    if _cached_runtime is None:
        with _runtime_lock:
            if _cached_runtime is None:
                _cached_runtime = _runtime_from_environment()
    result = _cached_runtime.handle(event)
    to_dict = getattr(result, "to_dict", None)
    return to_dict() if callable(to_dict) else result


cloud_event_entrypoint = functions_framework_entrypoint
"""Short deployment-target alias for :func:`functions_framework_entrypoint`."""


__all__ = [
    "CloudEventRuntime",
    "CloudRuntimeConfigurationError",
    "EventProcessor",
    "SourceObjectLoader",
    "cloud_event_entrypoint",
    "create_cloud_runtime",
    "functions_framework_entrypoint",
    "handle_finalized_cloud_event",
]
