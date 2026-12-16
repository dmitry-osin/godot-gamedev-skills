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
          preset=PRESET, autoload=None, action='detached'):
    game = dest/'game'
    game.mkdir(parents=True)
    if autoload is not None:
        config += '[autoload]\n'+autoload+'"*res://Telemetry.gd"\n'
        (game/'Telemetry.gd').write_text('extends Node\nfunc _ready():\n    push_error("custom autoload failed")\n',
                                         encoding='utf-8')
    if late:
        config = late_override(game)
    # Do not let the host convert line breaks inside literal project settings.
    (game/'project.godot').write_bytes(config.encode('utf-8'))
    for name,body in [('Main.tscn',SCENE),('Test.gd','extends Node\n'+code)]:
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
        assert info['action']==action and info['restored'] is (True if action=='detached' else None), d
        xml = ET.parse(dest/'result/junit.xml').findtext('testcase/system-out')
        assert json.loads(xml)['android_run']==info
    print(dest.name, d['status'], 'as expected',flush=True)
    return d['steps'][-1]


def boundary_cases():
    # Use the same boundaries for diagnostics and Android selection.
    preset = '[preset.0]\nname="Mobile"\nplatform="Android"\n'
    for mantissa in ('1','-23','0.5','-1.25','3.'):
        for exponent in ('e','E','e+','e-','E+','E-','e0','E+2','e-2'):
            prefix = 'Other='+mantissa+exponent
            for gap in ('',' ','\r\n','; keep\n'):
                yield 'settings','[application]\n'+prefix+gap+'run/disable_stderr=true',True
                yield 'preset','[runnable_presets]\n'+prefix+gap+'Android="Mobile"2a=42\n'+preset,True
        for suffix in (' e','\tE+','e0e','E-2E-'):
            prefix = 'Other='+mantissa+suffix
            yield 'settings','[application]\n'+prefix+'run/disable_stderr=true',False
            yield 'preset','[runnable_presets]\n'+prefix+'Android="Mobile"\n'+preset,False
    for left,right,active in [('\ufeff','',True),('\ufeff \t',' ',True),(' \ufeff','',False),
                              ('\ufeff\ufeff','',False),('','\ufeff',False)]:
        for section in ('application','runnable_presets','preset.0'):
            header = '['+left+section+right+']'
            if section=='application':
                yield 'settings',header+'\nrun/disable_stderr=true',active
            else:
                data = '[runnable_presets]\nAndroid="Mobile"\n'+preset
                yield 'preset',data.replace('['+section+']',header),active
    yield 'settings','[app\ufefflication]\nrun/disable_stderr=true',False
    yield 'preset','[runnable_\ufeffpresets]\nAndroid="Mobile"\n'+preset,False
    yield 'preset','[runnable_presets]\nAndroid="Mobile"\n'+preset.replace('preset.0','preset.\ufeff0'),False


def configfile_cases():
    yield from boundary_cases()
    # The expected changes are independent of the Python record scanner.
    for prefix in ('', 'x="A" ', 'x="A"', 'x=true ', 'x=1\r', 'x=-1.25e+2 ',
                   'x=Vector2(1,2)', 'x=PackedStringArray("a",";")', 'x=&"tag"',
                   'x={"text":"[application]run/disable_stderr=true","v":[1,2]}',
                   'x=Array[String](["]","Android="])', 'x=Dictionary[String,int]({"a":1}) ',
                   '#tag=1 ', 'tag#1=1 ', 'note(foo=1 ', '; ignored = 1\r\n'):
        yield 'settings', '[application]'+prefix+'run/disable_stderr=true [other]x=1', True
        yield 'preset', ('[runnable_presets]'+prefix+'Android="Mobile" Next="Keep"\n'
                         '[preset.0]name="Mobile"platform="Android" runnable=true'), True
    for left,right in [('1','2a'), ('1 ','2a'), ('1',' 2a'), ('1','e2x'), ('1','Next'),
                       ('1','2'), ('"A"','2a'), ('1','0.1'), ('1','2d')]:
        yield 'preset', ('[runnable_presets]\nOther='+left+'Android="Mobile"'+right+
                         '=42\n[preset.0]\nname="Mobile"\nplatform="Android"'), True
    for key in (')value','}value'):
        yield 'preset', '[preset.0]\nname="Mobile"\nplatform="Android"\n[preset.0.options]\n'+key+'=42', False
    for entry in (']k=42', 'k[more=42', 'x=1]v=42', 'k[more]v=42', 'x=1]\n[other]\nk=42',
                  '"]k"=42', '"k[more"=42'):
        yield 'preset', '[preset.0]\nname="Mobile"\nplatform="Android"\n[preset.0.options]\n'+entry, False
        yield 'preset', '[runnable_presets]\n'+entry+' Android="Mobile"\n[preset.0]name="Mobile"platform="Android"', True
        yield 'settings', '[application]\n'+entry+' run/disable_stderr=true', True
    # Load both sides as files. ConfigFile.parse(text) is not the file decoder.
    for encoded,literal in [(r'A\u00c3\u00a9B','AéB'), (r'A\U0000C3\U0000A9B','AéB'),
                            (r'А\u00f0\u009F\U000098\u0081Б','А😁Б'), (r'\u00d0\u0090','А'),
                            (r'\u00e2\u0082\u00ac','€'), (r'\u003f','?'), (r'\U00003f','?'),
                            (r'\\u00c3',r'\u005cu00c3'), ('\ufeffTest','Test'),
                            (r'\u00ef\u00bb\u00bfTest','Test'), ('A\ufeffB','A\ufeffB')]:
        for first,second in [(encoded,literal),(literal,encoded)]:
            for a,b in [('',''),('&',''),('','&'),('&','&')]:
                for suffix in ('','!'):
                    source = (f'[runnable_presets]\nAndroid={a}"{first}"\nOther="Keep"\n'
                              f'[preset.0]\nname={b}"{second}{suffix}"\nplatform="Android"\n')
                    yield 'unicode',source,not suffix
    for target,name in [(r'A\u00c3\u00a9B','AÃ©B'),('AÃ©B',r'A\u00c3\u00a9B'),('é','e\u0301')]:
        yield 'unicode',f'[runnable_presets]\nAndroid="{target}"\n[preset.0]\nname="{name}"\nplatform="Android"',False
    for key in ('\ufeffAndroid',r'\u00ef\u00bb\u00bfAndroid',r'And\u0072oid',r'And\U000072oid'):
        yield 'preset',f'[runnable_presets]\n"{key}"="Mobile"\n[preset.0]\nname="Mobile"\nplatform="Android"',True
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
        result = diagnostic_config(source).encode() if kind=='settings' else detached(data)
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
            var match_name = null
            if cfg.has_section_key("runnable_presets","Android") and cfg.has_section_key("preset.0","name"):
                match_name = str(cfg.get_value("runnable_presets","Android")) == str(cfg.get_value("preset.0","name"))
            print("CONFIG ",JSON.stringify([i,side,rc,fields,match_name]))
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
            i,side,rc,items,match_name = json.loads(line[7:])
            if cases[i][0]=='unicode' and side=='before':
                assert match_name is cases[i][2], (cases[i],items)
            assert rc==0 and (i,side) not in results, (rc,i,side,cases[i])
            results[i,side] = {(s,k):v for s,k,v in items}
    for i,(kind,source,active) in enumerate(cases):
        expected = results[i,'before'].copy()
        if kind=='settings':
            assert (expected.get(('application','run/disable_stderr'))=='true')==active, source
        if kind=='preset':
            selected = (expected.get(('runnable_presets','Android'))=='"Mobile"' and
                        expected.get(('preset.0','name'))=='"Mobile"' and
                        expected.get(('preset.0','platform'))=='"Android"')
            assert selected==active, source
        if active and kind=='unicode':
            expected.pop(('runnable_presets','Android'))
        if active and kind=='preset':
            assert expected.pop(('runnable_presets','Android'))=='"Mobile"'
            if ('preset.0','runnable') in expected:
                expected['preset.0','runnable'] = 'false'
        if active and kind=='settings':
            assert expected['application','run/disable_stderr']=='true'
            expected['application','run/disable_stderr'] = 'false'
        assert results[i,'after']==expected, (source,expected,results[i,'after'])
    print('ConfigFile pairs',len(cases),'PASS',flush=True)


def check_profile_bytes(base,engine):
    for label,record,expected in [
            ('crlf','state="Broken\r\nHere"','Broken\r\nHere'),
            ('lf','state="Broken\nHere"','Broken\nHere'),
            ('cr','state="Broken\rHere"','Broken\rHere'),
            ('escaped',r'state="Broken\r\nHere"','Broken\r\nHere'),
            ('comment','state="Broken" ; text\rstate="Good"','Broken'),
            ('clean','state="Good\r\nHere"','Good\r\nHere')]:
        eol = '\r\n' if label in ('crlf','clean') else '\n'
        config = CONFIG.replace('\n',eol)+'[vehicle]'+eol+record+eol
        code = ('func _ready():\n'
                '    var value = ProjectSettings.get_setting("vehicle/state", "")\n'
                f'    if value.to_utf8_buffer().hex_encode() != "{expected.encode().hex()}":\n'
                '        get_tree().quit(2)\n        return\n'
                '    if value.begins_with("Broken"):\n        push_error("original state error")\n'
                '    print("QUALITY PASS scene")\n    get_tree().quit(0)\n')
        step = check(base/('bytes-'+label),engine,int(label!='clean'),code,
                     config=config,android=label in ('crlf','comment','clean'))
        assert step['exit_code']==0, step
        if label!='clean':
            assert 'original state error' in step['message'], step


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--engine',required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as temp:
        base = Path(temp)
        compare_configfile(base/'configfile',args)
        check_profile_bytes(base,args.engine)
        check(base/'boot',args.engine,0,'','boot')
        good = 'func _ready():\n    print("QUALITY PASS scene")\n    get_tree().quit()\n'
        digest = hashlib.sha256(PRESET).hexdigest()
        restored = ('func _ready():\n'
                    f'    if FileAccess.get_sha256("res://export_presets.cfg") != "{digest}":\n'
                    '        push_error("Android preset not restored")\n'
                    '    print("QUALITY PASS scene")\n    get_tree().quit()\n')
        check(base/'android',args.engine,0,restored,android=True)
        for name,action in [('AéB','detached'),('AÃ©B','unchanged')]:
            preset = PRESET.replace(b'Mobile',br'A\u00c3\u00a9B',1).replace(b'Mobile',name.encode())
            check(base/('unicode-'+action),args.engine,0,restored.replace(digest,hashlib.sha256(preset).hexdigest()),
                  android=True,preset=preset,action=action)
        for label,preset in [('exponent',PRESET.replace(b'Android=',b'Other=1eAndroid=')),
                             ('section-bom',PRESET.replace(b'[runnable_presets]',b'[\xef\xbb\xbfrunnable_presets]'))]:
            check(base/('preset-'+label),args.engine,0,restored.replace(digest,hashlib.sha256(preset).hexdigest()),
                  android=True,preset=preset)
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
        for label,text in [('exponent','[application]\nOther=1erun/disable_stderr=true'),
                           ('section-bom','[\ufeffapplication]\nrun/disable_stderr=true')]:
            step = check(base/label,args.engine,1,error,override=text,android=True)
            assert step['exit_code']==0 and 'visible failure' in step['message'], step
        inline_config = CONFIG.replace('config/name="Quality Fixture"',
                                       'config/name="A" run/disable_stderr=true fixture/preserved=true')
        verify = error.replace('    push_error','    if not ProjectSettings.get_setting("application/fixture/preserved", false):\n'
                                                '        get_tree().quit(2)\n        return\n    push_error')
        step = check(base/'adjacent-project',args.engine,1,verify,config=inline_config,android=True)
        assert step['exit_code']==0 and 'visible failure' in step['message'], step
        for label,extra,key in [('inline','[vehicle] config/name="Broken"','config/name'),
                                ('other','[vehicle]\nconfig/name="Broken"','config/name'),
                                ('string','[vehicle]\ndescription="start\nconfig/name=Broken\nend"','description')]:
            code = good.replace('    print',f'    if "Broken" in str(ProjectSettings.get_setting("vehicle/{key}", "")):\n'
                                            '        push_error("original setting visible")\n    print')
            step = check(base/('profile-'+label),args.engine,1,code,config=CONFIG+extra+'\n',android=label!='other')
            assert step['exit_code']==0 and 'original setting visible' in step['message'], step
        for label,key in [('spaced','MCPRuntimeServer = '),('tight','MCPRuntimeServer='),
                          ('quoted','"MCPRuntimeServer" ='),('control','Telemetry =')]:
            step = check(base/('autoload-'+label),args.engine,1,good,autoload=key,android=label!='tight')
            assert step['exit_code']==0 and 'custom autoload failed' in step['message'], step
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
