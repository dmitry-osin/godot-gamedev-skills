"""Offline checks for approval, review, rollback and failure handling. Author: Dmitry Osin."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
sys.dont_write_bytecode = True
import flow_checks as checks
import godot_flow as flow
import flow_edits as edits
import flow_opencode as client
from flow_workspace import mapped, save, script, snapshot, verify
from flow_plan import create, proposal
from quality_scan import digest
from quality_report import junit

PLAN = dict(steps=['Adjust score'],checks=['Test three'],risks=[])
PASS = dict(status='PASS',steps=[dict(name='project_scene',status='PASS')])
FAIL = dict(status='FAIL',steps=[dict(name='project_scene',status='FAIL',exit_code=1)])
CRASH = dict(status='FAIL',steps=[dict(name='editor_scan',status='FAIL',exit_code=-6)])


def edit(old='return 0',new='return 1',path='Score.gd'):
    return dict(edits=[dict(old=old,new=new,path=path)])


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root = base/'game'
        self.root.mkdir()
        self.dest = base/'session'
        (self.root/'project.godot').write_text('[application]\nconfig/name="Score"')
        self.original = b'func score():\r\n\treturn 0\r\n'
        self.file = self.root/'Score.gd'
        self.file.write_bytes(self.original)
        (self.root/'Tests.gd').write_text('extends Node')
        self.args = SimpleNamespace(project=self.root,session=self.dest,goal='Change score',project_id='sample',
                       edit=['Score.gd'],context=['Tests.gd'],repairs=1,contract=None,csproj=None,apply=True,feedback=False,
                       scene=None,suite='boot',engine=sys.executable,opencode=sys.executable,
                       planner=client.MODELS[0],builder=client.MODELS[1])

    def plan(self):
        with patch.object(client,'ask',return_value=PLAN):
            result = create(self.args)
        self.args.approve = result['plan_id']
        return result['plan']

    def build(self,reports):
        self.info = self.plan()
        steps = iter([PASS]+reports)
        def check(info,root,folder,baseline=None):
            data = next(steps)
            folder.mkdir()
            save(folder/'report.json',data)
            (folder/'junit.xml').write_bytes(b'<testsuite/>')
            return data
        patches = [edit(),edit('return 1','return 2')]
        with patch.dict(os.environ,DEEPSEEK_API_KEY='offline-placeholder'), \
                patch.object(client,'ask',side_effect=patches) as model, patch.object(checks,'check',check):
            result = checks.run(self.dest,self.info,self.args)
            self.calls = model.call_count
        self.assertEqual(self.file.read_bytes(),self.original)
        self.args.mode = 'publish'
        self.args.approve = result.get('candidate_id')
        return result

    def publish(self):
        return edits.publish(self.dest,self.info,self.args)

    def test_preview(self):
        self.args.apply = False
        with patch.object(client,'ask') as ask:
            self.assertEqual(create(self.args)['status'],'PREVIEW')
            ask.assert_not_called()
        self.assertFalse(self.dest.exists())

    def test_android_isolation_in_approval(self):
        self.args.apply = False
        strict = create(self.args)['plan']
        self.args.isolate_android_run = True
        isolated = create(self.args)['plan']
        self.assertNotEqual(digest(strict),digest(isolated))
        self.assertNotIn('isolate_android_run',strict)
        flag = '--isolate-android-run'
        self.assertIn(flag,checks.check_args(isolated,self.root,self.dest,'base'))
        self.assertNotIn(flag,checks.check_args(isolated,self.root,self.dest,None))
        self.assertNotIn(flag,checks.check_args(strict,self.root,self.dest,'base'))

    def test_approval(self):
        plan = self.plan()
        plan['goal'] += ' changed'
        with self.assertRaises(ValueError):
            checks.run(self.dest,plan,self.args)
        self.assertFalse((self.dest/'started.json').exists())

    def test_source_drift(self):
        plan = self.plan()
        (self.root/'Tests.gd').write_text('changed')
        with self.assertRaises(ValueError):
            checks.run(self.dest,plan,self.args)

    def test_contract(self):
        contract = self.dest.parent/'work.json'
        row = dict(kind='existing',owner='A',criterion='AC',dependsOn=[],path='Score.gd')
        data = dict(id='GAME',tasks=[dict(id='A')],criteria=[dict(id='AC',checks=[dict(task='A')])],fileMap=[row])
        save(contract,data)
        self.args.contract = contract
        plan = self.plan()
        verify(plan)
        data['id']='OTHER'
        save(contract,data)
        with self.assertRaises(ValueError):
            verify(plan)
        for field,value in [('owner','bad'),('dependsOn',['missing']),('kind','new')]:
            data['fileMap'] = [{**row,field:value}]
            save(contract,data)
            with self.assertRaises(ValueError):
                mapped(contract,plan['files'])

    def test_existing_dependency_and_stale_contract(self):
        contract = self.dest.parent/'work.json'
        row = dict(kind='existing',owner='A',criterion='AC',dependsOn=['Tests.gd'],path='Score.gd')
        data = dict(id='GAME',tasks=[dict(id='A')],criteria=[dict(id='AC',checks=[dict(task='A')])],fileMap=[row])
        save(contract,data)
        self.args.contract = contract
        plan = self.plan()
        self.assertTrue(flow.status(self.dest,plan)['contract_current'])
        data['id']='OTHER'
        save(contract,data)
        self.assertEqual(flow.status(self.dest,plan)['status'],'STALE')
        for deps in [['Score.gd'],['Tests.gd','Tests.gd'],['../work.json']]:
            row['dependsOn'] = deps
            save(contract,data)
            with self.assertRaises(ValueError):
                mapped(contract,plan['files'],self.root)

    def test_mismatched_results(self):
        self.dest.mkdir()
        (self.dest/'junit.xml').write_text('<testsuite><testcase name="project_scene"/></testsuite>')
        checks.validate_reports(PASS,self.dest)
        with self.assertRaises(ValueError):
            checks.validate_reports(FAIL,self.dest)

    def cars_report(self):
        def passed(name,**data):
            return dict(name=name,status='PASS',**data)
        preset = b'[preset.0]\nname="Phone"\nplatform="Android"\nrunnable=true\n'
        (self.root/'export_presets.cfg').write_bytes(preset)
        meta = dict(action='detached',restored=True,sha256=hashlib.sha256(preset).hexdigest())
        rows = [passed('analysis'),passed('architecture'),passed('quality'),
                passed('import',exit_code=0,android_run=meta),
                passed('assembly',exit_code=0,marker='QUALITY PASS assembly checks=1415 parts=207 locks=18'),
                passed('reload',exit_code=0,marker='QUALITY PASS reload checks=21 parts=0 locks=0')]
        return dict(schema='gd-quality-report-1',suite='cars',mode='check',steps=rows,status='PASS',
                    scan=dict(project='sample',errors=[],blockers=[]),comparison=dict(regressions=[]))

    def check_cars(self,report,xml=None,isolated=True,baseline='base'):
        info = dict(project_id='sample',suite='cars',engine=sys.executable,scene=None,csproj=None,dotnet=None)
        if isolated:
            info['isolate_android_run'] = True
        self.dest.mkdir(exist_ok=True)
        save(self.dest/'report.json',report)
        (self.dest/'junit.xml').write_bytes(xml or junit(report))
        with patch.object(checks.subprocess,'run',return_value=SimpleNamespace(returncode=0)):
            return checks.check(info,self.root,self.dest,baseline)

    def test_cars_report_controls(self):
        data = self.cars_report()
        self.assertEqual(self.check_cars(data),data)
        row = data['steps'][3]
        row['android_run'] = dict(action='unchanged',restored=None)
        path = self.root/'export_presets.cfg'
        path.write_bytes(path.read_bytes().replace(b'true',b'false'))
        self.assertEqual(self.check_cars(data),data)
        path.unlink()
        row['name'] = 'editor_scan'
        self.assertEqual(self.check_cars(data),data)
        del row['android_run']
        self.assertEqual(self.check_cars(data,isolated=False),data)

    def test_scene_and_build_identity(self):
        for name in ('First.tscn','Other.tscn','App.csproj','Other.csproj'):
            (self.root/name).write_text('')
        data = self.cars_report()
        data.update(suite='scene',scene='res://First.tscn',csproj='App.csproj')
        data['steps'][4:] = [dict(name='project_scene',status='PASS',exit_code=0,marker='QUALITY PASS scene')]
        data['steps'].insert(3,dict(name='build',status='PASS',exit_code=0))
        info = dict(project_id='sample',suite='scene',engine=sys.executable,scene=data['scene'],
                    csproj=data['csproj'],dotnet=sys.executable,isolate_android_run=True)
        self.dest.mkdir()
        def verify_target(report,xml):
            save(self.dest/'report.json',report)
            (self.dest/'junit.xml').write_bytes(xml)
            with patch.object(checks.subprocess,'run',return_value=SimpleNamespace(returncode=0)):
                return checks.check(info,self.root,self.dest,'base')
        self.assertEqual(verify_target(data,junit(data)),data)
        for key,other in [('scene','res://Other.tscn'),('csproj','Other.csproj')]:
            wrong = {**data,key:other}
            missing = data.copy()
            del missing[key]
            for report,xml in [(wrong,junit(wrong)),(missing,junit(missing)),(data,junit(wrong))]:
                with self.subTest(key=key,target=report.get(key)), self.assertRaises(ValueError):
                    verify_target(report,xml)

    def test_isolation_matches_source(self):
        for case in ('hash','unchanged','inactive'):
            data = self.cars_report()
            row = data['steps'][3]
            if case=='hash':
                row['android_run']['sha256'] = '0'*64
            elif case=='unchanged':
                row['android_run'] = dict(action='unchanged',restored=None)
            else:
                (self.root/'export_presets.cfg').write_bytes(b'')
                row['android_run']['sha256'] = hashlib.sha256(b'').hexdigest()
            with self.subTest(case=case),self.assertRaises(ValueError):
                self.check_cars(data)

    def test_static_evidence(self):
        for key in ('errors','blockers','regressions','project'):
            for value in (['finding'],None,'another-project'):
                data = self.cars_report()
                obj = data['comparison' if key=='regressions' else 'scan']
                if value is None:
                    del obj[key]
                else:
                    obj[key] = value
                with self.subTest(key=key,value=value),self.assertRaises(ValueError):
                    self.check_cars(data)

    def test_baseline_evidence(self):
        data = self.cars_report()
        data.update(mode='baseline',suite=None,steps=data['steps'][:3])
        data['steps'][2]['name']='baseline'
        del data['comparison']
        self.assertEqual(self.check_cars(data,baseline=None),data)
        data['scan']['errors'] = ['unreadable']
        with self.assertRaises(ValueError):
            self.check_cars(data,baseline=None)

    def test_isolation_evidence(self):
        data = self.cars_report()
        row = data['steps'][3]
        xml = junit(data).replace(b'true',b'false')
        with self.assertRaises(ValueError):
            self.check_cars(data,xml)
        for action in ('detached','planned','blocked'):
            row['android_run'].update(action=action,restored=False)
            with self.subTest(action=action),self.assertRaises(ValueError):
                self.check_cars(data)
        del row['android_run']
        with self.assertRaises(ValueError):
            self.check_cars(data)

    def test_incomplete_or_wrong_suite(self):
        for case in ('missing','swapped','suite','marker','code','editor'):
            data = self.cars_report()
            rows = data['steps']
            if case=='missing':
                rows.pop()
            elif case=='swapped':
                rows[-2:] = rows[-2:][::-1]
            elif case=='suite':
                data['suite'] = 'boot'
            elif case=='marker':
                rows[-2]['marker'] = 'QUALITY PASS assembly checks=1 parts=1 locks=0'
            elif case=='code':
                rows[-1]['exit_code'] = 1
            else:
                rows[3]['name'] = 'editor_scan'
            with self.subTest(case=case),self.assertRaises(ValueError):
                self.check_cars(data)

    def test_failed_call_remembered(self):
        self.plan()
        self.args.mode = 'run'
        with patch.dict(os.environ,DEEPSEEK_API_KEY='local-only'), patch.object(checks,'check',return_value=PASS), \
                patch.object(client,'ask',side_effect=ValueError('client unavailable')):
            self.assertEqual(flow.execute(self.args)['status'],'BLOCKED')
        self.args.mode = 'status'
        self.assertEqual(flow.execute(self.args)['message'],'client unavailable')

    def test_missing_candidate(self):
        result = self.build([PASS])
        save(self.dest/'outcome.json',result)
        (self.dest/'ready.json').unlink()
        with self.assertRaises(OSError):
            flow.status(self.dest,self.info)

    def test_scope(self):
        for name in ['../game/Score.gd',str(self.file),'project.godot','.opencode/Score.gd','C:/x.cs','./Score.gd']:
            with self.assertRaises(ValueError):
                script(self.root,name)
        self.args.session = self.root/'state'
        with self.assertRaises(ValueError):
            create(self.args)

    def test_links(self):
        try:
            (self.root/'link.gd').symlink_to(self.file)
        except OSError:
            self.skipTest('Host cannot create symlinks')
        with self.assertRaises(ValueError):
            snapshot(self.root)

    def test_edits(self):
        for data in [edit(path='Tests.gd'),edit('missing'),edit('r'),edit(''),edit(new='return 0'),
                     dict(edits=[]),dict(edits=edit()['edits']*2)]:
            with self.assertRaises(ValueError):
                edits.revise(data,self.root,['Score.gd'])
        self.assertEqual(self.file.read_bytes(),self.original)

    def test_only_reviewed_bytes(self):
        self.build([FAIL,PASS])
        self.assertEqual(self.calls,2)
        self.publish()
        self.assertEqual(self.file.read_bytes(),self.original.replace(b'0',b'2'))
        with self.assertRaises(ValueError):
            self.publish()
        self.args.mode='rollback'
        self.publish()
        self.assertEqual(self.file.read_bytes(),self.original)

    def test_tamper(self):
        self.build([PASS])
        for name in ('review.diff','after/Score.gd','before/Score.gd','attempt-1/report.json','attempt-1/junit.xml'):
            path = self.dest/name
            original = path.read_bytes()
            path.write_bytes(b'changed')
            with self.assertRaises(ValueError):
                self.publish()
            path.write_bytes(original)

    def test_stale_rollback(self):
        self.build([PASS])
        self.publish()
        self.file.write_bytes(b'personal work')
        self.args.mode='rollback'
        with self.assertRaises(ValueError):
            self.publish()
        self.assertEqual(self.file.read_bytes(),b'personal work')

    def test_failed_commit(self):
        other = self.root/'Tests.gd'
        batch = [(self.file,self.original,b'new'),(other,b'wrong',b'new')]
        with self.assertRaises(ValueError):
            edits.commit(batch,self.root,'invalid')
        self.assertEqual(self.file.read_bytes(),self.original)

    def test_crash(self):
        result = self.build([CRASH])
        self.assertEqual((self.calls,result['status']),(1,'BLOCKED'))
        self.assertFalse((self.dest/'ready.json').exists())

    def test_analysis_blocked(self):
        result = self.build([dict(status='BLOCKED',steps=[])])
        self.assertEqual((self.calls,result['status']),(1,'BLOCKED'))

    def test_feedback(self):
        message = 'QUALITY FAIL score'
        report = dict(steps=[dict(name='project_scene',status='FAIL',message=message+'\nsecond line')])
        self.assertNotIn('messages',checks.diagnostics(report))
        self.assertEqual(checks.diagnostics(report,True)['messages'],[message])

    def test_limit(self):
        result = self.build([FAIL,FAIL])
        self.assertEqual((self.calls,result['status']),(2,'FAIL'))
        self.assertFalse((self.dest/'ready.json').exists())
        self.args.approve=digest(self.info)
        with self.assertRaises(ValueError):
            checks.run(self.dest,self.info,self.args)

    def test_no_repair(self):
        self.args.repairs=0
        self.assertEqual(self.build([FAIL])['status'],'FAIL')
        self.assertEqual(self.calls,1)


class Protocol(unittest.TestCase):
    def test_event_stream(self):
        def event(kind,**part):
            return json.dumps(dict(type=kind,sessionID='s',part=part))
        text = event('text',text=json.dumps(PLAN))
        start,end = event('step_start'),event('step_finish',reason='stop')
        self.assertEqual(client.reply('\n'.join([start,text,end])),PLAN)
        for bad in [event('error'),event('tool_use'),event('text',text='{"a":1,"a":2}'),
                    event('text',text='{"blocked":true}'),event('text',text='invalid')]:
            with self.assertRaises(ValueError):
                client.reply('\n'.join([start,bad,end]))
        for output in ['',start,start+'\n'+text,end,'{}']:
            with self.assertRaises((ValueError,KeyError)):
                client.reply(output)

    def test_environment(self):
        with patch.dict(os.environ,DEEPSEEK_API_KEY='offline-placeholder',OTHER='private'), tempfile.TemporaryDirectory() as td:
            env = client.environment(Path(td),client.MODELS[0])
            self.assertNotIn('OTHER',env)
            self.assertNotIn('offline-placeholder',Path(env['OPENCODE_CONFIG']).read_text())
            self.assertEqual(client.config(client.MODELS[1])['permission'],{'*':'deny'})

    def test_missing_key(self):
        with patch.dict(os.environ,DEEPSEEK_API_KEY=''),patch('subprocess.run') as proc:
            with self.assertRaises(ValueError):
                client.ask(sys.executable,client.MODELS[0],dict(phase='plan'))
            proc.assert_not_called()

    def test_plan_schema(self):
        for obj in [dict(steps=[]),{**PLAN,'checks':[]},{**PLAN,'exec':'run'},{**PLAN,'steps':[1]}]:
            with self.assertRaises(ValueError):
                proposal(obj)


if __name__=='__main__':
    unittest.main()
