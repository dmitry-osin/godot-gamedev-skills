"""Godot frame profiling and read-only review. Author: Dmitry Osin."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
sys.dont_write_bytecode = True
from benchmark import prepare, run, SCENARIOS
from compare_runs import read_runs, aggregate, compare
from frame_metrics import BUDGETS


def configure():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_subparsers(dest='mode',required=True)
    setup = modes.add_parser('prepare')
    launch = modes.add_parser('run')
    scan = modes.add_parser('scan')
    for item in (setup, launch, scan):
        item.add_argument('--project',required=True,type=Path)
    for item in (setup,launch):
        item.add_argument('--apply',action='store_true')
        item.add_argument('--out',required=True,type=Path)
    setup.add_argument('--workspace',type=Path)
    setup.add_argument('--scenario',choices=SCENARIOS,default='main')
    setup.add_argument('--profile',choices=sorted(BUDGETS),default='pc60')
    setup.add_argument('--project-id',required=True)
    setup.add_argument('--device',required=True)
    setup.add_argument('--label',required=True)
    setup.add_argument('--frames',type=int,default=600)
    setup.add_argument('--warmup',type=int,default=90)
    setup.add_argument('--managed',action='store_true')
    launch.add_argument('--engine',required=True)
    launch.add_argument('--repeat',type=int,default=3)
    launch.add_argument('--timeout',type=int,default=120)
    launch.add_argument('--headless',action='store_true')
    scan.add_argument('--assets-only',action='store_true')
    modes.add_parser('report').add_argument('source',type=Path)
    diff = modes.add_parser('compare')
    diff.add_argument('before',type=Path)
    diff.add_argument('after',type=Path)
    diff.add_argument('--strict',action='store_true')
    return parser.parse_args()


def scan_project(args):
    from asset_metrics import inventory
    data = inventory(args.project)
    if not args.assets_only:
        from hot_paths import inspect
        data['code'] = inspect(args.project)
    return data


def dispatch(args):
    if args.mode=='report':
        return aggregate(read_runs(args.source))
    if args.mode=='compare':
        return compare(read_runs(args.before),read_runs(args.after))
    return {'prepare':prepare,'run':run,'scan':scan_project}[args.mode](args)


def main():
    args = configure()
    try:
        data = dispatch(args)
        print(json.dumps(data,indent=2,allow_nan=False))
    except (ValueError,OSError,KeyError,TypeError,ImportError,OverflowError,subprocess.TimeoutExpired) as exc:
        print(str(exc),file=sys.stderr)
        return 2
    if args.mode=='scan' and (data['errors'] or data.get('code',{}).get('errors')):
        return 2
    if args.mode=='compare' and args.strict:
        return {'regression':1,'inconclusive':3,'no_p95_regression':0}[data['verdict']]
    return 0


if __name__ == '__main__':
    sys.exit(main())
