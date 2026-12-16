"""Reproduce a generic retry instruction when a sealed C name is uniquely identifiable."""

from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.common import sha256_file
from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a SWE.3 vendor case mismatch omits the unique exact delivered spelling from its repair instruction"


def affected(family):
    op = f"HAL_{family}_Start"
    exact, alias = f"HAL_{family}_IC_MspInit", f"HAL_{family}_ic_MspInit"
    with TemporaryDirectory() as temporary:
        root = Path(temporary)
        path = root / "driver.c"
        path.write_text(f"void {exact}(void) {{}}\n")
        bundle = {"source": root, "delivery": {"files": [{"path": path.name, "sha256": sha256_file(path)}]}}
        previous, = design.vendor_identifier_issues(bundle, op, {"ownership": alias})
        assert not design.vendor_identifier_issues(bundle, op, {"ownership": exact})
        with path.open("a") as source:
            source.write(f"void HAL_{family}_Ic_MspInit(void) {{}}\n")
        bundle["delivery"]["files"][0]["sha256"] = sha256_file(path)
        ambiguous, = design.vendor_identifier_issues(bundle, op, {"ownership": alias})
        assert exact not in ambiguous
    return exact not in previous


if __name__ == "__main__":
    results = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(results)) == 1
    if results[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
