"""RPR-526: a reference-only failure of a single amended item must produce a bounded nested retry."""
import copy
from pathlib import Path
from tempfile import TemporaryDirectory
from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks

def run(module, root):
    schema=tasks.obj(items=tasks.array(tasks.obj(form=tasks.TEXT, condition=tasks.TEXT, response=tasks.TEXT,
                                               authority=tasks.TEXT, oracle=tasks.TEXT,
                                               requirements=tasks.array(tasks.TEXT)), minimum=1))
    original={"items":[{"form":"if","condition":"valid input","response":"return the declared status",
                       "authority":"bad citation","oracle":"bad reference","requirements":[f"SWR-{module}-01"]}]}
    source=f"software/{module.lower()}.c#{module}_Operation:L1-L10"
    scoped={"items":[{"authority":source,"oracle":f"Observe the existing result at {source}."}]}
    accepted={"items":[{**original["items"][0],**scoped["items"][0]}]}
    runner=object.__new__(tasks.TaskRunner)
    runner.ws,runner.run,runner.previous=root/"workspace",root/"detail",None
    runner.context,runner.gateway=32768,"http://127.0.0.1"
    runner.roles,runner.intake={"author":"fixture"},{}
    runner.draft_recovery=None
    tasks.structured.skill=lambda role:{"sha256":"skill"}
    packets=[]
    def packet(**kwargs):
        packets.append(copy.deepcopy(kwargs))
        return {"accounting":{"estimated_prompt_tokens":100},"input_hash":f"packet-{len(packets)}",
                "output_schema":kwargs["output_schema"]}
    tasks.structured.packet=packet
    calls=[]
    def model(p,**kwargs):
        calls.append(kwargs)
        if len(calls)==1:return {"doc":original,"errors":[]}
        nested=p["output_schema"]["properties"]["items"]
        bounded=nested.get("maxItems")==1 and set(nested["items"]["properties"])=={"authority","oracle"}
        return {"doc":scoped if bounded else accepted,"errors":[]}
    tasks.structured.call=model
    def verify(doc):
        if doc==accepted:return []
        if doc!=original:raise RuntimeError("unexpected verifier input")
        return ["SWE3_USPEC_AUTHORITY_UNRESOLVED:bad citation","SWE3_USPEC_ORACLE_REFERENCE:bad reference"]
    retry=getattr(design,"amendment_reference_retry_fields",lambda draft,issues:())
    result=runner.perform("author",f"amend-uspec-{module}-1","Correct the assigned obligation.",[],schema,verify,
                          retry_fields=retry)
    nested=packets[1]["output_schema"]["properties"]["items"]
    bounded=nested.get("maxItems")==1 and set(nested["items"]["properties"])=={"authority","oracle"}
    return (len(calls)==2 and bounded and calls[1].get("timeout")==tasks.SCOPED_AUTHOR_REPAIR_TIMEOUT
            and packets[1]["output_reserve"]==1500 and result["answer"]==accepted)

with TemporaryDirectory() as work:
    results=[run(module,Path(work)/module) for module in ("SPI","ADC")]
if not all(results):
    print("SYMPTOM_PRESENT:REFERENCE_ONLY_AMENDMENT_RETRY_SCOPE")
    raise SystemExit(1)
print("SYMPTOM_ABSENT")

