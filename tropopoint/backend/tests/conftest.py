class FakeCache:
    """In-memory stand-in for the blob store, shared by the suites that exercise caching."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}

    def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    def put(self, key: str, value: bytes, content_type: str) -> None:
        self.store[key] = value
