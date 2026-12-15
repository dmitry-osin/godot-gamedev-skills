"""Review Godot scripts without running the project. Author: Dmitry Osin."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
sys.dont_write_bytecode = True
from code_metrics import parser, summarize, walk
from layer_rules import inspect_nodes, cycles

EXCLUDED = {'.godot','.git','.agents','.opencode','.claude','.mono','bin','obj',
            'node_modules','__pycache__','.venv','addons'}
DEFAULT = dict(cyclomatic=10, cognitive=15, lines=60, flags=5, size=400)


def autoload(config):
    active = False
    names = []
    for line in config.splitlines():
        if line.strip().startswith('['):
            active = line.strip() == '[autoload]'
        match = re.match(r'^\s*([\w.]+)\s*=', line)
        if active and match:
            names.append(match[1])
    return names


def thresholds(data, limits, warn):
    for method in data['methods']:
        for metric in ('cyclomatic','cognitive','lines'):
            value = method[metric]
            if value > limits[metric]:
                warn(metric, method['line'], f"{method['name']} = {value}")
    if data['boolean_declarations'] > limits['flags']:
        warn('flags_review', 1, str(data['boolean_declarations']))
    if data['lines'] > limits['size'] and len(data['methods']) >= 10:
        warn('responsibilities_review', 1, str(len(data['methods']))+' methods')


def analyze(path, rel, limits, findings, errors):
    def warn(code, line, detail):
        findings.add((rel,line,code,detail))
    raw = path.read_bytes()
    source = raw.decode('utf-8-sig')
    root = parser(path.suffix).parse(source.encode()).root_node
    nodes = list(walk(root))
    if root.has_error:
        bad = next((n for n in nodes if n.is_error or n.is_missing), root)
        errors.append(dict(path=rel,line=bad.start_point.row+1,reason='syntax_or_grammar'))
        return None
    data = dict(path=rel, lines=len(source.splitlines()), **summarize(nodes))
    data.update(inspect_nodes(rel,nodes,warn))
    thresholds(data,limits,warn)
    return data


def scripts(root, errors):
    def failed(error):
        errors.append(dict(path=Path(error.filename).relative_to(root).as_posix(),reason='unreadable'))
    for base, dirs, names in os.walk(root,onerror=failed):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED)
        for name in sorted(dirs+names):
            path = Path(base)/name
            if path.is_symlink() or getattr(path,'is_junction',lambda: False)():
                errors.append(dict(path=path.relative_to(root).as_posix(), reason='link_skipped'))
                if name in dirs:
                    dirs.remove(name)
            elif path.suffix in {'.cs','.gd'} and path.is_file():
                yield path


def read_autoload(root):
    config = root/'project.godot'
    if config.is_symlink() or not config.is_file():
        raise ValueError('Expected project.godot')
    return autoload(config.read_text(encoding='utf-8-sig'))


def collect(root, limits, findings, errors):
    files = []
    for path in scripts(root, errors):
        rel = path.relative_to(root).as_posix()
        try:
            item = analyze(path,rel,limits,findings,errors)
        except (OSError, UnicodeError) as exc:
            errors.append(dict(path=rel,reason=type(exc).__name__))
            continue
        if item:
            files.append(item)
    return files


def report(root, limits):
    errors, findings = [], set()
    names = read_autoload(root)
    files = collect(root, limits, findings, errors)
    graph = {f['path']:f['dependencies'] for f in files}
    for loop in cycles(graph):
        findings.add((loop[0],1,'cycle',' -> '.join(loop)))
    if not files and not errors:
        errors.append(dict(path='.', reason='no_scripts'))
    issues = [dict(path=p,line=n,rule=r,detail=d) for p,n,r,d in sorted(findings)]
    return dict(schema=1, complete=not errors, thresholds=limits, excluded=sorted(EXCLUDED),
                autoload=names, files=files, findings=issues, errors=errors)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--project',type=Path,required=True)
    cli.add_argument('--strict',action='store_true')
    for key,default in DEFAULT.items():
        cli.add_argument('--'+key,type=int,default=default)
    args = cli.parse_args()
    limits = {k:getattr(args,k) for k in DEFAULT}
    if min(limits.values()) < 0:
        cli.error('Thresholds must be nonnegative')
    try:
        data = report(args.project, limits)
    except ImportError as error:
        cli.error(str(error))
    except (OSError,ValueError) as error:
        cli.error('Cannot read project.godot ('+type(error).__name__+')')
    print(json.dumps(data,ensure_ascii=True,indent=2))
    if not data['complete']:
        return 2
    return int(args.strict and bool(data['findings']))


if __name__ == '__main__':
    sys.exit(main())
