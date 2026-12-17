"""Reproduce an unresolved default spy in the preinstalled callback case."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a SWE.3 preinstalled callback oracle cannot bind its separate default spy to the delivered hook"


def affected(family):
    operation = f"HAL_{family}_Capture_DeInit"
    symbol = f"HAL_{family}_Capture_MspDeInit"
    unknown = f"HAL_{family}_MspInInit"
    selector = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    field = "h->Capture_MspDeInitCallback"
    code = (f"void {operation}(Handle * h) {{\n#if ({selector} == 1)\n"
            f" if ({field} == NULL) {{ {field} = {symbol}; }}\n"
            f" {field}(h);\n#else\n {symbol}(h);\n#endif\n}}")
    row = {"form": "when", "condition": f"{selector} is defined as 1 and {field} is not NULL",
           "response": f"call the application-provided {field}(h)",
           "authority": "Delivered implementation of the callback registration branch.",
           "oracle": f"Pre-install a distinct application override as {field}; the default {unknown} spy recorded none."}
    repaired = design.registered_hook_bindings(operation, row, code)
    if not repaired:
        return True
    assert repaired == {unknown: symbol}
    assert not design.registered_hook_bindings(operation, {**row, "oracle": row["oracle"].replace("Pre-install", "Observe")}, code)
    assert not design.registered_hook_bindings(operation, {**row, "oracle": row["oracle"].replace("recorded none", "recorded one")}, code)
    assert not design.registered_hook_bindings(operation, {**row, "response": f"call the application-provided {field}(h) and {unknown}"}, code)
    assert not design.registered_hook_bindings(operation, row, code.replace(f"{field} = {symbol}", f"{field} = other"))
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
