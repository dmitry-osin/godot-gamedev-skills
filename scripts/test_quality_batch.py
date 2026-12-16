"""Integration boundaries with a simulated engine and real temporary files."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from quality_runtime import execute, process_options, run
from quality_cases import cases
from quality_report import decisions, finish_decisions, junit
from quality_suites import Step


class Batch(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        game = Path(temp.name)/'game'
        game.mkdir()
        (game/'project.godot').write_text('[application]\nconfig/name="Test"\n')
        (game/'check.gd').touch()
        (game/'test.csproj').touch()
        manifest = game.parent/'matrix.json'
        entry = dict(suite='script',script='res://check.gd',expect='PASS')
        manifest.write_text(json.dumps([dict(suite='boot'),dict(entry,id='a'),
                                        dict(entry,id='b',display='windowed',resolution='1280x573')]))
        args = SimpleNamespace(project=game,matrix=manifest,suite='matrix',scene=None,csproj=None,
                               workspace=None,apply=True,isolate_android_run=False,timeout=10,
                               engine=sys.executable,skip=['cars=incompatible'])
        args.cases = cases(args)
        self.args = args

    def test_prepare_once_isolate_cases(self):
        calls = []
        profiles = set()
        def engine(step,args,root,env):
            calls.append(step.name)
            save = root/'res.save'
            if step.name=='editor_scan':
                (root/'import.cache').touch()
            if step.name in ('boot','script.a','script.b'):
                self.assertTrue((root/'import.cache').exists())
                self.assertFalse(save.exists())
                save.touch()
                profiles.add(((root/'project.godot').read_text(),env['XDG_DATA_HOME']))
            return dict(name=step.name,status='PASS')
        with patch('quality_runtime.execute', side_effect=engine):
            self.assertEqual(len(run(self.args)),5)
        self.assertEqual(calls,['build','editor_scan','boot','script.a','script.b'])
        self.assertEqual(len({p for p,_ in profiles}),3)
        self.assertEqual(len({h for _,h in profiles}),3)
        self.assertFalse((self.args.project/'res.save').exists())

    def test_fail_fast(self):
        def engine(step,*unused):
            return dict(name=step.name,status='FAIL' if step.name=='script.a' else 'PASS')
        with patch('quality_runtime.execute',side_effect=engine):
            rows = run(self.args)
        self.assertEqual([r['status'] for r in rows],['PASS']*3+['FAIL','NOT_RUN'])

    def test_display(self):
        step = self.args.cases[-1]
        env = {'XDG_DATA_HOME':'temp/data'}
        root = self.args.project
        with patch('quality_runtime.display_available',return_value=True):
            cmd,_ = process_options(step,self.args,root,env)
            self.assertEqual(cmd[1:],['--windowed','--path',str(root),'--resolution','1280x573'])
        with patch('quality_runtime.display_available',return_value=False), patch('subprocess.run') as proc:
            row = execute(step,self.args,root,env)
            self.assertEqual(row['status'],'BLOCKED')
            proc.assert_not_called()
            self.assertIn('--headless',process_options(Step('import',()),self.args,root,env)[0])

    def test_timeout(self):
        with patch('subprocess.run',side_effect=subprocess.TimeoutExpired([],1)):
            row = execute(self.args.cases[1],self.args,self.args.project,{'XDG_DATA_HOME':'temp/data'})
            self.assertEqual(row['status'],'FAIL')

    def test_decisions(self):
        rows = decisions(self.args)
        report = dict(steps=[dict(name='boot',status='PASS'),
                             dict(name='script.a',status='BLOCKED',message='Display unavailable'),
                             dict(name='script.b',status='NOT_RUN',message='Earlier step failed')],
                      decisions=rows)
        finish_decisions(report)
        self.assertEqual([x['decision'] for x in rows],['used','blocked','skipped','skipped'])
        invalid = dict(suite='matrix',steps=[dict(name='input',status='BLOCKED',message='Invalid')])
        finish_decisions(invalid)
        self.assertEqual(invalid['decisions'][0]['decision'],'blocked')

    def test_preview_skips(self):
        self.args.apply = False
        with patch('quality_runtime.perform') as call:
            steps = run(self.args)
            call.assert_not_called()
        self.assertTrue(all(s['status']=='NOT_RUN' for s in steps))
        rows = decisions(self.args)
        self.assertEqual(rows[-1]['reason'],'incompatible')
        xml = ET.fromstring(junit(dict(steps=steps,mode='test',decisions=rows)))
        self.assertEqual(xml.get('skipped'),'5')
        self.assertEqual([json.loads(p.get('value')) for p in xml.findall('properties/property')],rows)
