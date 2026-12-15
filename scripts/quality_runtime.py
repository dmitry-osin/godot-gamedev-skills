"""Run an explicit suite in a disposable copy. Author: Dmitry Osin."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import time
from benchmark import ignored, require
from quality_presets import isolated_editor, preview
from quality_suites import isolate, plan


def marker_line(step, log):
    if not step.marker:
        return None
    for line in log.splitlines():
        if step.marker=='orbit_json':
            if orbit_pass(line):
                return line
        elif matches(line,step.marker):
            return line[:250]
    return None


def matches(line,marker):
    if marker.endswith('checks='):
        return cars_marker(line,marker)
    minimum = {'ATLAS PASS ':29, 'WORKSHOP PASS ':46}
    if marker in minimum:
        match = re.fullmatch(re.escape(marker)+r'([1-9][0-9]{0,8})',line)
        return bool(match and int(match[1])>=minimum[marker])
    return line==marker


def cars_marker(line,marker):
    match = re.fullmatch(re.escape(marker)+r'([1-9][0-9]{0,8}) parts=([0-9]{1,9}) locks=([0-9]{1,9})',line)
    if not match:
        return False
    checks,parts,locks = map(int,match.groups())
    if marker=='QUALITY PASS assembly checks=':
        return checks>=1415 and parts==207 and locks==18
    return marker=='QUALITY PASS reload checks=' and checks>=21 and parts==0 and locks==0


def orbit_pass(line):
    if not line.startswith('{'):
        return False
    try:
        data = json.loads(line)
    except ValueError:
        return False
    return isinstance(data,dict) and type(data.get('checks')) is int and data['checks']>=78 and data.get('failures')==[]


def evaluate(step,code,log,stderr=''):
    # A progress message without a newline must not hide a Godot diagnostic.
    log = re.sub(r'\x1b\[[0-9;]*m','',log)
    marker = marker_line(step,log)
    if stderr:
        log += '\n' + re.sub(r'\x1b\[[0-9;]*m','',stderr)
    errors = re.findall(r'(?m)^[ \t]*(?:SCRIPT ERROR:|ERROR:|QUALITY FAIL|FAIL ).*$'
                        r'|(?:SCRIPT ERROR:|ERROR:).*(?=\n[ \t]+at: )',log)
    if code or errors or (step.marker and not marker):
        detail = errors[0].strip() if errors else 'Exit '+str(code)
        if not code and not errors:
            detail = 'Missing success marker'
        status = 'BLOCKED' if step.name in ('editor_scan','import') or code<0 else 'FAIL'
        return dict(name=step.name,status=status,exit_code=code,
                    message=detail,marker=marker,tail=log.strip()[-1200:])
    warnings = [s[:200] for s in log.splitlines() if s.startswith('WARNING:')]
    return dict(name=step.name,status='PASS',exit_code=code,marker=marker,warnings=warnings[:6])


def executable(name):
    found = shutil.which(str(name))
    require(found, 'Required executable not found: '+str(name))
    return str(Path(found).resolve())


def process_options(step,args,root,env):
    if step.tool=='dotnet':
        return [executable(args.dotnet)],env
    home = Path(env['XDG_DATA_HOME']).parent
    isolated = dict(env,XDG_CACHE_HOME=str(home/'cache'),XDG_CONFIG_HOME=str(home/'config'),
                    XDG_STATE_HOME=str(home/'state'))
    if os.name=='nt':
        isolated.update(APPDATA=str(home/'data'),LOCALAPPDATA=str(home/'local'))
    return [executable(args.engine),'--headless','--path',str(root)],isolated


def execute(step,args,root,env):
    start = time.monotonic()
    try:
        cmd,env = process_options(step,args,root,env)
        p = subprocess.run(cmd+list(step.args),cwd=root,env=env,stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE,timeout=args.timeout,text=True,
                           encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        result = evaluate(step,p.returncode,p.stdout.replace(str(root),'<game>'),
                          (p.stderr or '').replace(str(root),'<game>'))
    except subprocess.TimeoutExpired:
        result = dict(name=step.name,status='BLOCKED',message='Timeout')
    except (OSError,ValueError) as exc:
        result = dict(name=step.name,status='BLOCKED',message=str(exc))
    result['seconds'] = round(time.monotonic()-start,3)
    return result


def editor_result(step, args, root, env, temp):
    info = dict(action='blocked', restored=None)
    result = dict(name=step.name)
    try:
        with isolated_editor(root, temp/'workspace', info):
            result = execute(step, args, root, env)
    except (OSError, ValueError) as exc:
        message = str(exc)
        if result.get('message'):
            message = result['message'] + ' | ' + message
        result.update(status='BLOCKED', message=message)
    result['android_run'] = info
    return result


def perform(args, root, steps, temp):
    env = dict(os.environ,GODOT_MCP_RUNTIME='0',XDG_DATA_HOME=str(temp/'data'),
               DOTNET_CLI_TELEMETRY_OPTOUT='1',DOTNET_NOLOGO='1')
    env.pop('DEEPSEEK_API_KEY',None)
    results = []
    for step in steps:
        if results and results[-1]['status']!='PASS':
            results.append(dict(name=step.name,status='NOT_RUN',message='Earlier step failed'))
        elif args.isolate_android_run and step.name in ('import', 'editor_scan'):
            results.append(editor_result(step, args, root, env, temp))
        else:
            results.append(execute(step,args,root,env))
    return results


def run(args):
    project = args.project.resolve(strict=True)
    workspace = (args.workspace or project).resolve(strict=True)
    relative = project.relative_to(workspace)
    require(workspace!=Path(workspace.anchor),'Select a project workspace')
    require(1<=args.timeout<=1800,'Use a timeout from 1 to 1800 seconds')
    steps = plan(project,args.suite,args.scene,args.csproj)
    if not args.apply:
        rows = [dict(name=s.name,status='NOT_RUN',message='Preview',tool=s.tool,args=s.args) for s in steps]
        if args.isolate_android_run:
            editor = next(row for row in rows if row['name'] in ('import', 'editor_scan'))
            editor['android_run'] = preview(project)
        return rows
    with tempfile.TemporaryDirectory(prefix='gd-check-') as name:
        temp = Path(name).resolve()
        require(not temp.is_relative_to(workspace),'Temporary folder is inside source')
        shutil.copytree(workspace,temp/'workspace',ignore=ignored)
        root = temp/'workspace'/relative
        isolate(root,args.suite)
        return perform(args,root,steps,temp)
