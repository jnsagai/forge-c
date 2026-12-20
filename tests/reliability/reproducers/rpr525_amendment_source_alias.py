"""RPR-525: source-bound callback and guard alias correction in a single amendment."""
import copy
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
    issues=[f"SWE3_VENDOR_IDENTIFIER:{name}:use the exact sealed C or architecture identifier" for name in (hook_alias,guard_alias)]
    expected=design.bind_draft_uspec_identifiers(draft,{hook_alias:callback,guard_alias:selector})
    return op,code,draft,issues,expected

bind=getattr(design,"bound_amendment_source_aliases",lambda op,code,draft,issues:None)
ok=True
for module,mode in (("SPI","DMA"),("ADC","IT"),("USART","TX")):
    op,code,draft,issues,expected=fixture(module,mode)
    before=copy.deepcopy(draft)
    ok=ok and bind(op,code,draft,issues)==expected and draft==before
for fault in ("wrong_locator","preinstalled","extra_issue","authority","already_exists","wrong_oracle","wrong_branch","bare_defined","disabled_guard","compound_source_guard","duplicated_guard","negated_member","negated_response","mixed_oracle","negative_oracle_guard"):
    op,code,draft,issues,_=fixture("I2C")
    if fault=="wrong_locator":code["locator"]="different:L10-L20"
    if fault=="preinstalled":draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("is NULL","is not NULL")
    if fault=="extra_issue":issues.append("SWE3_USPEC_FORM:complex:unrelated finding")
    if fault=="authority":draft["items"][0]["authority"]+=" HAL_I2C_MspDeInit"
    if fault=="already_exists":code["support"]=[{"text":"void HAL_I2C_MspDeInit(void);"}]
    if fault=="wrong_oracle":draft["items"][0]["oracle"]="HAL_I2C_MspDeInit was mentioned without a member assignment oracle."
    if fault=="wrong_branch":code["text"]=code["text"].replace("== 1","== 0",1)
    if fault=="bare_defined":draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("== 1","is defined")
    if fault=="disabled_guard":draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("== 1","== 0")
    if fault=="compound_source_guard":code["text"]=code["text"].replace("== 1)","== 1) || OTHER",1)
    if fault=="duplicated_guard":code["text"]+=code["text"]
    if fault=="negated_member":draft["items"][0]["condition"]=draft["items"][0]["condition"].replace("and h->DMA_MspDeInitCallback is NULL","and not (h->DMA_MspDeInitCallback is NULL)")
    if fault=="negated_response":draft["items"][0]["response"]="do not "+draft["items"][0]["response"]
    if fault=="mixed_oracle":draft["items"][0]["oracle"]+=" Also verify the disabled branch."
    if fault=="negative_oracle_guard":draft["items"][0]["oracle"]=draft["items"][0]["oracle"].replace("== 1","== 0")
    if bind(op,code,draft,issues) is not None:raise RuntimeError("unsafe alias correction: "+fault)
op,code,draft,issues,_=fixture("ADC")
row=draft["items"][0]
for field in ("response","oracle"):
    row[field]=row[field].replace("HAL_ADC_MspDeInit","HAL_ADC_DMA_MspDeInit")
guard_only=issues[1:]
ok=ok and bool(bind(op,code,draft,guard_only))
oracle=row["oracle"]
for ambiguous in ("== 1 + 1","== 1 or OTHER","== 1 and not OTHER"):
    row["oracle"]=oracle.replace("== 1",ambiguous)
    if bind(op,code,draft,guard_only) is not None:raise RuntimeError("unsafe guard-only oracle")
if not ok:
    print("SYMPTOM_PRESENT:SOURCE_ALIAS_AMENDMENT_ROUTING")
    raise SystemExit(1)
print("SYMPTOM_ABSENT")
