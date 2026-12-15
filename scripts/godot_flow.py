"""Plan, test and publish reviewed Godot changes. Author: Dmitry Osin."""
import argparse
from pathlib import Path
import subprocess
import sys
sys.dont_write_bytecode = True
from flow_checks import run
from flow_edits import publish, validated
from flow_opencode import MODELS
from flow_plan import create, read_plan
from flow_workspace import plain, save, snapshot, contract_current
from quality_report import encode
from quality_scan import digest, read_json
from quality_suites import SUITES

ERRORS = (OSError,ValueError,TypeError,KeyError,AttributeError,ImportError,subprocess.TimeoutExpired)


def options():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode',required=True)
    for name in ('plan','status','run','publish','rollback'):
        cmd = modes.add_parser(name)
        cmd.add_argument('--session',required=True,type=Path)
        if name!='status':
            cmd.add_argument('--apply',action='store_true')
        if name in ('run','publish','rollback'):
            cmd.add_argument('--approve',required=True)
        if name=='plan':
            plan_options(cmd)
    return parser.parse_args()


def plan_options(cmd):
    cmd.add_argument('--project',required=True,type=Path)
    cmd.add_argument('--project-id',required=True)
    cmd.add_argument('--goal',required=True)
    cmd.add_argument('--edit',action='append',required=True)
    cmd.add_argument('--context',action='append',default=[])
    cmd.add_argument('--contract',type=Path)
    cmd.add_argument('--feedback',action='store_true',help='Include up to three short failure messages in repairs')
    cmd.add_argument('--repairs',type=int,default=1)
    cmd.add_argument('--isolate-android-run',action='store_true',
                     help='Detach runnable Android presets for candidate editor preparation')
    cmd.add_argument('--suite',choices=SUITES,required=True)
    cmd.add_argument('--scene')
    cmd.add_argument('--csproj')
    cmd.add_argument('--engine',default='godot')
    cmd.add_argument('--opencode',default='opencode')
    cmd.add_argument('--dotnet',default='dotnet')
    cmd.add_argument('--planner',choices=MODELS,default=MODELS[0])
    cmd.add_argument('--builder',choices=MODELS,default=MODELS[1])


def session_view(dest,info):
    view = dict(status='AWAITING_APPROVAL',plan_id=digest(info))
    if (dest/'started.json').exists():
        if read_json(plain(dest/'started.json'))!=digest(info):
            return dict(status='BLOCKED',message='Approved plan changed')
        view['status'] = 'STARTED_OR_INTERRUPTED'
    if (dest/'attempts.json').exists():
        view['attempts'] = read_json(plain(dest/'attempts.json'))
    if (dest/'outcome.json').exists():
        view.update(read_json(plain(dest/'outcome.json')))
    return view


def status(dest,info):
    view = session_view(dest,info)
    current = snapshot(Path(info['project']))
    view['source_current'] = current==info['source']
    view['contract_current'] = contract_current(info)
    if view['status'] in ('READY_FOR_REVIEW','ROLLED_BACK','PUBLISHED'):
        candidate = validated(dest,info,view.get('candidate_id'))
        view['candidate_current'] = current==candidate['source']
    expected = 'candidate_current' if view['status']=='PUBLISHED' else 'source_current'
    if view['status'] not in ('BLOCKED','FAIL','STARTED_OR_INTERRUPTED'):
        if not view[expected] or not view['contract_current']:
            view['status'] = 'STALE'
    return view


def execute(args):
    if args.mode=='plan':
        return create(args)
    dest = plain(args.session)
    info = read_plan(dest)
    if args.mode=='status':
        return status(dest,info)
    if args.mode=='run':
        result = run(dest,info,args)
    else:
        result = publish(dest,info,args)
    if args.apply:
        save(dest/'outcome.json',result)
    return result


def main(args):
    try:
        result = execute(args)
    except subprocess.TimeoutExpired:
        result = dict(status='BLOCKED',message='Process timeout')
    except ERRORS as error:
        result = dict(status='BLOCKED',message=str(error)[:350])
    print(encode(result),end='')
    return {'FAIL':1,'BLOCKED':2,'PREVIEW':3,'STARTED_OR_INTERRUPTED':2,'STALE':2}.get(result['status'],0)


if __name__=='__main__':
    sys.exit(main(options()))
