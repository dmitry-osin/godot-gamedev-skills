"""Create a reviewable proposal bound to source and selected checks. Author: Dmitry Osin."""
from pathlib import Path
import flow_opencode as client
from benchmark import require
from flow_workspace import mapped, plain, save, session_path, snapshot, sources, verify
from quality_runtime import executable
from quality_scan import digest, read_json
from quality_suites import plan as suite_plan


def proposal(data):
    require(set(data)=={'steps','checks','risks'}, 'Invalid plan fields')
    for key,items in data.items():
        require(isinstance(items,list) and len(items)<=20,'Invalid plan list')
        require(key=='risks' or items,'No steps or checks')
        require(all(isinstance(x,str) and x.strip() and len(x)<=1500 for x in items),'Invalid plan detail')
    return data


def prepare(args):
    root = plain(args.project)
    dest = session_path(args.session,root)
    require(not dest.exists(),'Use a new session directory')
    require(args.goal.strip() and len(args.goal)<=4000 and args.project_id.strip(),'Invalid goal or ID')
    require(0<=args.repairs<=3,'Select 0 to 3 repairs')
    names = args.edit+args.context
    require(len(names)<=24 and len({n.casefold() for n in names})==len(names),'Duplicate or excess paths')
    steps = suite_plan(root,args.suite,args.scene,args.csproj)
    info = dict(schema='godot-flow-1',project=str(root),source=snapshot(root),files=args.edit,
                context=args.context,feedback=args.feedback,goal=args.goal,project_id=args.project_id,repairs=args.repairs,
                suite=args.suite,scene=args.scene,csproj=args.csproj,contract=mapped(args.contract,args.edit,root),
                planner=args.planner,builder=args.builder,engine=executable(args.engine),
                opencode=executable(args.opencode),dotnet=None)
    if getattr(args,'isolate_android_run',False):
        info['isolate_android_run'] = True
    if any(s.tool=='dotnet' for s in steps):
        info['dotnet'] = executable(args.dotnet)
    return dest,info


def request(info,root,phase):
    return dict(phase=phase,goal=info['goal'],editable=info['files'],suite=info['suite'],
                scene=info['scene'],sources=sources(root,info['files'],info['context']))


def create(args):
    dest,info = prepare(args)
    payload = request(info,Path(info['project']),'plan')
    if not args.apply:
        return dict(status='PREVIEW',plan=info)
    info['proposal'] = proposal(client.ask(info['opencode'],info['planner'],payload))
    verify(info)
    dest.mkdir(parents=True,mode=0o700)
    save(dest/'plan.json',info)
    return dict(status='AWAITING_APPROVAL',plan_id=digest(info),plan=info)


def read_plan(dest):
    info = read_json(plain(dest/'plan.json'))
    require(info['schema']=='godot-flow-1','Unknown session format')
    session_path(dest,Path(info['project']))
    return info
