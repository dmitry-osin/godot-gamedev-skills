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
