"""Original native operation-checkpoint custody and M0 receipt reuse."""
import hashlib
import base64
from pathlib import Path
import pytest
from forge_factory.afo import exp001_replay as X
from forge_factory.afo.durable import Refused, immutable_json, canonical, digest
from forge_factory.lrtx.swe2_acceptance import identity


def envelope(order,unit,op,receipt,aggregate=False):
    body={'order':order['order_sha256'],'scope':unit['id'] if aggregate else f"{unit['id']}-{op}",
          'step':'contracts' if aggregate else 'operation-contract','evidence':{op:receipt} if aggregate else receipt}
    return {**body,'sha256':identity(body)}


@pytest.mark.parametrize('name', ['driver_Read','UnknownFamily_Set'])
def test_original_operation_checkpoint(tmp_path,name):
    order={'order_sha256':'a'*64}; unit={'id':'SWU-LL-X','operations':[{'operation':name}]}
    receipt={'answer':{'value':'source receipt'},'receipt_sha256':'b'*64}
    source=tmp_path/'old'; (source/'stages').mkdir(parents=True)
    filename=f'unit-{unit["id"]}-{name}-operation-contract.json'
    native=envelope(order,unit,name,receipt)
    immutable_json(source/'stages'/filename,native)
    result,binding=X.historical_contract(tmp_path/'new','WO',source,order,unit,name)
    assert result==receipt and Path(binding['copy']).name==filename
    copy=tmp_path/'new'/binding['copy']; assert copy.read_bytes()==canonical(native)
    assert X.contract_checkpoint_receipt(native,order,unit,name,filename)==receipt
    assert X.historical_contract(tmp_path/'new','WO',source,order,unit,name)==(result,binding)


def test_aggregate_preferred_but_corruption_never_falls_back(tmp_path):
    op='Read';order={'order_sha256':'a'*64}; unit={'id':'U','operations':[{'operation':op}]}
    source=tmp_path/'old';(source/'stages').mkdir(parents=True)
    raw=envelope(order,unit,op,{'receipt':'original'},True)
    immutable_json(source/'stages/unit-U-contracts.json',raw)
    immutable_json(source/'stages/unit-U-Read-operation-contract.json',envelope(order,unit,op,{'receipt':'other'}))
    out,binding=X.historical_contract(tmp_path/'new','WO',source,order,unit,op)
    assert out=={'receipt':'original'} and binding['copy'].endswith('unit-U-contracts.json')
    bad={**raw,'order':'wrong'}
    (source/'stages/unit-U-contracts.json').unlink();immutable_json(source/'stages/unit-U-contracts.json',bad)
    with pytest.raises(Refused,match='SCORING_INPUT_DESIGN_CHANGED'):
        X.historical_contract(tmp_path/'fresh','WO',source,order,unit,op)


def test_missing_original_is_explicit(tmp_path):
    with pytest.raises(Refused,match='SCORING_INPUT_DESIGN_MISSING'):
        X.historical_contract(tmp_path/'new','WO',tmp_path/'old',{'order_sha256':'a'}, {'id':'U','operations':[{'operation':'Read'}]},'Read')


@pytest.mark.parametrize('changed', [None,'item','note','design','checkpoint','capture'])
def test_existing_m0_measurement_requires_exact_evidence(tmp_path,monkeypatch,changed):
    row={'op':'Read','file':'cap.json','capture_sha256':'c'*64}; note={'result':'VALID'}; capture={'reply':{'text':'same reply'}}
    variant=b'verified variant'
    item={'schema':X.M0_SCHEMA,**row,'r1_verified':True,'r6_verified':True,'note_sha256':digest(note),
          'answer_only_text_sha256':hashlib.sha256(b'same reply').hexdigest(),'code':'ELIGIBLE','measured_input':200,
          'variant_body_b64':base64.b64encode(variant).decode(),'variant_body_sha256':hashlib.sha256(variant).hexdigest(),
          'span_c':[1,2],'span_v':[1,2],'answer_only_tokens':5,'h9':{'capture_sha256':'e'*64,'measured_input':100}}
    root=tmp_path; design=root/'design.json';design.write_bytes(b'design'); ck={'sha256':'d'*64}
    sha=immutable_json(root/'prior-m0/WO'/f'{row["capture_sha256"]}.json',item)
    reused={'binding':'f'*64,'approval_sha256':'a'*64,'items':{row['capture_sha256']:{'item_sha256':sha,'design_sha256':hashlib.sha256(b'design').hexdigest(),'checkpoint_sha256':ck['sha256']}}}
    if changed=='item':reused['items'][row['capture_sha256']]['item_sha256']='a'*64
    elif changed=='note':note={'result':'REJECTED'}
    elif changed=='design':design.write_bytes(b'changed')
    elif changed=='checkpoint':ck={'sha256':'g'*64}
    elif changed=='capture':capture={'reply':{'text':'other reply'}}
    if changed:
        with pytest.raises(Refused,match='M0_REUSE_ITEM_CHANGED'):
            X.reused_m0_item(root,'WO',row,capture,note,design,ck,reused)
    else:
        assert X.reused_m0_item(root,'WO',row,capture,note,design,ck,reused)==item
        assert X.immutable_record(root/'m0-reuse-records/WO'/f'{row["capture_sha256"]}.json')['item_sha256']==sha
        immutable_json(root/'m0/WO'/f'{row["capture_sha256"]}.json',item)
        binding={'designs':{'Read':'design.json'},'checkpoints':{'Read':ck},'files':{'design.json':hashlib.sha256(b'design').hexdigest()}}
        monkeypatch.setattr(X,'read_scoring_inputs',lambda *args:{'binding':binding})
        assert X.verify_m0_reuse_exit(root,'WO',reused,'fixture')['proofs']
        binding['files']['design.json']='changed'
        with pytest.raises(Refused,match='M0_REUSE_ITEM_CHANGED'):
            X.verify_m0_reuse_exit(root,'WO',reused,'fixture')
        binding['files']['design.json']=hashlib.sha256(b'design').hexdigest()
        binding['checkpoints']['Read']={'sha256':'changed'}
        with pytest.raises(Refused,match='M0_REUSE_ITEM_CHANGED'):
            X.verify_m0_reuse_exit(root,'WO',reused,'fixture')


def test_original_operation_checkpoint_survives_scoring_replay(tmp_path, monkeypatch):
    root=tmp_path; order='WO-FIXTURE-1'; unit={'id':'U','operations':[{'operation':'Read'}]}
    order_record={'order_sha256':'a'*64,'units':[unit]}
    mirror=root/'scoring-inputs'/order/'workorders'; relative=f'{order}/detailed-design/order.json'
    order_raw=canonical(order_record); order_sha=immutable_json(mirror/relative,order_record)
    source={'schema':X.SCORER_SCHEMA,'order':order,'order_dir':f'{order}/detailed-design','architecture':f'{order}/detailed-design',
            'revision':'b'*40,'profile':'synthetic','profile_sha256':'c'*64,'guided':True,'reasoning_policy':{},'files':{relative:order_sha}}
    base=root/'scoring-inputs'/order
    immutable_json(base/'source.json',source)
    immutable_json(base/'inventory.json',{**source,'files':{relative:{'source':f'/historical/{relative}','sha256':order_sha}}})
    stub={'order':order,'stub':{}}
    immutable_json(root/'rp-ws'/f'{order}.stub.json',stub)
    original=Path('/historical')/order/'detailed-design/stages/unit-U-Read-operation-contract.json'
    native=envelope(order_record,unit,'Read',{'receipt':'original'})
    copy=root/'m0/inputs'/order/original.name; copy_sha=immutable_json(copy,native)
    design=root/'m0/inputs'/order/'design-Read.json'; immutable_json(design,native['evidence'])
    checkpoint={'source':str(original),'copy':copy.relative_to(root).as_posix(),'sha256':copy_sha}
    monkeypatch.setattr(X,'_STAGE_ACTIVE',True)
    sealed=X.bind_scoring_inputs(root,order,source,stub,{'Read':design},{'Read':checkpoint})
    assert X.read_scoring_inputs(root,order,sealed)['binding']['checkpoints']=={'Read':checkpoint}
    design.unlink();immutable_json(design,{'receipt':'changed'})
    with pytest.raises(Refused,match='SCORING_INPUT_BINDING_CHANGED'):
        X.read_scoring_inputs(root,order,sealed)


@pytest.mark.parametrize('changed',[None,'cohort','runtime','extra','missing','prior','declaration'])
def test_source_controlled_original_inventory_is_authoritative(tmp_path,monkeypatch,changed):
    root=tmp_path; order='WO-FIXTURE-1'; sha='c'*64; code='d'*40; oldcode='e'*40
    runtime=b'private runtime'; (root/'run').mkdir(); (root/'run/compute-runtime.json').write_bytes(runtime)
    runtime_sha=hashlib.sha256(runtime).hexdigest(); profile_sha='1'*64; semantic='2'*64
    reg={'registered':'fixture'}; source={'source':'original'}; stub={'stub':'original'}; frozen='3'*64
    immutable_json(root/'run/code.json',{'commit':code}); ip=immutable_json(root/'run/interpreters.json',{'same':'interpreter'})
    prior={'code_commit':oldcode,'stage':'m0','outcome':{'state':'INCOMPLETE'},'runtime_sha256':runtime_sha,'profile_sha256':profile_sha}
    ps=immutable_json(root/'prior-m0/stage-outcome.json',prior); rs=immutable_json(root/'prior-m0/result.json',{'status':'INCOMPLETE'})
    item_sha=immutable_json(root/'prior-m0'/order/f'{sha}.json',{'fixture':'immutable item'})
    approved={'schema':'forge-c/exp001-original-m0-inventory/1','prior_root':str(root/'old'),'prior_code':oldcode,'prior_outcome_sha256':ps,'prior_result_sha256':rs,
              'prior_profile_sha256':profile_sha,'frozen_seal':frozen,'registration_sha256':digest(reg),'runtime_sha256':runtime_sha,'interpreters_sha256':ip,
              'profile_semantic_sha256':semantic,'count':1,'orders':{order:{'source_sha256':digest(source),'stub_sha256':digest(stub),'items':{sha:{'item_sha256':item_sha,'design_sha256':'4'*64,'checkpoint_sha256':'5'*64}}}}}
    tracked=root/'approved.json';tracked.write_bytes(canonical(approved));monkeypatch.setattr(X,'M0_REUSE_APPROVED',tracked)
    decision=root/'decision.json';decision.write_bytes(canonical({'root':str(root),'prior_code':oldcode}));monkeypatch.setattr(X,'LATENCY_EXCEPTION_DECISION',decision)
    monkeypatch.setattr(X,'replay_profile_semantic_sha',lambda r:semantic)
    local={**approved,'schema':'forge-c/exp001-m0-reuse/1','root':str(root),'r_code':code,'approval_sha256':hashlib.sha256(tracked.read_bytes()).hexdigest()}
    if changed=='cohort':frozen='6'*64
    elif changed=='runtime':(root/'run/compute-runtime.json').write_bytes(b'changed')
    elif changed=='extra':immutable_json(root/'prior-m0'/order/'extra.json',{})
    elif changed=='missing':(root/'prior-m0'/order/f'{sha}.json').unlink()
    elif changed=='prior':
        p=root/'prior-m0/stage-outcome.json';p.unlink();immutable_json(p,{**prior,'profile_sha256':'7'*64})
    elif changed=='declaration':local['count']=0;local['orders']={}
    immutable_json(root/'run/m0-reuse.json',local)
    if changed:
        with pytest.raises(Refused,match='M0_REUSE_'):
            X.m0_reuse_inventory(root,order,frozen,reg,source,stub)
    else:
        assert X.m0_reuse_inventory(root,order,frozen,reg,source,stub)['items']==approved['orders'][order]['items']


def test_missing_reuse_authority_after_m0_is_refused(tmp_path):
    order='WO-FIXTURE-1'
    assert X.require_m0_reuse_declaration(tmp_path,order,{}) is False
    p=tmp_path/'run/m0-reuse.json';immutable_json(p,{'binding':'fixture'})
    assert X.require_m0_reuse_declaration(tmp_path,order,{'reuse_evidence':{}}) is True
    p.unlink()
    with pytest.raises(Refused,match='M0_REUSE_INVENTORY_CHANGED'):
        X.require_m0_reuse_declaration(tmp_path,order,{'reuse_evidence':{}})
    immutable_json(tmp_path/'m0-reuse-records'/order/'proof.json',{})
    with pytest.raises(Refused,match='M0_REUSE_INVENTORY_CHANGED'):
        X.require_m0_reuse_declaration(tmp_path,order,{})
