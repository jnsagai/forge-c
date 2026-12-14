"""Reproduce missing binding for the default callback identified by a test spy."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a SWE.3 default callback alias lacks a scoped repair from the delivered registration branch"


def affected(family):
    operation = f"HAL_{family}_Capture_DeInit"
    exact = f"HAL_{family}_Capture_MspDeInit"
    alias = f"HAL_{family}_MspDeInit"
    observed = f"HAL_{family}_MspInInit"
    flag = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    code = (f"void {operation}(Handle * h) {{\n#if ({flag} == 1)\n"
            f" h->Capture_MspDeInitCallback(h);\n#else\n {exact}(h);\n#endif\n}}")
    row = {"form": "when", "condition": f"{flag} is defined as 0",
           "response": f"invoke the default {alias}(h) as the platform de-init hook",
           "authority": f"Delivered implementation, default {alias}.",
           "oracle": f"Install a spy on the default {alias}. Assert the spy recorded exactly one call to the default {observed}(h)."}
    binding = getattr(design, "default_hook_bindings", None)
    if binding is None:
        return True
    assert binding(operation, row, code) == {alias: exact, observed: exact}
    assert not binding(operation, {**row, "condition": row["condition"].replace(" 0", " 1")}, code)
    assert not binding(operation, row, code.replace(f"{exact}(h)", f"{exact}(other)"))
    assert not binding(operation, row, code.replace("#else\n", "#elif APPLICATION_VARIANT\n"))
    assert not binding(operation, {**row, "oracle": row["oracle"].replace("recorded exactly one", "never recorded a")}, code)
    assert not binding(operation, {**row, "oracle": row["oracle"].replace(f"spy on the default {alias}", "spy on a helper")}, code)
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
