"""Reproduce a broad USPEC repair for a digest mistakenly copied from packet metadata."""

from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks


SIGNATURE = "the SWE.3 author has to rewrite an obligation to remove a metadata digest misattributed to a C citation"


def affected(family):
    operation = f"HAL_{family}_Init"
    code = {"path": "software/driver.c", "locator": f"{operation}:L10-L14",
            "text": "source excerpt", "sha256": "8" * 64}
    metadata = tasks.source("unit-and-operation", {"name": operation})
    locator = f"driver.c#{operation}:L12-L13"
    raw = f"{locator} (sha256 {metadata['sha256'][:12]}); allocated requirement SWR-003."
    try:
        design.bind_authority_digests(raw, code)
    except ValueError as exc:
        assert str(exc).startswith("SWE3_USPEC_AUTHORITY_DIGEST_UNRESOLVED:")
    else:
        raise AssertionError("an unrelated digest cannot verify a C citation")
    fix = getattr(design, "remove_misattributed_packet_digest", None)
    if fix is None:
        return True
    expected = f"{locator}; allocated requirement SWR-003."
    authority = fix(raw, code, [metadata])
    assert authority == expected and design.bind_authority_digests(authority, code) == authority
    assert fix(raw, code, []) == raw
    correct = raw.replace(metadata["sha256"][:12], code["sha256"][:12])
    assert fix(correct, code, [metadata]) == correct
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
