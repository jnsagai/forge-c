"""Regression for reference-only retries of an already authored single USPEC amendment."""
import copy
from pathlib import Path

import pytest

from forge_factory.lrtx import swe3_design as design, swe3_tasks as tasks


@pytest.mark.parametrize("module", ["SPI", "ADC"])
def test_reference_only_amendment_projects_nested_fields_and_preserves_meaning(tmp_path, monkeypatch, module):
    schema=tasks.obj(items=tasks.array(tasks.obj(form=tasks.TEXT, condition=tasks.TEXT, response=tasks.TEXT,
                                               authority=tasks.TEXT, oracle=tasks.TEXT,
                                               requirements=tasks.array(tasks.TEXT)), minimum=1))
    original={"items":[{"form":"if","condition":"valid input","response":"return the declared status",
                       "authority":"bad citation","oracle":"bad reference","requirements":[f"SWR-{module}-01"]}]}
    source=f"software/{module.lower()}.c#{module}_Operation:L1-L10"
    scoped={"items":[{"authority":source,"oracle":f"Observe the existing result at {source}."}]}
    accepted={"items":[{**original["items"][0],**scoped["items"][0]}]}
    runner=object.__new__(tasks.TaskRunner)
    runner.ws,runner.run,runner.previous=tmp_path/"workspace",tmp_path/"detail",None
    runner.context,runner.gateway=32768,"http://127.0.0.1"
    runner.roles,runner.intake={"author":"fixture"},{}
    runner.draft_recovery=None
    monkeypatch.setattr(tasks.structured,"skill",lambda role:{"sha256":"skill"})
    packets=[]
    def packet(**kwargs):
        packets.append(copy.deepcopy(kwargs))
        return {"accounting":{"estimated_prompt_tokens":100},"input_hash":f"packet-{len(packets)}",
                "output_schema":kwargs["output_schema"]}
    monkeypatch.setattr(tasks.structured,"packet",packet)
    model_calls=[]
    def model(p,**kwargs):
        model_calls.append(kwargs)
        if len(model_calls)==1:
            return {"doc":original,"errors":[]}
        assert p["output_schema"]["properties"]["items"]["maxItems"]==1
        assert set(p["output_schema"]["properties"]["items"]["items"]["properties"])=={"authority","oracle"}
        return {"doc":scoped,"errors":[]}
    monkeypatch.setattr(tasks.structured,"call",model)
    def verify(doc):
        if doc==accepted:return []
        assert doc==original
        return ["SWE3_USPEC_AUTHORITY_UNRESOLVED:bad citation","SWE3_USPEC_ORACLE_REFERENCE:bad reference"]
    result=runner.perform("author",f"amend-uspec-{module}-1","Correct the assigned obligation.",[],schema,verify,
                          retry_fields=design.amendment_reference_retry_fields)
    assert result["answer"]==accepted
    assert len(model_calls)==2 and model_calls[1]["timeout"]==tasks.SCOPED_AUTHOR_REPAIR_TIMEOUT
    assert packets[1]["output_reserve"]==1500
    assert accepted["items"][0]["condition"]==original["items"][0]["condition"]
    assert accepted["items"][0]["requirements"]==original["items"][0]["requirements"]


def test_nested_scope_rejects_extra_deleted_or_multiple_items():
    row={"condition":"ready","response":"do work","authority":"citation","oracle":"observe"}
    previous={"items":[row]}
    issues=["SWE3_USPEC_AUTHORITY_UNRESOLVED:bad"]
    fields=design.amendment_reference_retry_fields(previous,issues)
    assert fields==tasks.SingleItemRetryFields("items",("authority",))
    for reply in ({"items":[{"authority":"new","response":"changed"}]}, {"items":[]},
                  {"items":[{"authority":"new"},{"authority":"other"}]}, {"items":[{}]},
                  {"items":[{"authority":"new"}],"extra":True}):
        assert tasks.merge_scoped_retry(previous,reply,fields) is None
    assert tasks.merge_scoped_retry(previous,{"items":[{"authority":"new"}]},fields)=={"items":[{**row,"authority":"new"}]}
    assert design.amendment_reference_retry_fields({"items":[row,row]},issues)==()
    assert design.amendment_reference_retry_fields(previous,issues+["SWE3_USPEC_FORM:invalid"])==()
    assert tasks.merge_scoped_retry({"authority":"old","response":"keep"},{"authority":"new"},("authority",))=={"authority":"new","response":"keep"}
