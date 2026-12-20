"""LCAPA-527: explicit unselected assertion build remains an applicability decision."""
import copy

import pytest
from forge_factory.lrtx import swe3_design as design


def fixture(module):
    path=f"inputs/vendor/include/{module.lower()}_conf.h"
    enabled={"path":path,"locator":"assert_param:L2-L2",
             "text":"#define assert_param(expr) ((expr) ? (void)0U : assert_failed(__FILE__, __LINE__))"}
    disabled={"path":path,"locator":"assert_param:L4-L4","text":"#define assert_param(expr) ((void)0U)"}
    material={"scenario":{"element":f"SC_{module}_01"},
              "assertions":{"assert_param_effect":"NO_OP","definition_conditions":{
                  f"{path}#{enabled['locator']}":[["ifdef","USE_FULL_ASSERT","then"]],
                  f"{path}#{disabled['locator']}":[["ifdef","USE_FULL_ASSERT","else"]]}},
              "code":{"locator":f"HAL_{module}_DeInit:L1-L2","text":f"assert_param(IS_{module}_INSTANCE(handle->Instance));\nreturn HAL_OK;",
                      "support":[enabled,disabled]}}
    row={"form":"if","requirements":[],"condition":f"assert_param is compiled as the USE_FULL_ASSERT variant and handle->Instance is not permitted",
         "response":"call assert_failed(__FILE__, __LINE__) and abort before any return",
         "oracle":"In an assertion-enabled build call with an invalid instance; assert assert_failed(__FILE__, __LINE__) is called.",
         "authority":"delivered sources"}
    return row,material


@pytest.mark.parametrize("module",["SPI","ADC","USART"])
def test_unselected_explicit_assertion_variant_is_non_normative(module):
    row,material=fixture(module)
    before=copy.deepcopy(row)
    result=design.unsupported_assertion_variant(row,material)
    assert result and result["parent"]==f"SC_{module}_01"
    assert result["source"].endswith("#assert_param:L4-L4")
    assert "outside the approved build" in result["decision"]
    assert row==before


@pytest.mark.parametrize("fault",["direct_parent","selected","missing_enabled","ambiguous_enabled","wrong_branch","extra_behavior","unbound_oracle","mixed_oracle","wrong_predicate","wrong_returned_operation","wrong_called_operation","unbound_called_operation","or_condition","direct_handler","missing_noop"])
def test_scope_refuses_unproven_or_supported_obligation(fault):
    row,material=fixture("I2C")
    if fault=="direct_parent":row["requirements"]=["SWR-01"]
    if fault=="selected":material["assertions"]["assert_param_effect"]="CHECK_SELECTED_DEFINITION"
    if fault=="missing_enabled":material["code"]["support"].pop(0)
    if fault=="ambiguous_enabled":material["code"]["support"].append(material["code"]["support"][0])
    if fault=="wrong_branch":material["assertions"]["definition_conditions"]={}
    if fault=="extra_behavior":row["response"]+=" and return HAL_ERROR"
    if fault=="unbound_oracle":row["oracle"]="Observe regular runtime output."
    if fault=="mixed_oracle":row["oracle"]+=" In the approved build call with a valid instance and assert HAL_OK is returned."
    if fault=="wrong_predicate":row["oracle"]=row["oracle"].replace("an invalid instance","an Instance not in the secure-state IS_OTHER_INSTANCE list")
    if fault=="wrong_returned_operation":row["oracle"]="In an assertion-enabled build call Init with an invalid instance; assert assert_failed(__FILE__, __LINE__) is called and the process aborts, so DeInit never returns."
    if fault=="wrong_called_operation":row["oracle"]="In an assertion-enabled build call Other with an invalid instance; assert assert_failed(__FILE__, __LINE__) is called and the process aborts, so Other never returns."
    if fault=="unbound_called_operation":
        material["code"].pop("locator")
        row["oracle"]="In an assertion-enabled build call DeInit with an invalid instance; assert assert_failed(__FILE__, __LINE__) is called."
    if fault=="or_condition":row["condition"]+=" or any valid input"
    if fault=="direct_handler":material["code"]["text"]+="\nassert_failed(__FILE__, __LINE__);"
    if fault=="missing_noop":material["code"]["support"].pop(1)
    assert design.unsupported_assertion_variant(row,material) is None



def test_explicit_cited_predicate_and_handler_only_oracle():
    row, material = fixture("ADC")
    row["oracle"] = ("In an assertion-enabled build call DeInit with an Instance not in the secure-state "
                     "IS_ADC_INSTANCE list; assert assert_failed(__FILE__, __LINE__) is called and "
                     "the process aborts, so DeInit never returns.")
    assert design.unsupported_assertion_variant(row, material)
