"""LCAPA-525: source-bound same-order callback amendment corrections are module independent."""
import copy

import pytest
from forge_factory.lrtx import swe3_design as design


def fixture(family, mode="DMA"):
    op=f"HAL_{family}_{mode}_DeInit"
    selector=f"USE_HAL_{family}_REGISTER_CALLBACKS"
    guard_alias=f"USE_{family}_REGISTER_CALLBACKS"
    callback=f"HAL_{family}_{mode}_MspDeInit"
    hook_alias=f"HAL_{family}_MspDeInit"
    member=f"h->{mode}_MspDeInitCallback"
    code={"locator":op+":L10-L20","text":f"""
#if ({selector} == 1)
  if ({member} == NULL)
  {{
    {member} = {callback};
  }}
  {member}(h);
#else
  {callback}(h);
#endif
"""}
    row={"form":"complex","condition":f"where initialised, if {guard_alias} == 1 and {member} is NULL",
         "response":f"assign the weak default {hook_alias} to {member} before invoking it",
         "oracle":f"In a build with {guard_alias} == 1 assert that {member} becomes {hook_alias} and that {hook_alias}(h) runs.",
         "authority":"Approved architecture scenario and delivered source.", "requirements":["USWR-1"]}
    draft={"items":[row]}
    errors=[f"SWE3_VENDOR_IDENTIFIER:{name}:use the exact sealed C or architecture identifier" for name in (hook_alias,guard_alias)]
    expected=design.bind_draft_uspec_identifiers(draft,{hook_alias:callback,guard_alias:selector})
    return op,code,draft,errors,expected


@pytest.mark.parametrize("family,mode",[("SPI","DMA"),("ADC","IT"),("USART","TX")])
def test_native_amendment_reuses_sealed_callback_and_guard_bindings(family,mode):
    op,code,draft,issues,expected=fixture(family,mode)
    original=copy.deepcopy(draft)
    assert design.bound_amendment_source_aliases(op,code,draft,issues)==expected
    assert draft==original
    assert all(expected["items"][0][field]==draft["items"][0][field] for field in ("authority","requirements","form"))


@pytest.mark.parametrize("fault",["wrong_locator","ambiguous_assignment","preinstalled","extra_issue","authority","already_exists","wrong_oracle","wrong_branch","bare_defined","disabled_guard","compound_source_guard","duplicated_guard","disjunctive_condition","negated_member","negated_response","mixed_oracle","negative_oracle_guard"])
def test_scoped_amendment_never_guesses_or_changes_protected_fields(fault):
    op,code,draft,issues,_=fixture("I2C")
    if fault=="wrong_locator":
        code["locator"]="different:L10-L20"
    elif fault=="ambiguous_assignment":
        branch=code["text"].split("\n#else")[0]
        code["text"]=code["text"].replace("\n#else",branch.partition("\n")[2].partition("\n")[2]+"\n#else")
    elif fault=="preinstalled":
        draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("is NULL","is not NULL")
    elif fault=="extra_issue":
        issues.append("SWE3_USPEC_FORM:complex:unrelated finding")
    elif fault=="authority":
        draft["items"][0]["authority"]+=" HAL_I2C_MspDeInit"
    elif fault=="already_exists":
        code["support"]=[{"text":"void HAL_I2C_MspDeInit(void);"}]
    elif fault=="wrong_oracle":
        draft["items"][0]["oracle"]="HAL_I2C_MspDeInit was mentioned without a member assignment oracle."
    elif fault=="wrong_branch":
        code["text"]=code["text"].replace("== 1","== 0",1)
    elif fault=="bare_defined":
        draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("== 1","is defined")
    elif fault=="disabled_guard":
        draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("== 1","== 0")
    elif fault=="compound_source_guard":
        code["text"]=code["text"].replace("== 1)","== 1) || OTHER",1)
    elif fault=="duplicated_guard":
        code["text"]+=code["text"]
    elif fault=="disjunctive_condition":
        draft["items"][0]["condition"]+=" or another case"
    elif fault=="negated_member":
        draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("and h->DMA_MspDeInitCallback is NULL","and not (h->DMA_MspDeInitCallback is NULL)")
    elif fault=="negated_response":
        draft["items"][0]["response"]="do not "+draft["items"][0]["response"]
    elif fault=="mixed_oracle":
        draft["items"][0]["oracle"]+=" Also verify the disabled branch."
    elif fault=="negative_oracle_guard":
        draft["items"][0]["oracle"]=draft["items"][0]["oracle"].replace("== 1","== 0")
    assert design.bound_amendment_source_aliases(op,code,draft,issues) is None


def test_guard_only_requires_exact_selected_condition():
    op, code, draft, issues, _ = fixture("ADC")
    alias = "HAL_ADC_MspDeInit"
    canonical = "HAL_ADC_DMA_MspDeInit"
    row = draft["items"][0]
    for field in ("response", "oracle"):
        row[field] = row[field].replace(alias, canonical)
    guard_issue = issues[1:]
    assert design.bound_amendment_source_aliases(op, code, draft, guard_issue)
    oracle = row["oracle"]
    for ambiguous in ("== 1 + 1", "== 1 or OTHER", "== 1 and not OTHER"):
        row["oracle"] = oracle.replace("== 1", ambiguous)
        assert design.bound_amendment_source_aliases(op, code, draft, guard_issue) is None
    row["oracle"] = oracle
    row["condition"] = row["condition"].replace("== 1", "is defined")
    assert design.bound_amendment_source_aliases(op, code, draft, guard_issue) is None
