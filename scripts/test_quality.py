"""Offline regression fixtures for the quality CLI. Author: Dmitry Osin."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from unittest.mock import patch
from types import SimpleNamespace
sys.dont_write_bytecode = True
from quality_baseline import differences
from quality_runtime import evaluate, execute, perform
from quality_suites import Step, editor_step, runtime_steps
from quality_scan import policy
from quality_report import outcome

TOOL = Path(__file__).with_name('quality.py')


class Checks(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.game = self.root/'Test game'
        self.game.mkdir()
        self.put('project.godot','config_version=5\n[application]\nconfig/name="Fixture"')
        self.put('model.gd','extends RefCounted')
        self.rules = policy(None)
        self.rules['thresholds']['cyclomatic'] = 1

    def put(self,name,source):
        p = self.game/name
        p.parent.mkdir(parents=True,exist_ok=True)
        p.write_text(source,encoding='utf-8')
        return p

    def test_profile_section_bom(self):
        from quality_runtime import isolate
        header = b'\xef\xbb\xbf[\xef\xbb\xbfapplication]\r\n'
        other = b'[vehicle]\r\nconfig/name="Keep"\r\n'
        path = self.game/'project.godot'
        path.write_bytes(header+b'config/name="Old"\r\n'+other)
        isolate(self.game,'scene')
        result = path.read_bytes()
        self.assertTrue(result.startswith(header+b'config/name="Quality-'))
        self.assertNotIn(b'"Old"',result)
        self.assertTrue(result.endswith(other))

    def test_profile_preserves_literal_bytes(self):
        from quality_runtime import enable_diagnostics, isolate
        path = self.game/'project.godot'
        override = self.game/'override.cfg'
        for bom in (b'',b'\xef\xbb\xbf'):
            for eol in (b'\r\n',b'\n'):
                for sep in (b'\r\n',b'\r',b'\n',br'\r\n'):
                    with self.subTest(bom=bom,eol=eol,sep=sep):
                        header = bom+b'config_version=5'+eol+b'[application]'
                        body = (b'run/disable_stderr=true'+eol+b'[vehicle]'+eol+
                                b'state="Broken'+sep+b'Here"'+eol+b'list=["a'+sep+b'b"]'+eol+
                                b'flag=1 ; note\rflag=2')
                        path.write_bytes(header+eol+b'config/name="Fixture"'+eol+body)
                        override.write_bytes(header+eol+body)
                        isolate(self.game,'scene')
                        prepared = path.read_bytes()
                        self.assertTrue(prepared.startswith(header+eol+b'config/name="Quality-'))
                        self.assertTrue(prepared.endswith(eol+body))
                        self.assertNotIn(b'"Fixture"',prepared)
                        enable_diagnostics(self.game)
                        expected = body.replace(b'stderr=true',b'stderr=false')
                        self.assertTrue(path.read_bytes().endswith(eol+expected))
                        self.assertEqual(override.read_bytes(),header+eol+expected)

    def test_profile_checks_write_before_installing_probe(self):
        from quality_runtime import isolate
        with patch.object(Path,'write_bytes',return_value=0), self.assertRaises(ValueError):
            isolate(self.game,'boot')
        self.assertFalse((self.game/'gd_quality').exists())

    def test_profile_preserves_other_sections_and_strings(self):
        from quality_runtime import isolate
        plugin = 'enabled=PackedStringArray("res://addons/godot_mcp_toolkit/plugin.cfg")'
        for gap in (' ','\n',''):
            with self.subTest(gap=gap):
                prefix = '; [application]\n[meta]\ntext="[application]"\n'
                extra = ('[vehicle]'+gap+'config/name="Broken"\nconfig/use_custom_user_dir=true\n'
                         'config/custom_user_dir_name="Keep"\nMCPRuntimeServer="Keep"\n'+plugin+
                         '\ndescription="start\nconfig/name=Broken\nMCPRuntimeServer=Keep\nend"\n')
                path = self.put('project.godot',prefix+'[application]config/name="Replace"\n'+extra)
                isolate(self.game,'scene')
                result = path.read_text(encoding='utf-8')
                self.assertTrue(result.startswith(prefix+'[application]'))
                self.assertIn(extra,result)
                self.assertNotIn('"Replace"',result)
                self.assertEqual(result.count('config/name="Quality-'),1)

    def test_profile_targets_only_selected_records(self):
        from quality_runtime import isolate
        from quality_presets import records
        path = self.put('project.godot','[ application ]x=1"config/name"="Old"2a=42\n'
                        'config/use_custom_user_dir=true config/custom_user_dir_name="Old"\n'
                        '[autoload] MCPRuntimeServer="*res://addons/godot_mcp_toolkit/runtime/mcp_runtime_server.gd" Other="Keep"\n'
                        '[editor_plugins] enabled = PackedStringArray("res://addons/godot_mcp_toolkit/plugin.cfg")\n')
        isolate(self.game,'scene')
        result = path.read_text(encoding='utf-8')
        self.assertNotIn('"Old"',result)
        fields = {(r.section,r.key):r.raw for r in records(result) if r.key}
        self.assertEqual(fields['application','x'],'1')
        self.assertEqual(fields['application','2a'],'42')
        self.assertEqual(fields['application','config/use_custom_user_dir'],'false')
        self.assertEqual(fields['autoload','Other'],'"Keep"')
        self.assertEqual(fields['editor_plugins','enabled'],'PackedStringArray()')

    def test_autoload_requires_toolkit_name_and_target(self):
        from quality_runtime import isolate
        target = '*res://addons/godot_mcp_toolkit/runtime/mcp_runtime_server.gd'
        prefix = '[application]\nconfig/name="Fixture"\n[autoload]\n'
        tail = ' ; keep\nOther="*res://Other.gd"\n'
        for key in ('MCPRuntimeServer=', '"MCPRuntimeServer" = ', 'MCPRuntimeServer = '):
            for value,remove in [(target,True),(target.replace('server',r's\u0065rver'),True),
                                 ('*res://Telemetry.gd',False),(target+'.bak',False),
                                 ('*res://custom/mcp_runtime_server.gd',False)]:
                with self.subTest(key=key,value=value):
                    entry = key+'"'+value+'"'
                    path = self.put('project.godot',prefix+entry+tail)
                    isolate(self.game,'scene')
                    result = path.read_text(encoding='utf-8').split('[autoload]\n')[1]
                    self.assertEqual(result,('' if remove else entry)+tail)
        entry = 'Telemetry="'+target+'"'
        path = self.put('project.godot',prefix+entry+tail)
        isolate(self.game,'scene')
        self.assertIn(entry+tail,path.read_text(encoding='utf-8'))

    def call(self,mode,expected,*args):
        path = self.root/'policy.json'
        path.write_text(json.dumps(self.rules))
        cmd = [sys.executable,str(TOOL),mode,'--project',str(self.game)]
        if mode!='test':
            cmd += ['--policy',str(path),'--project-id','fixture']
        p = subprocess.run(cmd+list(map(str,args)),capture_output=True,text=True)
        self.assertEqual(p.returncode,expected,p.stderr+p.stdout[:450])
        return json.loads(p.stdout)

    def capture(self):
        folder = self.root/'initial'
        self.call('baseline',0,'--out',folder,'--apply')
        return folder/'baseline.json'

    def test_move_worsen_repair(self):
        code = 'func choose(x):\n    if x: return 1\n    return 0'
        self.put('model.gd',code)
        base = self.capture()
        self.put('model.gd','\n\n'+code)
        self.assertEqual(self.call('check',0,'--baseline',base)['comparison']['counts']['unchanged'],1)
        self.put('model.gd',code.replace('if x:', 'if x and x:'))
        item = self.call('check',1,'--baseline',base)['comparison']['regressions'][0]
        self.assertEqual((item['change'],item['previous'],item['value']),('worse',2,3))
        self.put('model.gd','func choose(x): return x')
        self.assertEqual(self.call('check',0,'--baseline',base)['comparison']['counts']['removed'],1)

    def test_same_total_new_method(self):
        code = 'func first(x):\n    if x: return'
        self.put('model.gd',code)
        base = self.capture()
        self.put('model.gd',code.replace('first','second'))
        c = self.call('check',1,'--baseline',base)['comparison']['counts']
        self.assertEqual((c['new'],c['removed']),(1,1))

    def test_repeated_finding(self):
        one = dict(path='x.gd',rule='hot_paths',symbol='_process',value=1,line=2)
        changes = list(differences([one],[one,one]))
        self.assertEqual([x['change'] for x in changes],['unchanged','new'])

    def test_bad_snapshot(self):
        base = self.capture()
        self.call('check',2,'--baseline',base,'--project-id','other')
        self.rules['thresholds']['lines'] += 1
        self.call('check',2,'--baseline',base)
        base.write_text('{}')
        self.call('check',2,'--baseline',base)

    def test_wrong_rule(self):
        self.rules['fail_on_new'].append('missing-rule')
        self.call('check',2)

    def test_layer_and_baseline(self):
        self.put('Domain/Thing.cs','using Godot; using Game.Infrastructure; class Thing : Node {}')
        folder = self.root/'refused'
        d = self.call('baseline',1,'--out',folder,'--apply')
        rules = {x['rule'] for x in d['scan']['blockers']}
        self.assertTrue({'layer','engine_or_io'}<=rules)
        self.assertFalse((folder/'baseline.json').exists())
        self.assertTrue((folder/'junit.xml').exists())

    def test_graph(self):
        self.put('domain/a.gd','const B = preload("../presentation/b.gd")')
        self.put('presentation/b.gd','const A = preload("res://domain/a.gd")')
        d = self.call('check',1)
        self.assertIn('cycle',{x['rule'] for x in d['scan']['blockers']})

    def test_project_cycle(self):
        for a,b in (('A','B'),('B','A')):
            self.put(a+'.csproj',f'<Project><ItemGroup><ProjectReference Include="{b}.csproj"/></ItemGroup></Project>')
        self.assertEqual(self.call('check',1)['scan']['blockers'][0]['rule'],'cycle')

    def test_resources(self):
        self.put('main.tscn','[ext_resource type="Script" path="res://Missing.gd" id="1"]')
        self.assertEqual(self.call('check',1)['scan']['blockers'][0]['rule'],'missing_dependency')
        self.put('Missing.gd','extends Node')
        self.call('check',0)
        self.rules['forbidden_edges'] = [{'from':'*.tscn','to':'Missing.gd'}]
        self.assertEqual(self.call('check',1)['scan']['blockers'][0]['rule'],'forbidden_dependency')

    def test_invalid_syntax(self):
        self.put('bad.cs','class Bad {')
        out = self.root/'bad'
        self.call('baseline',2,'--out',out,'--apply')
        self.assertFalse((out/'baseline.json').exists())
        self.assertEqual(ET.parse(out/'junit.xml').getroot().get('errors'),'1')

    def test_hot(self):
        self.put('model.gd','func _process(d):\n    print("tick")')
        self.call('check',0)
        self.rules['hot_paths']='fail_on_new'
        self.call('check',1)

    def test_reuse_and_preview(self):
        dest = self.root/'reports'
        self.call('baseline',3,'--out',dest)
        self.assertFalse(dest.exists())
        self.call('check',0,'--out',dest,'--apply')
        before = (dest/'report.json').read_bytes()
        self.call('check',2,'--out',dest,'--apply')
        self.assertEqual(before,(dest/'report.json').read_bytes())
        self.call('check',2,'--out',self.game/'bad','--apply')
        self.call('test',3,'--suite','boot','--engine','unavailable')

    def test_editor_mode(self):
        self.assertEqual(editor_step(self.game).name,'editor_scan')
        self.put('texture.svg','<svg/>')
        self.assertEqual(editor_step(self.game).args,('--import',))

    def test_bad_rule_types(self):
        self.rules['schema'] = True
        self.call('check',2)
        self.rules['schema'] = 1
        self.rules['forbidden_edges'] = [['from','to']]
        self.call('check',2)

    def test_implicit_runtime(self):
        for key,value in [('engine','missing'),('workspace',self.game),('timeout',4),('csproj','demo.csproj'),('dotnet','x')]:
            data = self.call('check',2,'--'+key,value,'--apply')
            self.assertIn('--suite',data['steps'][0]['message'])

    def test_android_preview(self):
        flag = '--isolate-android-run'
        preset = self.put('export_presets.cfg','[preset.0]\nname="Phone"\nplatform="Android"\nrunnable=true')
        before = preset.read_bytes()
        for mode in ('check','test'):
            result = self.call(mode,3,flag,'--suite','boot')
            self.assertEqual(result['steps'][-2]['android_run']['action'],'planned')
        self.assertIn('--suite',self.call('check',2,flag)['steps'][0]['message'])
        regular = self.call('test',3,'--suite','boot')
        self.assertNotIn('android_run',regular['steps'][0])
        self.assertEqual(preset.read_bytes(),before)

    def test_android_unchanged(self):
        d = self.call('check',2,'--suite','boot','--project-id','demo','--isolate-android-run',
                      '--engine','no-such-engine-479','--apply')
        self.assertEqual(d['steps'][-2]['android_run']['action'],'unchanged')
        self.assertEqual(d['steps'][-1]['status'],'NOT_RUN')

    def test_android_error_exit_zero(self):
        path = self.put('export_presets.cfg','[preset.0]\nplatform="Android"\nname="Phone"\nrunnable=true')
        args = SimpleNamespace(isolate_android_run=True, engine=sys.executable, timeout=1)
        workspace = self.root.resolve()/'workspace'
        workspace.mkdir()
        copy = workspace/path.name
        copy.write_bytes(path.read_bytes())
        steps = [Step('import',('--import',)),Step('boot',())]
        failure = subprocess.CompletedProcess([],0,'ERROR: fixture import failure')
        with patch('quality_runtime.subprocess.run',return_value=failure) as call:
            first, second = perform(args,workspace,steps,self.root.resolve())
        call.assert_called_once()
        self.assertEqual(first['status'],'BLOCKED')
        self.assertTrue(first['android_run']['restored'])
        self.assertEqual(second['status'],'NOT_RUN')
        self.assertEqual(copy.read_bytes(),path.read_bytes())

    def test_android_report_on_failure(self):
        self.put('export_presets.cfg','[preset.0]\nplatform="Android"\nname="PrivateName"\nrunnable=true')
        dest = self.root/'android'
        report = self.call('test',2,'--suite','boot','--engine','no-such-engine-479',
                           '--out',dest,'--isolate-android-run','--apply')
        first, second = report['steps']
        self.assertEqual((first['status'],second['status']),('BLOCKED','NOT_RUN'))
        self.assertTrue(first['android_run']['restored'])
        self.assertNotIn('PrivateName',json.dumps(report))
        xml = ET.parse(dest/'junit.xml').findtext('testcase/system-out')
        self.assertEqual(json.loads(xml)['android_run'],first['android_run'])

    def test_android_invalid_blocks_before_engine(self):
        self.put('export_presets.cfg','[preset.0]\nplatform="Android"\nname="A"\nname="B"')
        report = self.call('test',2,'--suite','boot','--isolate-android-run','--apply')
        self.assertEqual(report['steps'][0]['android_run']['action'],'blocked')
        self.assertEqual(report['steps'][1]['status'],'NOT_RUN')

    def test_stderr_in_private_copy(self):
        from quality_runtime import run
        config = self.game/'project.godot'
        config.write_text('[application]\nconfig/name="Fixture"\nrun/disable_stderr=true\n'
                          'run/disable_stderr.windows=true\n; run/disable_stderr=true\n'
                          'config/description="text\nrun/disable_stderr=true\nend"\n')
        override = self.put('override.cfg','[application]\n"run/disable_stderr.debug" = true ; keep\n')
        before = (config.read_bytes(),override.read_bytes())
        def inspect(step,args,root,*unused):
            data = (root/config.name).read_text()
            self.assertIn('\nrun/disable_stderr=false\n',data)
            self.assertIn('run/disable_stderr.windows=false',data)
            self.assertIn('; run/disable_stderr=true',data)
            self.assertIn('"text\nrun/disable_stderr=true\nend"',data)
            self.assertIn('"run/disable_stderr.debug" = false ; keep',(root/override.name).read_text())
            return dict(name=step.name,status='PASS')
        args = SimpleNamespace(project=self.game, workspace=None, timeout=1, suite='scene',
                               scene='res://Main.tscn',csproj=None,apply=True,isolate_android_run=False)
        self.put('Main.tscn','[gd_scene format=3]')
        with patch('quality_runtime.execute',side_effect=inspect) as mocked:
            run(args)
            self.assertEqual(mocked.call_count,2)
        self.assertEqual(before,(config.read_bytes(),override.read_bytes()))

    def test_profile_preserves_adjacent_settings(self):
        from quality_runtime import run
        original = (b'[ application ]config/name="A" run/main_scene="res://Main.tscn" '
                    b'run/disable_stderr=true\n[other]name="B"')
        path = self.game/'project.godot'
        path.write_bytes(original)
        self.put('Main.tscn','[gd_scene format=3]')
        args = SimpleNamespace(project=self.game, workspace=None, timeout=1, suite='scene',
                               scene='res://Main.tscn',csproj=None,apply=True,isolate_android_run=False)
        def inspect(step,args,root,*unused):
            data = (root/path.name).read_text()
            self.assertIn('run/main_scene="res://Main.tscn"',data)
            self.assertIn('run/disable_stderr=false',data)
            self.assertIn('config/name="Quality-',data)
            self.assertIn('name="B"',data)
            return dict(name=step.name,status='PASS')
        with patch('quality_runtime.execute',side_effect=inspect):
            self.assertEqual([s['status'] for s in run(args)],['PASS','PASS'])
        self.assertEqual(path.read_bytes(),original)

    def test_unknown_stderr_settings_block(self):
        for setting in ('run/disable_stderr=1','config/project_settings_override="res://other.cfg"'):
            with self.subTest(setting=setting):
                path = self.put('override.cfg','[application]\n'+setting)
                original = path.read_bytes()
                report = self.call('test',2,'--suite','boot','--apply','--engine','no-such-engine-479')
                self.assertIn('stderr in override.cfg',report['steps'][0]['message'])
                self.assertEqual(original,path.read_bytes())

    def test_target_identity(self):
        self.put('Main.tscn','[gd_scene format=3]')
        self.put('Demo.csproj','<Project/>')
        result = self.call('test',3,'--suite','scene','--scene','res://Main.tscn')
        self.assertEqual(result.get('scene'),'res://Main.tscn')
        self.assertEqual(result.get('csproj'),'Demo.csproj')

    def test_missing_scene(self):
        self.call('test',2,'--suite','scene','--scene','res://missing.tscn')

    def test_junit(self):
        self.put('model.gd','func f(x):\n    if x: pass')
        dest = self.root/'fail'
        result = self.call('check',1,'--out',dest,'--apply')
        suite = ET.parse(dest/'junit.xml').getroot()
        self.assertEqual(json.loads((dest/'report.json').read_text()),result)
        self.assertEqual(int(suite.get('tests')),len(result['steps']))
        self.assertEqual(suite.get('failures'),'1')

    def test_missing_engine(self):
        d = self.call('test',2,'--suite','boot','--engine','does-not-exist-39474','--apply')
        self.assertEqual([s['status'] for s in d['steps']],['BLOCKED','NOT_RUN'])


class Results(unittest.TestCase):
    def test_runtime_contract(self):
        s = Step('scene',(),'QUALITY PASS scene')
        self.assertEqual(evaluate(s,0,'QUALITY PASS scene')['status'],'PASS')
        for code,log in [(0,''),(1,s.marker),(0,'ERROR: oops\n'+s.marker),
                         (0,s.marker+'\nSCRIPT ERROR: bad'),(0,'prefix '+s.marker)]:
            self.assertEqual(evaluate(s,code,log)['status'],'FAIL')
        self.assertIsNone(evaluate(Step('import',()),1,'bad')['marker'])

    def test_conflicting_markers(self):
        step = Step('scene',(), 'QUALITY PASS scene')
        for prefix in ('','Loading... ','[90%]','progress: \x1b[31m'):
            line = prefix+'QUALITY FAIL expected\x1b[0m'
            with self.subTest(prefix=prefix):
                for out,err in ((line+'\n'+step.marker,''),(step.marker+'\n'+line,''),(step.marker,line)):
                    result = evaluate(step,0,out,err)
                    self.assertEqual(result['status'],'FAIL')
                    self.assertIn('QUALITY FAIL',result['message'])
                self.assertEqual(evaluate(Step('import',()),0,line)['status'],'BLOCKED')

    def test_marker_boundaries(self):
        step = Step('scene',(), 'QUALITY PASS scene')
        for line in ('Example "QUALITY FAIL scene"', 'Example: `QUALITY FAIL`',
                     'QUALITY FAILURE is a word', 'NOTQUALITY FAIL', 'Example QUALITY FAILING'):
            with self.subTest(line=line):
                self.assertEqual(evaluate(step,0,line+'\n'+step.marker)['status'],'PASS')

    def test_diagnostic_matrix(self):
        step = Step('scene',(), 'QUALITY PASS scene')
        failures = [
            'QUALITY FAIL', 'QUALITY FAIL!', 'QUALITY FAIL.', 'QUALITY FAIL: reason',
            '[90%]QUALITY FAIL (reason)', 'Loading... \x1b[31mQUALITY FAIL\x1b[0m!',
            '"example" QUALITY FAIL?', '{"note":"ok"} QUALITY FAIL!',
            'QUALITY FAIL — details', 'ERROR: failed', 'SCRIPT ERROR: failed', 'FAIL check',
        ]
        data = [
            'QUALITY FAILURE', 'NOTQUALITY FAIL', 'QUALITY FAIL_more', 'QUALITY FAIL2',
            '"Example QUALITY FAIL scene"', "'Example QUALITY FAIL scene'",
            '\x60Example QUALITY FAIL scene\x60', 'Example "QUALITY FAIL!"',
            json.dumps({'note':'Example QUALITY FAIL scene'}),
            json.dumps(['say "QUALITY FAIL!" now',{'x':'QUALITY FAIL'}]),
            'prefix '+json.dumps({'nested':{'note':'Example QUALITY FAIL!'}}),
            'Example ERROR: in docs', 'quoted "QUALITY FAIL" and "QUALITY FAIL!"',
        ]
        for sep in ('\u0085','\u2028','\u2029'):
            for token in ('QUALITY FAIL!', 'ERROR: example',step.marker):
                line = json.dumps({'note':'example'+sep+token+sep+'only'},ensure_ascii=False)
                data.append(line)
                with self.subTest(sep=sep,token=token):
                    self.assertIn(sep,line)
                    for out,err in ((line,''),('',line)):
                        result = evaluate(step,0,out,err)
                        self.assertEqual(result['status'],'FAIL')
                        self.assertIsNone(result['marker'])
                        self.assertEqual(result['message'],'Missing success marker')
        for expected,lines in (('FAIL',failures),('PASS',data)):
            for line in lines:
                for out,err in ((line+'\n'+step.marker,''),(step.marker+'\n'+line,''),(step.marker,line)):
                    with self.subTest(expected=expected,out=out,err=err):
                        self.assertEqual(evaluate(step,0,out,err)['status'],expected)
                        self.assertEqual(evaluate(step,1,out,err)['status'],'FAIL')
                with self.subTest(editor=line):
                    status = evaluate(Step('import',()),0,line)['status']
                    self.assertEqual(status,'BLOCKED' if expected=='FAIL' else 'PASS')

    def test_process_line_endings(self):
        step = Step('scene',(), 'QUALITY PASS scene')
        for eol in ('\n','\r\n','\r'):
            with self.subTest(eol=eol):
                log = 'progress'+eol+step.marker+eol
                self.assertEqual(evaluate(step,0,log)['status'],'PASS')
                self.assertEqual(evaluate(step,0,log+'QUALITY FAIL!')['status'],'FAIL')
                self.assertEqual(evaluate(step,0,log,'message'+eol+'ERROR: error')['status'],'FAIL')

    def test_diagnostic_number_and_section_boundaries(self):
        from quality_runtime import diagnostic_config
        for prefix in ('[application]Other=1e','[application]Other=-0.25E+',
                       '[\ufeffapplication]','[\ufeff application ]Other=1e-'):
            with self.subTest(prefix=prefix):
                data = prefix+'run/disable_stderr.windows=true ; keep\r\n'
                self.assertEqual(diagnostic_config(data),data.replace('true','false'))
                with self.assertRaises(ValueError):
                    diagnostic_config(prefix+'config/project_settings_override="res://other.cfg"')
        for prefix in ('[application]Other=1 e','[application]Other=1e0e',
                       '[ \ufeffapplication]','[\ufeff\ufeffapplication]','[application\ufeff]'):
            data = prefix+'run/disable_stderr=true'
            self.assertEqual(diagnostic_config(data),data)

    def test_adjacent_settings(self):
        from quality_runtime import diagnostic_config
        for prefix in ('[application]', '[application] ', '[application]\nconfig/name="A" ',
                       '[application]\nconfig/name="A"\r', 'x=true [application]n=1 ',
                       '[other]s="a"[application]s=&"s"', '[application]#tag=1 ',
                       '[application]v=Vector2(1,2)', '[application]values=[1,2] ',
                       '[application]x={"a":[{"text":"run/disable_stderr=true"}]}'):
            with self.subTest(prefix=prefix):
                tail = ' [other]run/disable_stderr=true ; keep\n'
                data = prefix+'run/disable_stderr=true'+tail
                self.assertEqual(diagnostic_config(data),prefix+'run/disable_stderr=false'+tail)
        for pad in ('\u00a0','\u2002'):
            for section in (pad+'application','application'+pad):
                data = '['+section+']\nrun/disable_stderr=true\n'
                self.assertEqual(diagnostic_config(data),data)

    def test_ambiguous_inline_settings(self):
        from quality_runtime import diagnostic_config
        for other in ('config/project_settings_override="res://other.cfg"',
                      'run/disable_stderr=1','x=Unknown run/disable_stderr=true',
                      'v=Array[int]([1,2] run/disable_stderr=true'):
            with self.subTest(other=other), self.assertRaises(ValueError):
                diagnostic_config('[application]name="sample" '+other)

    def test_late_inline_settings(self):
        with tempfile.TemporaryDirectory() as name:
            temp = Path(name).resolve()
            root = temp/'workspace'
            root.mkdir()
            path = root/'override.cfg'
            def launch(step,*unused):
                if step.name=='import':
                    path.write_bytes(b'[application]x="test"run/disable_stderr=true')
                else:
                    self.assertEqual(path.read_bytes(),b'[application]x="test"run/disable_stderr=false')
                return dict(name=step.name,status='PASS')
            with patch('quality_runtime.execute',side_effect=launch):
                rows = perform(SimpleNamespace(isolate_android_run=True),root,
                               [Step('import',()),Step('boot',())],temp)
                self.assertEqual([r['status'] for r in rows],['PASS','PASS'])

    def test_equivalent_setting_names(self):
        from quality_runtime import enable_diagnostics
        for file in ('project.godot','override.cfg'):
            for key in ('run /disable_stderr','run/disable_ stderr','run/disable_stde\trr.windows',
                        r'"run/disable_\u0073tderr"',r'"run/disable_\U000073tderr"'):
                with self.subTest(file=file,key=key), tempfile.TemporaryDirectory() as name:
                    root = Path(name)
                    config = root/file
                    data = ('\ufeff[application]\r\n'+key+' = true ; keep\r\n'
                            '"run/disable_ stderr"=true\nrun/disable_\u00a0stderr=true\n')
                    config.write_bytes(data.encode())
                    enable_diagnostics(root)
                    self.assertEqual(config.read_bytes(),data.replace('= true','= false').encode())

    def test_hidden_custom_override(self):
        from quality_runtime import enable_diagnostics
        for key in ('config/project_ settings_override',r'"config/project_\u0073ettings_override"'):
            with self.subTest(key=key), tempfile.TemporaryDirectory() as name:
                path = Path(name)/'project.godot'
                path.write_text('[application]\n'+key+'="res://other.cfg"')
                with self.assertRaisesRegex(ValueError,'Custom project override'):
                    enable_diagnostics(path.parent)

    def test_structured_orbit_marker(self):
        step = runtime_steps('orbit',None)[0]
        for checks,failures,want in [(78,[],'PASS'),(77,[],'FAIL'),(78,['error'],'FAIL')]:
            line = json.dumps(dict(note='Example\u2028QUALITY FAIL!',checks=checks,failures=failures),
                              ensure_ascii=False)
            self.assertEqual(evaluate(step,0,line)['status'],want)

    def test_late_settings(self):
        with tempfile.TemporaryDirectory() as name:
            temp = Path(name).resolve()
            root = temp/'workspace'
            root.mkdir()
            config = root/'project.godot'
            override = root/'override.cfg'
            muted = '[application]\nrun/disable_stde rr=true\n'
            config.write_text('[application]\n')
            def launch(step,*unused):
                if step.name=='build':
                    config.write_text(muted)
                else:
                    self.assertNotIn('=true',config.read_text())
                    if override.exists():
                        self.assertNotIn('=true',override.read_text())
                    if step.name=='import':
                        override.write_text(muted)
                    elif step.name=='assembly':
                        override.unlink()
                        config.write_text(muted)
                return dict(name=step.name,status='PASS')
            steps = [Step('build',(),tool='dotnet'),Step('import',()),*runtime_steps('cars',None)]
            args = SimpleNamespace(isolate_android_run=True)
            with patch('quality_runtime.execute',side_effect=launch):
                rows = perform(args,root,steps,temp)
            self.assertEqual([r['status'] for r in rows],['PASS']*4)

    def test_late_unverifiable_settings_stop_execution(self):
        with tempfile.TemporaryDirectory() as name:
            temp = Path(name).resolve()
            root = temp/'workspace'
            root.mkdir()
            (root/'project.godot').write_text('[application]\n')
            def launch(step,*unused):
                (root/'override.cfg').write_text('[application]\nrun /disable_stderr=1\n')
                return dict(name=step.name,status='PASS')
            steps = [Step('import',()),*runtime_steps('cars',None)]
            with patch('quality_runtime.execute',side_effect=launch) as call:
                rows = perform(SimpleNamespace(isolate_android_run=False),root,steps,temp)
            self.assertEqual([r['status'] for r in rows],['PASS','BLOCKED','NOT_RUN'])
            self.assertEqual(call.call_count,1)
            self.assertIn('override.cfg',rows[1]['message'])

    def test_separate_diagnostics(self):
        step = Step('scene',(), 'QUALITY PASS scene')
        args = SimpleNamespace(engine=sys.executable,timeout=1)
        for out, err, want in [('Loading... \n'+step.marker, 'ERROR: failed', 'FAIL'),
                               ('',step.marker,'FAIL'), (step.marker,'WARNING: note','PASS')]:
            result = subprocess.CompletedProcess([],0,out,err)
            with patch('quality_runtime.subprocess.run',return_value=result) as call:
                row = execute(step,args,Path.cwd(),{'XDG_DATA_HOME':'temp/data'})
            self.assertEqual(row['status'],want)
            self.assertEqual(call.call_args.kwargs['stderr'],subprocess.PIPE)
            if want=='PASS':
                self.assertEqual(row['warnings'],[err])

    def test_joined_diagnostic_with_engine_context(self):
        step = Step('scene',(), 'QUALITY PASS scene')
        for label in ('ERROR:', 'SCRIPT ERROR:'):
            line = 'Loading... \x1b[31m'+label+' failed\x1b[0m\n   at: push_error (x:1)\n'
            self.assertEqual(evaluate(step,0,line+step.marker)['status'],'FAIL')
            self.assertEqual(evaluate(Step('import',()),0,line)['status'],'BLOCKED')
        self.assertEqual(evaluate(step,0,'Example ERROR: in docs\n'+step.marker)['status'],'PASS')

    def test_inactive_change_stops_scene(self):
        with tempfile.TemporaryDirectory() as name:
            temp = Path(name).resolve()
            root = temp/'workspace'
            root.mkdir()
            args = SimpleNamespace(engine=sys.executable,timeout=1,isolate_android_run=True)
            def editor(*a,**kw):
                (root/'export_presets.cfg').write_bytes(b'; created')
                return subprocess.CompletedProcess([],0,'')
            with patch('quality_runtime.subprocess.run',side_effect=editor) as run:
                rows = perform(args,root,[Step('editor_scan',()), Step('boot',())],temp)
            self.assertEqual([r['status'] for r in rows],['BLOCKED','NOT_RUN'])
            self.assertEqual(run.call_count,1)
            self.assertEqual(rows[0]['android_run']['action'],'blocked')

    def test_colored_error(self):
        log = '\x1b[31mERROR: fail\x1b[0m\nQUALITY PASS scene'
        self.assertEqual(evaluate(Step('scene',(),'QUALITY PASS scene'),0,log)['status'],'FAIL')

    def test_required_coverage(self):
        for suite,index,good,bad in [
            ('atlas',0,'ATLAS PASS 29','ATLAS PASS 1'),
            ('workshop',0,'WORKSHOP PASS 46','WORKSHOP PASS 45'),
            ('cars',0,'QUALITY PASS assembly checks=1415 parts=207 locks=18',
             'QUALITY PASS assembly checks=1415 parts=206 locks=18'),
            ('cars',1,'QUALITY PASS reload checks=21 parts=0 locks=0',
             'QUALITY PASS reload checks=1 parts=0 locks=0')]:
            step = runtime_steps(suite,None)[index]
            self.assertEqual(evaluate(step,0,good)['status'],'PASS')
            self.assertEqual(evaluate(step,0,bad)['status'],'FAIL')

    def test_editor_failure(self):
        for name in ('editor_scan','import'):
            self.assertEqual(evaluate(Step(name,()),0,'ERROR: fixture')['status'],'BLOCKED')
        self.assertEqual(evaluate(Step('scene',()),-6,'')['status'],'BLOCKED')

    def test_unreliable(self):
        self.assertEqual(outcome([]),'BLOCKED')
        self.assertEqual(outcome([dict(status='PASS'),dict(status='NOT_RUN')]),'NOT_RUN')
        self.assertEqual(outcome([dict(status='FAIL'),dict(status='NOT_RUN')]),'FAIL')

    def test_timeout(self):
        args = SimpleNamespace(engine=sys.executable,timeout=1)
        with patch('quality_runtime.subprocess.run',side_effect=subprocess.TimeoutExpired([],1)):
            self.assertEqual(execute(Step('boot',()),args,Path.cwd(),{'XDG_DATA_HOME':'temp/data'})['status'],'BLOCKED')


if __name__ == '__main__':
    unittest.main()
