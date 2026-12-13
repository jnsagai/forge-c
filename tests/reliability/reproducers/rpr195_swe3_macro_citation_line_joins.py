"""Reproduce unnecessary inspection retries for exact C macro citations across physical lines."""

from forge_factory.lrtx import swe3_review as review, swe3_tasks as tasks


SIGNATURE = "the SWE.3 citation checker rejects an exact C macro fragment when the inspector omits a physical line join"


def affected(family):
    macro = f"IS_{family}_INSTANCE"
    text = (f"#define {macro}(instance) \\\n"
            f"  ((instance) == {family}_FIRST || \\\n"
            f"   (instance) == {family}_SECOND || \\\n"
            f"   (instance) == {family}_THIRD)")
    citation = f"(instance) == {family}_FIRST || \\ (instance) == {family}_SECOND || (instance) == {family}_THIRD"
    assert citation not in " ".join(text.split())
    if not hasattr(review, "continued_macro_sources"):
        return True
    sources = [tasks.source(f"vendor/driver.h#{macro}:L20-L23", text), tasks.source("notes", text)]
    definitions = review.continued_macro_sources(sources)
    resolve = review.quote_spans_macro_continuation
    assert not resolve(citation.replace("SECOND", "FOURTH"), definitions["E01"])
    assert not resolve(citation.replace("FIRST ||", "FIRST \\ ||"), definitions["E01"])
    assert not resolve(citation, definitions.get("E02"))
    return not resolve(citation, definitions["E01"])


if __name__ == "__main__":
    observations = [affected(family) for family in ("TIM", "SPI")]
    assert len(set(observations)) == 1
    if observations[0]:
        print(f"SYMPTOM_PRESENT:{SIGNATURE}")
        raise SystemExit(1)
    print("SYMPTOM_ABSENT")
