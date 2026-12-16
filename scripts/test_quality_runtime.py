"""Run small real Godot fixtures in temporary projects. Author: Dmitry Osin."""
import argparse
import hashlib
import json
import os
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


def late_override(game):
    plugin = game/'addons'/'settings'
    plugin.mkdir(parents=True)
    (plugin/'plugin.cfg').write_text('[plugin]\nname="Settings"\ndescription="Fixture"\n'
                                     'author="QA"\nversion="1.0"\nscript="settings.gd"\n')
    (plugin/'settings.gd').write_text('''@tool
extends EditorPlugin
func _exit_tree():
    var cfg := ConfigFile.new()
    cfg.set_value("application","run/disable_stderr",true)
    cfg.set_value("fixture","generated",true)
    cfg.save("res://override.cfg")
''')
    return CONFIG+'[editor_plugins]\nenabled=PackedStringArray("res://addons/settings/plugin.cfg")\n'


def check(dest, engine, expected, code, suite='scene', android=False, config=CONFIG, override=None, late=False,
          preset=PRESET):
    game = dest/'game'
    game.mkdir(parents=True)
    if late:
        config = late_override(game)
    for name,body in [('project.godot',config),('Main.tscn',SCENE),('Test.gd','extends Node\n'+code)]:
        (game/name).write_text(body,encoding='utf-8')
    if android:
        (game/'export_presets.cfg').write_bytes(preset)
    if override is not None:
        (game/'override.cfg').write_text(override,encoding='utf-8')
    def snapshot():
        return {p.relative_to(game):p.read_bytes() for p in game.rglob('*') if p.is_file()}
    original = snapshot()
    args = [sys.executable,str(TOOL),'test','--project',str(game),'--engine',engine,
            '--suite',suite,'--out',str(dest/'result'),'--apply']
    if suite=='scene':
        args += ['--scene','res://Main.tscn']
    if android:
        args.append('--isolate-android-run')
    p = subprocess.run(args,capture_output=True,text=True,timeout=270)
    d = json.loads(p.stdout)
    assert p.returncode==expected and d['steps'][0]['status']=='PASS', d
    assert snapshot()==original
    assert int(ET.parse(dest/'result/junit.xml').getroot().get('failures'))==expected
    if android:
        info = d['steps'][0]['android_run']
        assert info['action']=='detached' and info['restored'] is True, d
        xml = ET.parse(dest/'result/junit.xml').findtext('testcase/system-out')
        assert json.loads(xml)['android_run']==info
    print(dest.name, d['status'], 'as expected',flush=True)
    return d['steps'][-1]


def configfile_cases():
    # The expected changes are independent of the Python record scanner.
    for prefix in ('', 'x="A" ', 'x="A"', 'x=true ', 'x=1\r', 'x=-1.25e+2 ',
                   'x=Vector2(1,2)', 'x=PackedStringArray("a",";")', 'x=&"tag"',
                   'x={"text":"[application]run/disable_stderr=true","v":[1,2]}',
                   'x=Array[String](["]","Android="])', 'x=Dictionary[String,int]({"a":1}) ',
                   '#tag=1 ', 'tag#1=1 ', 'note(foo=1 ', '; ignored = 1\r\n'):
        yield 'settings', '[application]'+prefix+'run/disable_stderr=true [other]x=1', True
        yield 'preset', ('[runnable_presets]'+prefix+'Android="Mobile" Next="Keep"\n'
                         '[preset.0]name="Mobile"platform="Android" runnable=true'), True
    for pad in (' ', '\t', '\u00a0', '\u2002'):
        active = pad in (' ', '\t')
        yield 'settings', '['+pad+'application'+pad+']\nrun/disable_stderr=true\n', active
        yield 'preset', ('['+pad+'runnable_presets'+pad+']\nAndroid="Mobile"\n'
                         '[preset.0]\nname="Mobile"\nplatform="Android"'), active


def compare_configfile(root, args):
    from quality_presets import detached
    from quality_runtime import diagnostic_config, process_options
    from quality_suites import Step
    root.mkdir()
    (root/'project.godot').write_text(CONFIG,encoding='utf-8')
    cases = list(configfile_cases())
    for i,(kind,source,active) in enumerate(cases):
        data = source.encode()
        result = detached(data) if kind=='preset' else diagnostic_config(source).encode()
        assert (data!=result)==active, (kind,source)
        (root/f'{i}-before.cfg').write_bytes(data)
        (root/f'{i}-after.cfg').write_bytes(result)
    (root/'read.gd').write_text('''extends SceneTree
func _initialize():
    for i in %d:
        for side in ["before","after"]:
            var cfg := ConfigFile.new()
            var rc := cfg.load("res://%%d-%%s.cfg" %% [i,side])
            var fields := []
            for section in cfg.get_sections():
                for key in cfg.get_section_keys(section):
                    fields.append([section,key,var_to_str(cfg.get_value(section,key))])
            print("CONFIG ",JSON.stringify([i,side,rc,fields]))
    quit(0)
''' % len(cases),encoding='utf-8')
    env = dict(os.environ,XDG_DATA_HOME=str(root/'data'),GODOT_MCP_RUNTIME='0')
    env.pop('DEEPSEEK_API_KEY',None)
    cmd,env = process_options(Step('read',()),args,root,env)
    proc = subprocess.run(cmd+['--script','res://read.gd'],cwd=root,env=env,capture_output=True,
                          timeout=120,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    assert proc.returncode==0 and b'ERROR:' not in proc.stderr+proc.stdout, (proc.stdout,proc.stderr)
    results = {}
    for line in proc.stdout.decode().split('\n'):
        if line.startswith('CONFIG '):
            i,side,rc,items = json.loads(line[7:])
            assert rc==0 and (i,side) not in results, (rc,i,side,cases[i])
            results[i,side] = {(s,k):v for s,k,v in items}
    for i,(kind,source,active) in enumerate(cases):
        expected = results[i,'before'].copy()
        if active and kind=='preset':
            assert expected.pop(('runnable_presets','Android'))=='"Mobile"'
            if ('preset.0','runnable') in expected:
                expected['preset.0','runnable'] = 'false'
        if active and kind=='settings':
            assert expected['application','run/disable_stderr']=='true'
            expected['application','run/disable_stderr'] = 'false'
        assert results[i,'after']==expected, (source,expected,results[i,'after'])
    print('ConfigFile pairs',len(cases),'PASS',flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine',required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        compare_configfile(base/'configfile',args)
        check(base/'boot',args.engine,0,'','boot')
        good = 'func _ready():\n    print("QUALITY PASS scene")\n    get_tree().quit()\n'
        digest = hashlib.sha256(PRESET).hexdigest()
        restored = ('func _ready():\n'
                    f'    if FileAccess.get_sha256("res://export_presets.cfg") != "{digest}":\n'
                    '        push_error("Android preset not restored")\n'
                    '    print("QUALITY PASS scene")\n    get_tree().quit()\n')
        check(base/'android',args.engine,0,restored,android=True)
        spaced_preset = PRESET.replace(b'Android=',b'And roid=')
        spaced_hash = hashlib.sha256(spaced_preset).hexdigest()
        check(base/'spaced-preset',args.engine,0,restored.replace(digest,spaced_hash),
              android=True,preset=spaced_preset)
        adjacent = PRESET.replace(b'Android=',b'Other="other" Android=')
        check(base/'adjacent-preset',args.engine,0,restored.replace(digest,hashlib.sha256(adjacent).hexdigest()),
              android=True,preset=adjacent)
        check(base/'success',args.engine,0,good)
        check(base/'silent',args.engine,1,good.replace('QUALITY PASS scene','no marker'))
        check(base/'log',args.engine,1,good.replace('    print','    push_error("fixture error")\n    print'))
        inline = good.replace('    print','    printraw("Loading... ")\n    push_error("inline error")\n    print')
        check(base/'inline',args.engine,1,inline,android=True)
        check(base/'exit',args.engine,1,good.replace('quit()','quit(1)'))
        muted = CONFIG.replace('[application]', '[application]\nrun/disable_stderr=true')
        error = good.replace('    print','    push_error("visible failure")\n    print')
        for label,config,override in [('muted',muted,None),
                                      ('override',CONFIG,'[application]\nrun/disable_stderr=true\n')]:
            step = check(base/label,args.engine,1,error,config=config,override=override)
            assert step['exit_code']==0 and 'visible failure' in step['message'], step
        for label,text in [('same-section','[application] run/disable_stderr=true'),
                           ('same-line','[application]\nconfig/name="A" run/disable_stderr=true')]:
            step = check(base/label,args.engine,1,error,override=text)
            assert step['exit_code']==0 and 'visible failure' in step['message'], step
        inline_config = CONFIG.replace('config/name="Quality Fixture"',
                                       'config/name="A" run/disable_stderr=true fixture/preserved=true')
        verify = error.replace('    push_error','    if not ProjectSettings.get_setting("application/fixture/preserved", false):\n'
                                                '        get_tree().quit(2)\n        return\n    push_error')
        step = check(base/'adjacent-project',args.engine,1,verify,config=inline_config,android=True)
        assert step['exit_code']==0 and 'visible failure' in step['message'], step
        check(base/'muted-ok',args.engine,0,good,android=True,config=muted)
        joined = good.replace('    print','    printraw("Loading... ")\n    print("QUALITY FAIL expected")\n    print')
        step = check(base/'conflict',args.engine,1,joined,android=True)
        assert step['exit_code']==0 and 'QUALITY FAIL' in step['message'], step
        late = error.replace('    push_error','    if not ProjectSettings.get_setting("fixture/generated", false):\n'
                                             '        get_tree().quit(2)\n        return\n    push_error')
        step = check(base/'late',args.engine,1,late,late=True,android=True)
        assert step['exit_code']==0 and 'visible failure' in step['message'], step
        check(base/'punctuation',args.engine,1,good.replace('    print','    print("QUALITY FAIL!")\n    print'))
        quoted = good.replace('    print','    print(JSON.stringify({"note":"Example QUALITY FAIL scene"}))\n    print')
        check(base/'quoted',args.engine,0,quoted)
        spaced = '[application]\nrun /disable_stderr=true\n'
        step = check(base/'spaced',args.engine,1,error,override=spaced,android=True)
        assert step['exit_code']==0 and 'visible failure' in step['message'], step
        data = r'print(JSON.stringify({"note":"example\u2028QUALITY PASS scene\u2028only"}))'
        step = check(base/'json-only',args.engine,1,good.replace('print("QUALITY PASS scene")',data))
        assert step['exit_code']==0 and step['marker'] is None, step
        note = r'print(JSON.stringify({"note":"example\u2029QUALITY FAIL!"}))'
        check(base/'json-data',args.engine,0,good.replace('    print','    '+note+'\n    print'))


if __name__ == '__main__':
    main()
