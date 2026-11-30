"""Offline camera preparation from the real TFG observation view, without links.

Strict reference reader from live_observation.py at 0df9012fb, plus local
bounded display checks. This does not add observation.json to the mission poller
or authenticate a producer. A pinned file can never establish a LIVE channel.
"""
import copy
import hashlib
import json
import math

from .CameraTelemetry import _pinned_bytes
from .SupervisorExchange import MAX_BYTES
from .SupervisorFleetAdapter import timestamp, number
from .VirtualCamera import CaptureError

VIEW_KEYS={'schema','run_id','timestamp','vehicles','observation'}
EXT_KEYS={'schema','source_class','live','mission_id','execution_id','is_execution_record','authority',
          'commands_sent','execution_authorized','vehicles'}
EX_KEYS={'schema','content_sha256','content','live_telemetry','authority'}
CONTENT={'LIVE':'LIVE_OBSERVATION','REPLAY':'REPLAY_OBSERVATION','SYNTHETIC':'SYNTHETIC_OBSERVATION'}
PROVENANCE={'LIVE':'LIVE_MAVLINK','REPLAY':'REPLAY_RECORDED_SITL','SYNTHETIC':'SYNTHETIC'}


def parse_observation(data):
    def need(ok,why):
        if not ok:raise CaptureError(why)
    def unique(pairs):
        result={}
        for key,value in pairs:
            need(key not in result,'JSON_FIELD_REPEATED');result[key]=value
        return result
    need(len(data)<=MAX_BYTES,'FILE_TOO_LARGE')
    try:
        doc=json.loads(data.decode('utf-8'),object_pairs_hook=unique,
            parse_constant=lambda _:(_ for _ in ()).throw(ValueError('non-finite JSON')))
        ex=doc.get('exchange') if isinstance(doc,dict) else None
        need(isinstance(ex,dict) and ex.get('schema')=='tfg.safeflight-observation-exchange/1' and set(ex)==EX_KEYS,
            'OBSERVATION_EXCHANGE_SCHEMA')
        canonical=json.dumps({k:v for k,v in doc.items() if k!='exchange'},sort_keys=True,
            separators=(',',':'),ensure_ascii=False,allow_nan=False).encode('utf-8')
        need(hashlib.sha256(canonical).hexdigest()==ex['content_sha256'],'CONTENT_HASH_MISMATCH')
        need(doc.get('schema')=='safeflight.supervisor-view/2','VIEW_SCHEMA')
        need('mission' not in doc,'CARRIES_A_MISSION_RECORD')
        need(set(doc)-{'exchange'}==VIEW_KEYS,'VIEW_FIELDS')
        ext=doc['observation']
        need(isinstance(ext,dict) and ext.get('schema')=='tfg.safeflight-observation/1','EXTENSION_SCHEMA')
        need(set(ext)==EXT_KEYS,'EXTENSION_FIELDS')
        cls=ext['source_class'];need(cls in CONTENT,'SOURCE_CLASS')
        need(ext['live'] is (cls=='LIVE'),'LIVE_FLAG')
        need(ext['authority']=='NONE' and type(ext['commands_sent']) is int and ext['commands_sent']==0
            and ext['execution_authorized'] is False and ext['is_execution_record'] is False,'CLAIMS_AUTHORITY_OR_EXECUTION')
        need(isinstance(doc['run_id'],str) and doc['run_id'].startswith('OBS-'),'RUN_ID_NOT_AN_OBSERVATION_SESSION')
        timestamp(doc['timestamp'])
        need(isinstance(ext['vehicles'],list) and isinstance(doc['vehicles'],list)
            and 1<=len(ext['vehicles'])==len(doc['vehicles'])<=64,'VEHICLE_COUNT')
        ids=set();systems=set()
        for item,e in zip(doc['vehicles'],ext['vehicles']):
            need(item['vehicle_id']==e['view_id'],'VEHICLE_ORDER')
            need(item['state'] in ('NOT_STARTED','RUNNING','COMPLETED','UNKNOWN') and item['state']==e['task_state']['value'],'STATE')
            need(item['state']!='COMPLETED' or (cls!='SYNTHETIC' and e['task_state']['class']=='DERIVED'
                and e['task_event_id'] is not None),'COMPLETED_WITHOUT_THE_COMPLETION_CONTRACT')
            need(e['provenance']==PROVENANCE[cls],'PROVENANCE')
            need(e['altitudes']['agl_m'] is None or e['field_classes'].get('altitude_agl_m')=='OBSERVED','AGL_NOT_OBSERVED')
            need(e['vehicle_id'] not in ids and e['sysid'] not in systems,'DUPLICATE_IDENTITY')
            ids.add(e['vehicle_id']);systems.add(e['sysid'])
            need(type(e['sysid']) is int and 1<=e['sysid']<=255 and type(e['component']) is int and 1<=e['component']<=255,'IDENTITY')
            for key in ('msl_m','relative_home_m','agl_m'):
                if e['altitudes'][key] is not None:number(e['altitudes'][key])
            if item['position'] is not None:
                number(item['position']['lat'],-90,90);number(item['position']['lon'],-180,180)
            if e['attitude_deg'] is not None:
                for key in ('roll','pitch','yaw'):number(e['attitude_deg'][key])
        need(ex['content']==CONTENT[cls] and ex['live_telemetry'] is (cls=='LIVE') and ex['authority']=='NONE','EXCHANGE_LABELS')
        return doc
    except CaptureError:
        raise
    except (ValueError,TypeError,KeyError,AttributeError,RecursionError,UnicodeError):
        raise CaptureError('OBSERVATION_DOCUMENT_MALFORMED') from None


def recorded_observation_inputs(path, trusted_sha256, *, now_utc):
    """Preserve the observation extension for future camera input, offline only.

    A document's source class is a producer claim, not proof of present reception.
    The view has no per-field receipt times, camera mount or connection UUID;
    none is manufactured. capture_ready remains false, including claimed AGL.
    """
    doc=parse_observation(_pinned_bytes(path,trusted_sha256,MAX_BYTES));ext=doc['observation']
    if ext['source_class']=='LIVE':raise CaptureError('A pinned file cannot accredit LIVE reception')
    result=[]
    for item,e in zip(doc['vehicles'],ext['vehicles']):
        age=timestamp(now_utc)-timestamp(item['timestamp']);classes=e['field_classes']
        if age < -30:raise CaptureError('Observation timestamp is in the future')
        result.append(dict(vehicle_id=e['vehicle_id'],view_id=e['view_id'],system_id=e['sysid'],component_id=e['component'],
            connection_origin='TFG observation session '+doc['run_id'],connection_id=None,
            mission_id=ext['mission_id'],execution_id=ext['execution_id'],plan=copy.deepcopy(item['plan']),
            source_class=ext['source_class'],provenance=e['provenance'],authenticated_live_telemetry=False,
            clock=dict(domain='HOST_UTC',source='TLOG_RECEIPT' if ext['source_class']=='REPLAY' else 'DECLARED_SCENARIO',
                       latest_receipt_utc=item['timestamp'],per_field_receipt_utc=None),
            age_s=max(0,age),stale=age>5,field_classes=copy.deepcopy(classes),
            position=copy.deepcopy(item['position']) if classes.get('position')=='OBSERVED' else None,
            altitudes=copy.deepcopy(e['altitudes']),
            attitude_radians={k:math.radians(v) for k,v in e['attitude_deg'].items()}
                if e['attitude_deg'] is not None and classes.get('attitude_deg')=='OBSERVED' else None,
            attitude_frame='NED_FRD_RADIANS',link=copy.deepcopy(e['link']),
            observation_event_id=e['observation_event_id'],task_event_id=e['task_event_id'],
            source_sha256=trusted_sha256,camera_mount=None,capture_ready=False,
            capture_blockers=['PER_FIELD_RECEIPT_TIMES_AND_SYNC_NOT_EXPORTED','CAMERA_MOUNT_NOT_RECORDED','AGL_NOT_LOCALLY_VERIFIED'],
            commands_sent=0,execution_authorized=False))
    return result
