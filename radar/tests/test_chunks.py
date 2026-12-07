from app.chunks import ordered_complete_chunks


def test_accepts_complete_ordered_volume() -> None:
    assert ordered_complete_chunks(["KTLX/1/scan-003-I", "KTLX/1/scan-001-S", "KTLX/1/scan-002-I", "KTLX/1/scan-004-E"]) == ["KTLX/1/scan-001-S", "KTLX/1/scan-002-I", "KTLX/1/scan-003-I", "KTLX/1/scan-004-E"]


def test_rejects_partial_or_gapped_volume() -> None:
    assert ordered_complete_chunks(["KTLX/1/scan-001-S", "KTLX/1/scan-003-E"]) is None
    assert ordered_complete_chunks(["KTLX/1/scan-001-S", "KTLX/1/scan-002-I"]) is None
