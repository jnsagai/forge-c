"""RPR-527: a source-proven unselected assertion-enabled variant must remain applicability."""
import copy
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
    row={"form":"if","requirements":[],"condition":"assert_param is compiled as the USE_FULL_ASSERT variant and handle->Instance is not permitted",
         "response":"call assert_failed(__FILE__, __LINE__) and abort before any return",
         "oracle":"In an assertion-enabled build call with an invalid instance; assert assert_failed(__FILE__, __LINE__) is called.",
         "authority":"delivered sources"}
    return row,material

ok=True
for module in ("SPI","ADC","USART"):
    row,material=fixture(module)
    before=copy.deepcopy(row)
    result=design.unsupported_assertion_variant(row,material)
    ok=ok and bool(result and result["parent"]==f"SC_{module}_01" and result["source"].endswith("#assert_param:L4-L4") and row==before)
row,material=fixture("ADC")
row["oracle"]="In an assertion-enabled build call DeInit with an Instance not in the secure-state IS_ADC_INSTANCE list; assert assert_failed(__FILE__, __LINE__) is called and the process aborts, so DeInit never returns."
ok=ok and bool(design.unsupported_assertion_variant(row,material))
for fault in ("parent","enabled","extra","direct","no_macro","mixed_oracle","wrong_called_operation","wrong_predicate"):
    row,material=fixture("I2C")
    if fault=="parent":row["requirements"]=["SWR-01"]
    if fault=="enabled":material["assertions"]["assert_param_effect"]="CHECK_SELECTED_DEFINITION"
    if fault=="extra":row["response"]+=" and return HAL_ERROR"
    if fault=="direct":material["code"]["text"]+="\nassert_failed(__FILE__, __LINE__);"
    if fault=="no_macro":material["code"]["support"].pop(0)
    if fault=="mixed_oracle":row["oracle"]+=" In the approved build call with a valid instance and assert HAL_OK is returned."
    if fault=="wrong_called_operation":row["oracle"]="In an assertion-enabled build call Other with an invalid instance; assert assert_failed(__FILE__, __LINE__) is called and the process aborts, so Other never returns."
    if fault=="wrong_predicate":row["oracle"]=row["oracle"].replace("an invalid instance","an Instance not in the secure-state IS_OTHER_INSTANCE list")
    if design.unsupported_assertion_variant(row,material) is not None:
        raise RuntimeError("unsafe applicability classification: "+fault)
if not ok:
    print("SYMPTOM_PRESENT:UNSELECTED_ASSERTION_VARIANT_AMENDMENT")
    raise SystemExit(1)
print("SYMPTOM_ABSENT")

