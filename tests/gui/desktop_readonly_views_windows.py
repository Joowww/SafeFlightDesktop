"""Native Flet photograph/mission import checks with independent TCP tripwires.

Only view navigation, file paths and read-only import buttons are exercised.
The owned vehicle endpoints never send telemetry and record unexpected traffic.
Screenshots require ownership of the foreground before and after capture.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import threading
import time

from PIL import ImageGrab
from pywinauto import Desktop, mouse
import win32con
import win32gui

TITLE = "SafeFlight Desktop · Flota SITL"
ROOT = Path(__file__).resolve().parents[2]


def run(source, output, album, mission_directory=None, executable=None, exchange_directory=None):
    assert sys.platform == 'win32'
    assert not Desktop(backend='uia').windows(title=TITLE), 'Existing fleet window'
    output = output.resolve(); output.mkdir(parents=True, exist_ok=False)
    config = output/'config'; config.mkdir()
    stop = threading.Event(); traffic = []; connections = []; listeners = []; workers = []
    def listen(sock, sysid):
        while not stop.is_set():
            try: peer, address = sock.accept()
            except socket.timeout: continue
            except OSError: return
            connections.append(dict(sysid=sysid, peer=str(address)))
            with peer:
                peer.settimeout(.3)
                try:
                    data = peer.recv(65536)
                    if data: traffic.append(dict(sysid=sysid, bytes=len(data), sha256=hashlib.sha256(data).hexdigest()))
                except socket.timeout: pass
    vehicles = []
    for i in (1,2):
        sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen();sock.settimeout(.2);listeners.append(sock)
        thread=threading.Thread(target=listen,args=(sock,i),daemon=True);thread.start();workers.append(thread)
        vehicles.append(dict(vehicle_id=f'drone_0{i}',name=f'Ensayo {i}',system_id=i,
            endpoint=dict(transport='tcp',host='127.0.0.1',port=sock.getsockname()[1],local_port=0),
            video_source=f'sim:drone_0{i}',requested_speed_mps=1.,validated_ceiling_m=None,trajectory=dict(name='offline',points=[])))
    cfg=config/'fleet.json';cfg.write_text(json.dumps(dict(schema=1,vehicles=vehicles)),encoding='utf-8')
    original_config=hashlib.sha256(cfg.read_bytes()).hexdigest()
    env={**os.environ,'ENV_MODE':'dev','SAFEFLIGHT_CONFIG_DIR':str(config),'SAFEFLIGHT_LOG_DIR':str(output/'logs')}
    env.pop('TFG_SAFEFLIGHT_EXCHANGE_DIR',None)
    if exchange_directory:env['TFG_SAFEFLIGHT_EXCHANGE_DIR']=str(exchange_directory.resolve())
    for name in ('SIM_conn_str','REAL_conn_str'):env.pop(name,None)
    report=dict(completed=False,flight_requested=False,mavlink_connections=connections,mavlink_frames=traffic,steps=[])
    source_root=source.resolve().parent if source else ROOT
    report['source_sha256'] = {p:hashlib.sha256((source_root/p).read_bytes()).hexdigest()
        for p in ('App_flet.py','ui/FleetApp.py','models/VirtualPhotoAlbum.py','models/SupervisorFleetAdapter.py',
                  'models/SupervisorMission.py','models/SupervisorExchange.py','models/CameraTelemetry.py','models/SupervisorObservation.py')
        if (source_root/p).exists()}
    if executable:report['executable_sha256']=hashlib.sha256(executable.read_bytes()).hexdigest()
    process=None;window=None
    def wait(predicate,seconds=30):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            assert process.poll() is None,'Application exited'
            result=predicate()
            if result:return result
            time.sleep(.2)
        raise TimeoutError('Native UI condition timed out')
    def texts():
        result=[]
        for control in window.descendants():
            result.append(control.window_text())
            try:
                value=control.iface_value.CurrentValue
                if isinstance(value,str):result.append(value)
            except Exception:pass
        return result
    def foreground():
        hwnd=window.handle
        win32gui.ShowWindow(hwnd,win32con.SW_MAXIMIZE)
        try:win32gui.SetForegroundWindow(hwnd)
        except Exception:pass
        window.set_focus()
        wait(lambda:win32gui.GetForegroundWindow()==hwnd,5)
    def click(label):
        candidates=[c for c in window.descendants(control_type='Button') if c.window_text()==label]
        if label == 'Cerrar':
            candidates=[c for c in candidates if c.parent().element_info.control_type != 'TitleBar']
        assert len(candidates)==1,(label,texts())
        candidates[0].iface_invoke.Invoke()
        time.sleep(.3)
    def enter(label,value):
        external_top()
        def resolve():
            candidates=[c for c in window.descendants(control_type='Edit') if c.window_text()==label]
            if not candidates:return None
            assert len({str(c.rectangle()) for c in candidates})==1,(label,texts())
            return candidates[0]
        control=wait(resolve,10)
        foreground()
        control.set_focus();control.type_keys('^a');control.type_keys(value,with_spaces=True,pause=.001)
    def external_top():
        foreground();rect=window.rectangle()
        mouse.scroll(coords=(rect.left+650,rect.top+550),wheel_dist=40);time.sleep(.3)
    def shot(name):
        foreground();time.sleep(.3)
        assert win32gui.GetForegroundWindow()==window.handle
        image=ImageGrab.grab(bbox=win32gui.GetWindowRect(window.handle),all_screens=True)
        assert win32gui.GetForegroundWindow()==window.handle
        image.save(output/(name+'.png'))
    with (output/'console.txt').open('w',encoding='utf-8') as log:
        try:
            command=[str(executable.resolve())] if executable else [sys.executable,'-B',str(source.resolve())]
            process=subprocess.Popen(command+['--fleet'],cwd=output,env=env,stdout=log,stderr=log)
            def ready():
                nonlocal window
                wins=Desktop(backend='uia').windows(title=TITLE)
                if wins:
                    window=wins[0]
                    return 'Fotografías virtuales' in texts()
                return False
            wait(ready,60)
            def enabled_flags():
                return {name:[c.is_enabled() for c in window.descendants(control_type='Button') if c.window_text()==name]
                        for name in ('ARM','TAKEOFF')}
            report['native_control_flags_before']=enabled_flags()
            click('Ensayo 2 · drone_02');wait(lambda:'Ensayo 2 · SYSID 2' in texts())
            click('Fotografías virtuales')
            enter('Informe de fotografías virtuales (report.json)',str(album.resolve()))
            click('Cargar fotografías')
            wait(lambda:any('2 capturas importadas' in t for t in texts()))
            names=texts()
            assert any('drone_01 · SYSID 1 · OK' in t and 'AGL 60 m' in t for t in names)
            assert any('drone_02 · SYSID 2 · OK' in t and 'AGL 80 m' in t for t in names)
            assert 'Ensayo 2 · SYSID 2' in names
            assert all(any('Fotografía virtual '+key==t for t in names) for key in ('drone_01','drone_02'))
            assert not any('Error displaying' in t for t in names)
            shot('01-two-virtual-photos')
            report['steps'].append('Two independent historical photos and AGL references rendered; manual selection retained')
            click('Metadatos drone_01')
            wait(lambda:any('Metadatos de fotografía · drone_01' in t for t in texts()))
            assert any('explicit synthetic flat-ground scenario' in t and 'Integridad SHA-256' in t for t in texts())
            shot('01b-photo-metadata');click('Cerrar')
            enter('Informe de fotografías virtuales (report.json)',str(output/'missing.json'));click('Cargar fotografías')
            wait(lambda:any('Álbum RECHAZADO' in t for t in texts()))
            assert not any('drone_01 · SYSID 1 · OK' in t for t in texts())
            shot('02-invalid-album-cleared')
            report['steps'].append('Invalid album clears old images and shows rejection')
            if mission_directory or exchange_directory:
                mission_directory=(exchange_directory or mission_directory).resolve()
                click('Misión del Supervisor')
                if not exchange_directory:
                    enter('Archivo de estado del supervisor TFG',str(mission_directory/'planned.json'))
                    click('Cargar estado TFG (solo lectura)')
                wait(lambda:any('OFFLINE · PLANNED · SUP-' in t for t in texts()))
                if exchange_directory:
                    assert any('Intercambio aceptado · actualización 1 · PLANNING_STATE' in t for t in texts())
                assert any('drone_01 · SYSID 1 · PLANNED' in t for t in texts())
                assert any('rover · SYSID 3 · PLANNED' in t for t in texts())
                shot('03-supervisor-planned')
                report['steps'].append('Actual producer PLANNED file loaded and rendered without retargeting local selection')
                # Test-only handshake with the separate producer process. The
                # application itself only reads the selected snapshot file.
                (mission_directory/'request-completed').write_text(json.dumps(dict(planned_rendered_at=time.time())),encoding='utf-8')
                if not exchange_directory:
                    wait(lambda:(mission_directory/'completed.json').is_file(),60)
                    enter('Archivo de estado del supervisor TFG',str(mission_directory/'completed.json'))
                    click('Cargar estado TFG (solo lectura)')
                wait(lambda:any('HISTÓRICA · COMPLETED · SUP-' in t for t in texts()))
                if exchange_directory:
                    assert any('Intercambio aceptado · actualización 2 · HISTORICAL_RECORD' in t for t in texts())
                assert 'Ensayo 2 · SYSID 2' in texts()
                wait(lambda:enabled_flags()==report['native_control_flags_before'],5)
                report['native_control_flags_after']=enabled_flags()
                shot('04-supervisor-completed')
                def timeline_visible():
                    outer=window.rectangle()
                    for control in window.descendants():
                        values=[control.window_text()]
                        try:values.append(control.iface_value.CurrentValue)
                        except Exception:pass
                        if any(isinstance(t,str) and 'RUN_END' in t for t in values):
                            bounds=control.rectangle()
                            if bounds.top>=outer.top+200 and bounds.bottom<=outer.bottom-25:
                                report['timeline_visible_bounds']=str(bounds)
                                return True
                    return False
                for _ in range(20):
                    if timeline_visible():break
                    foreground();rect=window.rectangle()
                    mouse.scroll(coords=(rect.left+650,rect.top+600),wheel_dist=-4);time.sleep(.3)
                assert timeline_visible(),'Timeline exists but is outside the visible viewport'
                shot('05-supervisor-timeline')
                # UIA can expose the full selectable text while only its upper
                # lines are painted. Also capture the real bottom of the view.
                foreground();rect=window.rectangle()
                mouse.scroll(coords=(rect.left+650,rect.top+600),wheel_dist=-40);time.sleep(.4)
                shot('05b-supervisor-timeline-end')
                report['steps'].append('Actual producer historical COMPLETED file, evidence and original timeline rendered; no LIVE claim')
                external_top()
                if exchange_directory:
                    (mission_directory/'request-corrupt').write_text('fault-injection requested by test only',encoding='utf-8')
                    wait(lambda:any('Intercambio RECHAZADO' in t and 'CONTENT_HASH_MISMATCH' in t for t in texts()))
                    assert any('HISTÓRICA · COMPLETED · SUP-' in t for t in texts())
                    assert any('RUN_END' in t for t in texts())
                    assert 'Ensayo 2 · SYSID 2' in texts()
                    report['automatic_exchange']=True
                    report['steps'].append('Periodic current.json updates rendered PLANNED and historical COMPLETED without manual imports; corrupt update rejected, previous mission/timeline retained')
                    shot('06-supervisor-invalid-rejected')
                    click('Detener observación')
                else:
                    enter('Archivo de estado del supervisor TFG',str(mission_directory/'invalid.json'))
                    click('Cargar estado TFG (solo lectura)')
                    wait(lambda:any('Snapshot RECHAZADO' in t and 'MISSION_FIELDS' in t for t in texts()))
                    shot('06-supervisor-invalid-rejected')
                    enter('Archivo de estado del supervisor TFG',str(mission_directory/'completed.json'))
                    click('Cargar estado TFG (solo lectura)')
                    wait(lambda:any('Snapshot RECHAZADO' in t and 'repetido' in t for t in texts()))
                    report['steps'].append('Invalid and repeated mission files rejected atomically')
            click('Operación local');wait(lambda:'Ensayo 2 · SYSID 2' in texts())
            assert not any('Error displaying' in t for t in texts())
            time.sleep(.5)
            states={}
            for path in (output/'logs/fleet').glob('*/*.jsonl'):
                events=[json.loads(line) for line in path.read_text(encoding='utf-8').splitlines()]
                assert not any(e['event'] in ('CONNECT','PENDING','COMMAND') for e in events)
                rows=[e for e in events if e['event']=='TELEMETRY']
                if rows:states[path.stem]=rows[-1]['detail']
            assert len(states)==2 and all(not s['snapshot']['connected'] and s['authorization']['state']=='MONITOR' for s in states.values())
            assert not connections and not traffic
            assert hashlib.sha256(cfg.read_bytes()).hexdigest()==original_config
            report.update(final_local_states=states,configuration_unchanged=True,selected_vehicle_unchanged=True)
            window.close();process.wait(20);assert process.returncode==0
            report.update(completed=True,exit_code=process.returncode)
        except Exception as exc:
            report['error']=type(exc).__name__+': '+str(exc)
            if window:
                try:(output/'controls.json').write_text(json.dumps(texts(),ensure_ascii=False,indent=2),encoding='utf-8')
                except Exception:pass
            raise
        finally:
            if process and process.poll() is None:
                if window:
                    try:window.close();process.wait(10)
                    except Exception:pass
                if process.poll() is None:process.terminate();process.wait(10)
            stop.set()
            for sock in listeners:sock.close()
            for worker in workers:worker.join(1)
            (output/'report.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,ensure_ascii=True))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    entry=parser.add_mutually_exclusive_group(required=True)
    entry.add_argument('--source',type=Path)
    entry.add_argument('--executable',type=Path)
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--album',type=Path,default=ROOT/'docs/evaluation/virtual-camera-20261129/orthophoto/report.json')
    parser.add_argument('--mission-directory',type=Path)
    parser.add_argument('--exchange-directory',type=Path)
    args=parser.parse_args();run(args.source,args.output,args.album,args.mission_directory,args.executable,args.exchange_directory)
