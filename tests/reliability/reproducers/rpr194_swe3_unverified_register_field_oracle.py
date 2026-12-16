"""Reproduce an independently approved specification with the wrong register field mask."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a prior SWE.3 approval retains an oracle with a physical field mask contradicted by the sealed sources"


def affected(family, root):
    register = f"{family}_CTRL"
    symbol = f"{register}_FIELD"
    helper = f"{family}_ApplyConfiguration"
    source, manual, header = "driver.c", "inputs/RM-test.md", "inputs/device.h"
    call = f"{helper}(handle, config);"
    declaration = f"return_t {family}_Configure(Handle *handle, const Config *config) {{ {call} }}"
    definition = (f"static void {helper}(Handle *handle, const Config *config) {{\n"
                  "value = handle->Instance->CTRL;\n"
                  f"value &= ~{symbol}; value |= config->Setting;\n"
                  "handle->Instance->CTRL = value;\n}")
    files = {
        source: f"{declaration}\n{definition}\n",
        manual: f"#### 1.1 Control ({register})\nAddress offset: 0x10\nBits 12, 6, 4 FIELD[2:0]: selection\n",
        header: f"#define {symbol}_Pos (4UL)\n#define {symbol}_Msk (0x105UL << {symbol}_Pos)\n#define {symbol} {symbol}_Msk\n",
    }
    digests = {name: sha256(value.encode()).hexdigest() for name, value in files.items()}
    for name, value in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(value)
    bundle = {"source": root, "files": digests, "delivery": {"files": [{"path": header, "sha256": digests[header]}]}}
    excerpt = {"path": source, "locator": f"{family}_Configure:L1-L1", "text": declaration}
    old = {"oracle": f"In {helper}, (handle->Instance->CTRL & 0x70U) equals config->Setting."}
    check = getattr(design, "register_field_oracles", None)
    if check is None:
        return True
    (claim,) = check(bundle, excerpt, old)
    assert claim["symbol"] == symbol and claim["expected_mask"] == "0x00001050"
    revised = {"oracle": old["oracle"].replace("0x70U", "0x00001050U")}
    assert all(row["correct"] for row in check(bundle, excerpt, revised))
    assert not check(bundle, excerpt, {"oracle": old["oracle"].replace("config->Setting", "different->Setting")})
    return claim["correct"]


if __name__ == "__main__":
    with TemporaryDirectory() as directory:
        observations = [affected(family, Path(directory) / family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
