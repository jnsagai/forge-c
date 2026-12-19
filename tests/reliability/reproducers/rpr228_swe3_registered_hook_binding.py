"""Reproduce an unresolved default hook in the enabled registration branch."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a SWE.3 registered callback alias does not reach the exact source-name repair"


def affected(family):
    operation = f"HAL_{family}_Capture_DeInit"
    symbol = f"HAL_{family}_Capture_MspDeInit"
    alias = f"HAL_{family}_MspDeInit"
    selector = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    member = "Capture_MspDeInitCallback"
    code = (f"void {operation}(Handle * h) {{\n#if ({selector} == 1)\n"
            f" if (h->{member} == NULL) {{ h->{member} = {symbol}; }}\n"
            f" h->{member}(h);\n#else\n {symbol}(h);\n#endif\n}}")
    row = {"form": "when", "condition": f"{selector} is defined as 1 and h->{member} is NULL",
           "response": f"assign {alias} to h->{member} and call h->{member}(h)",
           "authority": "Delivered implementation of the callback registration branch.",
           "oracle": f"Put a spy on the default {alias} and verify the callback points to {alias}."}
    binding = getattr(design, "registered_hook_bindings", None)
    if binding is None:
        return True
    assert binding(operation, row, code) == {alias: symbol}
    assert not binding(operation, {**row, "condition": row["condition"].replace(" 1 ", " 0 ")}, code)
    assert not binding(operation, {**row, "condition": row["condition"].replace("is NULL", "is not NULL")}, code)
    assert not binding(operation, row, code.replace(f"h->{member}(h)", f"h->{member}(other)"))
    assert not binding(operation, row, code.replace(f"h->{member} = {symbol}", f"h->{member} = other"))
    assert not binding(operation, {**row, "oracle": "Observe the general application override."}, code)
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
