import json
from src import dds as D
from src.validate import validate_fc
from tests.test_screening import _run


def fc(ids, name='Synthetic producer'):
    return {'type':'FeatureCollection','features':[
        {'type':'Feature','properties':{'plotId':pid,'ProducerName':name,'ProducerCountry':'GH','Area':1},
         'geometry':{'type':'Point','coordinates':[-2.1+i*0.00001,6.2]}} for i,pid in enumerate(ids)]}


def test_unique_plot_ids_and_evidence_keys(monkeypatch):
    monkeypatch.setattr('src.package.build_pdf',lambda row,*args: b'%PDF '+row['plotId'].encode())
    ids=['a','a','a-2','a/b','a?b','x'*125+'1','x'*125+'2']
    summary,store,rows,charges=_run({'geojson':fc(ids),'runScreening':False},[])
    assert len({r['plotId'] for r in rows})==len(ids)
    assert len({r['pdfKey'] for r in rows})==len(ids)
    assert all(store[r['pdfKey']]==b'%PDF '+r['plotId'].encode() for r in rows)
    assert summary['pdfCount']==len(ids)


def test_utf8_file_limits():
    plots=[{'props':{'ProducerName':'農'*100},'geojson':{'type':'Point','coordinates':[1+i*0.01,2]}} for i in range(10)]
    chunks=D.split_by_size(plots, 850,1000)
    assert sum(map(len,chunks))==10
    assert all(len(D.dumps(D.feature_collection(ch)).encode())<=850 for ch in chunks)


def test_valid_small_coords():
    data={'type':'FeatureCollection','features':[{'type':'Feature','properties':{},'geometry':{'type':'Point','coordinates':[0.000001,0.000002]}}]}
    assert validate_fc(data)==[]
    data['features'][0]['geometry']['coordinates'][0]=0.0000001
    assert validate_fc(data)


def test_multiple_draft_parts_do_not_repeat_total_weight(monkeypatch):
    monkeypatch.setattr(D,'MAX_PRODUCERS_PER_COMMODITY',2)
    plots=[{'plotId':str(i),'props':{'ProducerName':f'Farm {i}'},'producerCountry':'GH','geojson':{'type':'Point','coordinates':[1,2]}} for i in range(5)]
    drafts=D.build_dds(plots,{'netWeightKg':100,'activityType':'IMPORT'})
    assert len(drafts)==3
    assert all(d['statement']['commodities'][0]['descriptors']['goodsMeasure']['netWeight'] is None for d in drafts)
    assert all(any('netWeight' in x for x in d['operatorMustFill']) for d in drafts)


def test_charge_cap_accounted(monkeypatch):
    monkeypatch.setattr('src.package.build_pdf',lambda row,*args: b'%PDF '+row['plotId'].encode())
    summary,store,rows,charges=_run({'geojson':fc([str(i) for i in range(10)]),'runScreening':False,'concurrency':1},[],charge_limit=3)
    assert summary['plotsCharged']==3 and len(rows)==3
    assert summary['plotsSkippedChargeLimit']==7
    assert summary['pdfCount']==len(rows)
    assert len([k for k in store if k.endswith('.pdf')])==len(rows)


def test_1000_plot_stress_with_colliding_keys_and_non_ascii(monkeypatch):
    monkeypatch.setattr('src.package.build_pdf',lambda row,*args: b'%PDF '+row['plotId'].encode())
    ids=[f'plot/{i//2}' if i%2 else f'plot?{i//2}' for i in range(1000)]
    data=fc(ids,'農場'*50)
    summary,store,rows,charges=_run({'geojson':data,'runScreening':False,'maxPlots':1000,'maxPlotsPerFile':100,'maxOutputFileMb':0.05},[])
    assert summary['plotsProcessed']==summary['plotsCharged']==summary['cleanPlots']==1000
    assert len({r['pdfKey'] for r in rows})==1000
    assert all(store[r['pdfKey']]==b'%PDF '+r['plotId'].encode() for r in rows)
    assert all(len(store[k])<=int(0.05*1024*1024) for k in summary['cleanFiles'])
    assert sum(len(json.loads(store[k])['features']) for k in summary['cleanFiles'])==1000
    assert summary['cleanFileValidation']=='passed'


def test_oversize_single_feature_excluded_from_clean_and_draft():
    summary,store,rows,_=_run({'geojson':fc(['large'],'農'*700),'runScreening':False,'generatePdf':False,'maxOutputFileMb':0.001},[])
    assert summary['cleanPlots']==0 and summary['needsAttentionPlots']==1
    assert json.loads(store['DDS_DRAFT.json'])==[]
    assert json.loads(store['NEEDS_ATTENTION.geojson'])['features'][0]['properties']['plotId']=='large'


def test_large_single_producer_geometry_split(monkeypatch):
    import base64
    monkeypatch.setattr(D,'MAX_GEO_BYTES',850)
    plots=[{'plotId':str(i),'props':{'ProducerName':'農'*100},'producerCountry':'GH','geojson':{'type':'Point','coordinates':[1+i*0.01,2]}} for i in range(10)]
    drafts=D.build_dds(plots,{'netWeightKg':100,'activityType':'IMPORT'})
    assert len(drafts)>1
    assert sorted(pid for d in drafts for pid in d['plotsInThisPart'])==[str(i) for i in range(10)]
    assert all(sum(len(base64.b64decode(p['geometryGeojson'])) for p in d['statement']['commodities'][0]['producers'])<=850 for d in drafts)
