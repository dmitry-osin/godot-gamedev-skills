"""Bound the build, test and repair cycle. Author: Dmitry Osin."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import flow_opencode as client
from benchmark import ignored, require
from flow_workspace import save, snapshot, verify
from flow_plan import request
from flow_edits import bundle, revise
from quality_report import EXIT, outcome
from quality_scan import digest, read_json

QUALITY = Path(__file__).with_name('quality.py')


def check_args(info,root,folder,baseline):
    mode = 'check' if baseline else 'baseline'
    args = [sys.executable,str(QUALITY),mode,'--project',str(root),'--project-id',info['project_id'],
            '--out',str(folder),'--apply']
    if baseline:
        args += ['--baseline',str(baseline),'--suite',info['suite'],'--engine',info['engine']]
        for key in ('scene','csproj','dotnet'):
            if info[key]:
                args += ['--'+key,info[key]]
    return args


def validate_reports(report,folder):
    try:
        suite = ET.parse(folder/'junit.xml').getroot()
    except ET.ParseError as exc:
        raise ValueError('Unreadable JUnit report') from exc
    cases = suite.findall('testcase')
    rows = report['steps']
    require(rows and len(cases)==len(rows),'Incomplete JUnit report')
    tags = {'FAIL':'failure','BLOCKED':'error','NOT_RUN':'skipped'}
    for case,row in zip(cases,rows):
        actual = [child.tag for child in case if child.tag in tags.values()]
        expected = [] if row['status']=='PASS' else [tags[row['status']]]
        require(case.get('name')==row['name'] and actual==expected,'JSON and JUnit disagree')
    require(outcome(rows)==report['status'],'Inconsistent step results')


def check(info,root,folder,baseline=None):
    cmd = check_args(info,root,folder,baseline)
    env = dict(os.environ)
    env.pop('DEEPSEEK_API_KEY',None)
    proc = subprocess.run(cmd,env=env,capture_output=True,timeout=720,
                          creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    require((folder/'report.json').is_file(), 'No quality report')
    report = read_json(folder/'report.json')
    require(proc.returncode==EXIT[report['status']], 'Inconsistent quality status')
    validate_reports(report,folder)
    return report


def decision(report):
    # A failed editor startup provides no evidence about the requested game change.
    for step in report['steps']:
        if step['status']=='FAIL' and (step['name'] in ('editor_scan','import') or step.get('exit_code',0)<0):
            return 'BLOCKED'
    return report['status']


def diagnostics(report,feedback=False):
    failures = [s['name'] for s in report['steps'] if s['status']=='FAIL']
    items = list(report.get('comparison',{}).get('regressions',[]))
    items += report.get('scan',{}).get('blockers',[])
    findings = [{k:v for k,v in item.items() if k in ('rule','path','line','value')} for item in items[:10]]
    data = dict(failed_steps=failures,findings=findings)
    if feedback:
        data['messages'] = [s.get('message','').split('\n')[0][:240] for s in report['steps']
                            if s['name'] in failures][:3]
    return data


def implement(info,work,n,previous):
    phase = 'build' if n==0 else 'repair'
    payload = request(info,work,phase)
    payload.update(plan=info['proposal'],previous=previous)
    reply = client.ask(info['opencode'],info['builder'],payload)
    verify(info)
    return revise(reply,work,info['files'])


def cycle(dest,info,work,history):
    previous = None
    seen = {info['source']}
    for n in range(info['repairs']+1):
        verify(info)
        touched = implement(info,work,n,previous)
        version = snapshot(work)
        require(version not in seen,'No progress or repeated candidate')
        seen.add(version)
        folder = dest/f'attempt-{n+1}'
        report = check(info,work,folder,dest/'baseline'/'baseline.json')
        require(snapshot(work)==version,'Candidate changed during checks')
        outcome = decision(report)
        previous = diagnostics(report,info['feedback'])
        history.append(dict(attempt=n+1,source=version,files=touched,status=outcome,
                            report=folder.name,**previous))
        save(dest/'attempts.json',history)
        if outcome=='PASS':
            return dict(status='READY_FOR_REVIEW',candidate_id=bundle(dest,info,work,folder),
                        attempts=history,diff=str(dest/'review.diff'))
        if outcome!='FAIL':
            return dict(status='BLOCKED',attempts=history)
    return dict(status='FAIL',attempts=history)


def run(dest,info,args):
    require(digest(info)==args.approve,'Plan approval does not match')
    root = verify(info)
    require(not (dest/'started.json').exists(),'Session already started. Inspect status or replan.')
    if not args.apply:
        return dict(status='PREVIEW',max_attempts=1+info['repairs'])
    require(os.environ.get('DEEPSEEK_API_KEY','').strip(),'Missing DEEPSEEK_API_KEY')
    with (dest/'started.json').open('x') as out:
        out.write('"'+args.approve+'"')
    try:
        return checked_copy(dest,info,root)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,ImportError,subprocess.TimeoutExpired) as error:
        reason = 'Process timeout' if isinstance(error,subprocess.TimeoutExpired) else str(error)[:350]
        return dict(status='BLOCKED',message=reason)


def checked_copy(dest,info,root):
    with tempfile.TemporaryDirectory(prefix='gd-work-') as name:
        work = Path(name)/'game'
        require(not work.resolve().is_relative_to(root),'Temporary folder inside project')
        shutil.copytree(root,work,ignore=ignored)
        verify(info,work)
        result = check(info,work,dest/'baseline')
        require(result['status']=='PASS','Cannot establish baseline. Inspect baseline/report.json.')
        return cycle(dest,info,work,[])
