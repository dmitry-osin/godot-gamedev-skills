"""Run small real Godot fixtures in temporary projects. Author: Dmitry Osin."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET

TOOL = Path(__file__).with_name('quality.py')
CONFIG = '''config_version=5
[application]
config/name="Quality Fixture"
run/main_scene="res://Main.tscn"
[rendering]
renderer/rendering_method="gl_compatibility"
'''
SCENE = '''[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://Test.gd" id="1"]

[node name="Fixture" type="Node"]
script = ExtResource("1")
'''


PRESET = b'''[runnable_presets]
Android="Mobile"

[preset.0]
name="Mobile"
platform="Android"
export_filter="all_resources"
include_filter=""
exclude_filter=""

[preset.0.options]
gradle_build/use_gradle_build=false
'''


def check(dest, engine, expected, code, suite='scene', android=False):
    game = dest/'game'
    game.mkdir(parents=True)
    for name,body in [('project.godot',CONFIG),('Main.tscn',SCENE),('Test.gd','extends Node\n'+code)]:
        (game/name).write_text(body,encoding='utf-8')
    if android:
        (game/'export_presets.cfg').write_bytes(PRESET)
    original = {p.name:p.read_bytes() for p in game.iterdir()}
    args = [sys.executable,str(TOOL),'test','--project',str(game),'--engine',engine,
            '--suite',suite,'--out',str(dest/'result'),'--apply']
    if suite=='scene':
        args += ['--scene','res://Main.tscn']
    if android:
        args.append('--isolate-android-run')
    p = subprocess.run(args,capture_output=True,text=True,timeout=270)
    d = json.loads(p.stdout)
    assert p.returncode==expected and d['steps'][0]['status']=='PASS', d
    assert {p.name:p.read_bytes() for p in game.iterdir()}==original
    assert int(ET.parse(dest/'result/junit.xml').getroot().get('failures'))==expected
    if android:
        info = d['steps'][0]['android_run']
        assert info['action']=='detached' and info['restored'] is True, d
        xml = ET.parse(dest/'result/junit.xml').findtext('testcase/system-out')
        assert json.loads(xml)['android_run']==info
    print(dest.name, d['status'], 'as expected')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine',required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        check(base/'boot',args.engine,0,'','boot')
        good = 'func _ready():\n    print("QUALITY PASS scene")\n    get_tree().quit()\n'
        digest = hashlib.sha256(PRESET).hexdigest()
        restored = ('func _ready():\n'
                    f'    if FileAccess.get_sha256("res://export_presets.cfg") != "{digest}":\n'
                    '        push_error("Android preset not restored")\n'
                    '    print("QUALITY PASS scene")\n    get_tree().quit()\n')
        check(base/'android',args.engine,0,restored,android=True)
        check(base/'success',args.engine,0,good)
        check(base/'silent',args.engine,1,good.replace('QUALITY PASS scene','no marker'))
        check(base/'log',args.engine,1,good.replace('    print','    push_error("fixture error")\n    print'))
        inline = good.replace('    print','    printraw("Loading... ")\n    push_error("inline error")\n    print')
        check(base/'inline',args.engine,1,inline,android=True)
        check(base/'exit',args.engine,1,good.replace('quit()','quit(1)'))


if __name__ == '__main__':
    main()
