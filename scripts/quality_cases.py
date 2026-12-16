"""Explicit project tests. Never infer executable commands from project files."""
import json
from pathlib import Path
import re
from benchmark import EXCLUDED, require
from quality_suites import Step, runtime_steps

CUSTOM = ('script', 'matrix')
OPTIONS = ('script', 'expect', 'expect_prefix', 'resolution', 'display')
FIELDS = {'id', 'suite', 'args', *OPTIONS}


def add_options(parser):
    parser.add_argument('--matrix', type=Path, help='Explicit JSON case list for --suite matrix')
    parser.add_argument('--script', help='res://path/to/test.gd for --suite script')
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--expect', help='Exact stdout line')
    group.add_argument('--expect-prefix', help='Literal stdout line prefix')
    display = parser.add_mutually_exclusive_group()
    for mode in ('headless', 'windowed'):
        display.add_argument('--'+mode, dest='display', action='store_const', const=mode)
    parser.add_argument('--resolution', help='Window size WIDTHxHEIGHT')


def script_path(root, value):
    require(isinstance(value, str) and value.startswith('res://') and value.endswith('.gd'),
            'Specify --script res://...gd')
    path = root
    for part in value[6:].split('/'):
        require(part and not part.endswith(('.', ' ')) and part not in EXCLUDED
                and not re.search(r'[\\:\x00-\x1f]', part), 'Invalid script path')
        path = path / part
        require(not path.is_symlink() and not path.is_junction(), 'Linked script path')
    require(path.is_file() and path.resolve().is_relative_to(root.resolve()), 'Script not found in project')
    return value


def script_step(root, item):
    require(item.keys() <= FIELDS, 'Unknown script option')
    path = script_path(root, item.get('script'))
    require(('expect' in item) != ('expect_prefix' in item), 'Specify one expected marker')
    prefix = 'expect_prefix' in item
    marker = item['expect_prefix' if prefix else 'expect']
    require(isinstance(marker, str) and marker.strip() and len(marker) <= 250
            and not re.search(r'[\x00-\x1f\x7f\x85\u2028\u2029]', marker), 'Invalid stdout marker')
    args = item.get('args', [])
    require(isinstance(args, list) and all(isinstance(s, str) and '\0' not in s for s in args),
            'Expected an array of script arguments')
    display = item.get('display', 'headless')
    require(display in ('headless', 'windowed'), 'Invalid display')
    size = item.get('resolution', '')
    if 'resolution' in item:
        require(display == 'windowed' and isinstance(size, str)
                and re.fullmatch(r'[1-9][0-9]{0,4}x[1-9][0-9]{0,4}', size)
                and max(map(int, size.split('x'))) <= 16384, 'Expected windowed WIDTHxHEIGHT')
    argv = ('--script', path) + (('--', *args) if args else ())
    return Step(item['id'], argv, marker, display=display, resolution=size,
                match='prefix' if prefix else 'exact')


def unique(pairs):
    obj = dict(pairs)
    require(len(obj) == len(pairs), 'Duplicate JSON key')
    return obj


def matrix(root, path):
    require(path is not None, 'Specify --matrix FILE')
    items = json.loads(path.read_text(encoding='utf-8-sig'), object_pairs_hook=unique)
    require(isinstance(items, list) and 1 <= len(items) <= 64, 'Expected 1..64 matrix entries')
    steps = []
    names = set()
    for item in items:
        require(isinstance(item, dict), 'Expected a case object')
        if item == {'suite':'boot'}:
            step = runtime_steps('boot', None)[0]
        else:
            name = item.get('id')
            require(item.get('suite') == 'script' and isinstance(name, str)
                    and re.fullmatch(r'[a-zA-Z][a-zA-Z0-9_-]{0,62}', name), 'Invalid script case or ID')
            # Namespace user cases separately from import, build and static gates.
            step = script_step(root, dict(item, id='script.'+name))
        require(step.name.lower() not in names, 'Duplicate case ID')
        names.add(step.name.lower())
        steps.append(step)
    return steps


def cases(args):
    opts = {k:getattr(args,k) for k in OPTIONS if getattr(args,k,None) is not None}
    if getattr(args, 'user_args', None) is not None:
        opts['args'] = args.user_args
    require(not opts or args.suite == 'script', 'Script options require --suite script')
    path = getattr(args, 'matrix', None)
    require(path is None or args.suite == 'matrix', '--matrix requires --suite matrix')
    if args.suite == 'matrix':
        return matrix(args.project, path)
    if args.suite == 'script':
        return [script_step(args.project, dict(opts, id='script'))]
    return None
