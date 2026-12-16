"""Reproduce the unbound callback-configuration identifier in a DMA specification."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "the SWE.3 author has to rewrite a DMA obligation to correct a callback macro already bound by delivered code"


def affected(family):
    correct = f"USE_HAL_{family}_REGISTER_CALLBACKS"
    wrong = f"USE_{family}_{family}_REGISTER_CALLBACKS"
    callback = f"{family}_TransferComplete"
    bad_callback = callback.lower()
    code = {"text": f"handle->XferCpltCallback = {callback};",
            "support": [{"text": f"#if {correct}\nnotify_application(handle);\n#endif"}]}
    bind = getattr(design, "callback_identifier_bindings", None)
    if bind is None:
        return True
    observation = f"Use {bad_callback} on completion when {wrong} == 1."
    assert bind(code, observation) == {wrong: correct, bad_callback: callback}
    assert bind({**code, "support": []}, observation) == {bad_callback: callback}
    assert not bind(code, f"Use {callback} on completion when {correct} == 1.")
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
