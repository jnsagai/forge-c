"""Check that an incomplete response fence cannot become normative specification text."""

from forge_factory.lrtx import swe3_design as design


SIGNATURE = "a trailing JSON fence fragment passes SWE.3 unit specification validation"


def affected(family):
    operation = f"HAL_{family}_Configure"
    item = {"form": "unconditional", "condition": "", "response": "apply the configuration values {1, 2}",
            "oracle": "Read the active configuration.", "authority": "delivered operation", "requirements": []}

    def issues(fields):
        return design.specification_issues(operation, set(), {"items": [design.spec_item(operation, fields)]})

    assert not issues(item)
    assert issues({**item, "response": "apply the configuration},{"})[0].startswith("SWE3_USPEC_RESPONSE_DELIMITER:")
    result = issues({**item, "response": "apply the verified configuration}}```json{"})
    if not result:
        return True
    assert [issue.split(":")[0] for issue in result] == ["SWE3_USPEC_RESPONSE_DELIMITER"]
    return False


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
