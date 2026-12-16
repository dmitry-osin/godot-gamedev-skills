"""Review Godot projects and run trusted integration suites. Author: Dmitry Osin."""
import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from benchmark import require
from compare_runs import read_runs, compare
from quality_baseline import evaluate, read_baseline, snapshot
from quality_report import destination, encode, EXIT, outcome, publish
from quality_runtime import run
from quality_scan import policy, scan
from quality_suites import SUITES
from quality_cases import CUSTOM, add_options, cases
from quality_report import decisions, finish_decisions

INVALID = (OSError,ValueError,TypeError,KeyError,AttributeError,ImportError,OverflowError)


def options():
    cli = argparse.ArgumentParser(description=__doc__)
    modes = cli.add_subparsers(dest='mode',required=True)
    record = modes.add_parser('baseline',help='Capture existing quality debt outside the project')
    check = modes.add_parser('check',help='Run static gates, optionally add engine and performance checks')
    test = modes.add_parser('test',help='Run a trusted project in a private copy')
    for parser in (record,check,test):
        parser.add_argument('--project',required=True,type=Path)
        parser.add_argument('--out',type=Path,required=parser==record)
        parser.add_argument('--apply',action='store_true',help='Permit requested writes and runtime tests')
    for parser in (record,check):
        parser.add_argument('--project-id',required=True)
        parser.add_argument('--policy',type=Path)
    for parser in (test,check):
        parser.allow_abbrev = False
        parser.add_argument('--suite',choices=SUITES+CUSTOM,required=parser==test)
        add_options(parser)
        parser.add_argument('--skip', action='append', default=[], metavar='TOOL=REASON',
                            help='Document an unselected alternative, never disable a step')
        parser.add_argument('--isolate-android-run',action='store_true',
                            help='Detach runnable Android presets only during editor preparation in the copy')
        parser.add_argument('--engine',default=None)
        parser.add_argument('--dotnet',default=None)
        parser.add_argument('--csproj')
        parser.add_argument('--scene')
        parser.add_argument('--workspace',type=Path)
        parser.add_argument('--timeout',type=int,default=None)
    check.add_argument('--baseline',type=Path)
    check.add_argument('--performance',type=Path,nargs=2,metavar=('BASE','NEW'))
    argv = sys.argv[1:]
    split = argv.index('--') if '--' in argv else len(argv)
    args = cli.parse_args(argv[:split])
    args.user_args = argv[split+1:] if split < len(argv) else None
    if args.mode == 'baseline' and args.user_args is not None:
        cli.error('Script arguments require --suite script')
    args.workspace = getattr(args,'workspace',None)
    if getattr(args,'scene',None) and getattr(args,'suite',None)!='scene':
        cli.error('Use --suite scene with --scene')
    return args


def step(result,name,status,message):
    result['steps'].append(dict(name=name,status=status,message=message))


def review(args,result):
    rules = policy(args.policy)
    data = scan(args.project,args.project_id,rules)
    result['scan'] = data
    if data['errors']:
        step(result,'analysis','BLOCKED',str(data['errors'][:3]))
        return None
    step(result,'analysis','PASS',f"{data['files']} scripts, {data['methods']} methods")
    faults = data['blockers']
    step(result,'architecture','FAIL' if faults else 'PASS',str(faults[:5]))
    if args.mode=='baseline':
        if faults:
            step(result,'baseline','NOT_RUN','Fix structural violations first')
            return None
        status = 'PASS' if args.apply else 'NOT_RUN'
        step(result,'baseline',status,'New snapshot' if args.apply else 'Preview')
        return snapshot(data)
    old = read_baseline(args.baseline,data) if args.baseline else []
    result['comparison'] = diff = evaluate(data,rules,old)
    regressions = diff['regressions']
    step(result,'quality','FAIL' if regressions else 'PASS',str(regressions[:5]))
    return None


def performance(args,result):
    before,after = (read_runs(path) for path in args.performance)
    require(before[0]['settings']['project']==args.project_id,'Performance project mismatch')
    result['performance'] = diff = compare(before,after)
    status = {'regression':'FAIL','no_p95_regression':'PASS','inconclusive':'BLOCKED'}[diff['verdict']]
    step(result,'performance',status,f"{diff['scope']} {diff['verdict']} {diff['p95_change_pct']:.2f}%")


def validate_request(args):
    if args.mode=='baseline':
        return
    args.cases = cases(args)
    if not args.suite:
        require(not args.skip, '--skip requires --suite')
        flags = ('engine','dotnet','timeout','csproj','workspace')
        require(not args.isolate_android_run and all(getattr(args,k) is None for k in flags),'Runtime options require --suite')
        return
    args.engine = args.engine or 'godot'
    args.dotnet = args.dotnet or 'dotnet'
    if args.timeout is None:
        args.timeout = 120


def collect(args,result):
    validate_request(args)
    if getattr(args, 'suite', None):
        result['decisions'] = decisions(args)
    baseline = None
    if args.mode!='test':
        baseline = review(args,result)
    if getattr(args,'performance',None):
        performance(args,result)
    if getattr(args,'suite',None):
        if outcome(result['steps'])=='BLOCKED' and result['steps']:
            step(result,'runtime','NOT_RUN','Incomplete analysis')
        else:
            result['steps'].extend(run(args,result))
    return baseline


def main():
    args = options()
    result = dict(schema='gd-quality-report-1',mode=args.mode,suite=getattr(args,'suite',None),steps=[])
    dest = baseline = None
    try:
        if args.out:
            dest = destination(args)
        baseline = collect(args,result)
        if args.out and not args.apply and args.mode=='check':
            step(result,'write','NOT_RUN','Preview only')
    except INVALID as exc:
        step(result,'input','BLOCKED',str(exc))
    finish_decisions(result)
    result['status'] = outcome(result['steps'])
    if dest and args.apply:
        try:
            publish(dest,result,baseline)
        except INVALID as exc:
            step(result,'write','BLOCKED',str(exc))
            result['status'] = 'BLOCKED'
    print(encode(result),end='')
    return EXIT[result['status']]


if __name__ == '__main__':
    sys.exit(main())
