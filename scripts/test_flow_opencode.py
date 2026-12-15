"""Offline loopback harness using real OpenCode and Godot. Author: Dmitry Osin."""
import argparse
from contextlib import redirect_stdout
import http.server
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import threading
from unittest.mock import patch
import xml.etree.ElementTree as ET
sys.dont_write_bytecode = True
import flow_opencode as client
import godot_flow as flow

CONFIG = '''config_version=5
[application]
config/name="Flow Example"
run/main_scene="res://Checks.tscn"
[rendering]
renderer/rendering_method="gl_compatibility"
'''
SCENE = '''[gd_scene load_steps=2 format=3]

[ext_resource path="res://Checks.gd" type="Script" id="1"]

[node name="Checks" type="Node"]
script = ExtResource("1")
'''
CHECKS = '''extends Node

func _ready() -> void:
    var rules := preload("res://Rules.gd").new()
    if rules.reward(3) != 6:
        print("QUALITY FAIL reward")
        get_tree().quit(1)
        return
    print("QUALITY PASS scene")
    get_tree().quit(0)
'''
RULES = '''extends RefCounted

func reward(points: int) -> int:
    return points
'''
FAKE = 'offline-placeholder-only'


def answer(payload):
    phase = payload['phase']
    if phase=='plan':
        return dict(steps=['Double points in Rules.gd'],checks=['Three points yield six'],risks=[])
    if phase=='repair':
        assert payload['previous']['failed_steps']==['project_scene']
        assert 'points + 1' in payload['sources']['Rules.gd']
        return dict(edits=[dict(path='Rules.gd',old='points + 1',new='points * 2')])
    return dict(edits=[dict(path='Rules.gd',old='return points',new='return points + 1')])


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass

    def do_POST(self):
        data = json.loads(self.rfile.read(int(self.headers['content-length'])))
        assert self.path=='/chat/completions' and not data.get('tools')
        content = data['messages'][-1]['content']
        text = content if isinstance(content,str) else content[0]['text']
        payload = json.loads(text.split('GD_REQUEST ',1)[1])
        assert set(payload['sources'])=={'Rules.gd','Checks.gd'}
        assert 'private_fixture' not in text
        self.server.calls.append((payload['phase'],data['model']))
        self.send_response(200)
        self.send_header('Content-Type','text/event-stream')
        self.end_headers()
        try:
            reply = json.dumps(answer(payload))
        except (AssertionError, KeyError):
            reply = json.dumps(dict(blocked=True))
        for delta,reason in [({'role':'assistant','content':reply},None),({},'stop')]:
            obj = dict(id='chatcmpl-demo',created=1730000000,object='chat.completion.chunk',
                       model=data['model'],choices=[dict(index=0,delta=delta,finish_reason=reason)])
            self.wfile.write(('data: '+json.dumps(obj)+'\n\n').encode())
        self.wfile.write(b'data: [DONE]\n\n')


def command(folder,mode,*args,code=0):
    argv = ['godot_flow.py',mode,'--session',str(folder),*map(str,args)]
    output = io.StringIO()
    with patch.object(sys,'argv',argv),redirect_stdout(output):
        rc = flow.main(flow.options())
    data = json.loads(output.getvalue())
    if rc!=code:
        for path in folder.glob("attempt-*/report.json"):
            for step in json.loads(path.read_text(encoding="utf-8"))["steps"]:
                if step["status"]!="PASS":
                    print(step["name"],step.get("message"),step.get("tail","")[-300:])
    assert rc==code,(mode,rc,data)
    print(mode,data['status'],flush=True)
    return data


def fixture(root):
    root.mkdir()
    for name,value in [('project.godot',CONFIG),('Checks.tscn',SCENE),('Checks.gd',CHECKS),
                       ('Rules.gd',RULES),('Other.gd','extends Node\n# private_fixture\n')]:
        (root/name).write_bytes(value.encode())


def verify_reports(dest):
    for number,expected in [(1,'FAIL'),(2,'PASS')]:
        folder = dest/f'attempt-{number}'
        data = json.loads((folder/'report.json').read_text())
        assert data['status']==expected
        assert data['steps'][-1]['name']=='project_scene'
        xml = ET.parse(folder/'junit.xml').getroot()
        assert int(xml.get('failures'))==int(number==1)
        print('Godot',number,expected)
    assert all(FAKE.encode() not in p.read_bytes() for p in dest.rglob('*') if p.is_file())


def trial(base,args):
    root,dest = base/'Игра',base/'Review'
    fixture(root)
    opts = ['--project',root,'--project-id','fixture','--goal','Double earned points',
            '--edit','Rules.gd','--context','Checks.gd','--suite','scene','--scene','res://Checks.tscn',
            '--engine',args.engine,'--opencode',args.opencode]
    command(dest,'plan',*opts,code=3)
    assert not dest.exists()
    info = command(dest,'plan',*opts,'--apply')
    command(dest,'run','--approve','incorrect','--apply',code=2)
    result = command(dest,'run','--approve',info['plan_id'],'--apply')
    assert result['status']=='READY_FOR_REVIEW'
    assert (root/'Rules.gd').read_bytes()==RULES.encode()
    verify_reports(dest)
    approval = ['--approve',result['candidate_id']]
    command(dest,'publish',*approval,code=3)
    command(dest,'publish',*approval,'--apply')
    assert (root/'Rules.gd').read_bytes()==RULES.replace('return points','return points * 2').encode()
    command(dest,'publish',*approval,'--apply',code=2)
    command(dest,'rollback',*approval,'--apply')
    assert (root/'Rules.gd').read_bytes()==RULES.encode()
    assert command(dest,'status')['source_current']


def fixture_environment(base):
    env = dict(DEEPSEEK_API_KEY=FAKE,HOME=str(base/'home'),USERPROFILE=str(base/'home'),
               APPDATA=str(base/'app'),LOCALAPPDATA=str(base/'local'))
    (base/'home').mkdir()
    for key in ('CONFIG','DATA','CACHE','STATE'):
        env['XDG_'+key+'_HOME'] = str(base/key.lower())
    return env


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine',required=True)
    parser.add_argument('--opencode',default='opencode')
    args = parser.parse_args()
    with http.server.ThreadingHTTPServer(('127.0.0.1',0),Handler) as server:
        server.calls = []
        threading.Thread(target=server.serve_forever,daemon=True).start()
        url = f'http://127.0.0.1:{server.server_port}'
        with tempfile.TemporaryDirectory() as name, patch.object(client,'API',url), \
                patch.dict(os.environ,fixture_environment(Path(name))):
            trial(Path(name),args)
        server.shutdown()
        assert server.calls==[('plan',client.MODELS[0]),('build',client.MODELS[1]),('repair',client.MODELS[1])]
        print('Loopback only',server.calls)


if __name__=='__main__':
    main()
