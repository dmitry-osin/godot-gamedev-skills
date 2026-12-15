"""Layer rules and review hints, without executing project scripts. Author: Dmitry Osin."""
import posixpath
import re
from code_metrics import field, text

BLOCK = {'domain': {'application','infrastructure','presentation'},
         'application': {'infrastructure','presentation'},
         'presentation': {'infrastructure'}, 'infrastructure': {'presentation'}}
ENGINE = re.compile(r'\b(Godot|System\.IO|System\.Net|FileAccess|DirAccess|ResourceLoader|SceneTree|Node|Node2D|Node3D|Control|get_tree|get_node|File|Directory)\b')
GD_REFERENCE = re.compile(r'''(?:preload|load)\s*\(\s*["']([^"']+\.gd)["']\s*\)''')
SCOPES = {'namespace_declaration', 'file_scoped_namespace_declaration'}
IMPORT = {'using_directive','qualified_name','member_access_expression'}


def layer(name):
    for part in re.split(r'[./]', name.lower()):
        if part in BLOCK:
            return part
    return None


def role(path, nodes):
    namespace = next((field(n,'name') for n in nodes if n.type in SCOPES), '')
    return layer(posixpath.dirname(path)) or layer(namespace)


def reference(node, path):
    if node.type not in {'call','extends_statement'}:
        return None
    raw = text(node)
    match = GD_REFERENCE.fullmatch(raw) or re.fullmatch(r'''extends\s+["']([^"']+\.gd)["']''',raw)
    if not match:
        return None
    ref = match.group(1)
    if ref.startswith('res://'):
        return posixpath.normpath(ref[6:])
    return posixpath.normpath(posixpath.join(posixpath.dirname(path), ref))


def check_target(src, target, info, line, warn):
    if target in BLOCK.get(src, ()):
        warn('layer', line, f'{src} -> {target} ({info})')


def event(node):
    if node.type == 'assignment_expression':
        op = next((c.type for c in node.children if c.type in {'+=','-='}), None)
        left = field(node,'left')
        if op and '.' in left and re.fullmatch(r'[\w.]+', field(node,'right')):
            return (left, field(node,'right')), op == '+='
    if node.type == 'attribute':
        match = re.fullmatch(r'([\w.]+)\.(connect|disconnect)\(\s*([\w.]+)\s*\)',text(node))
        if match:
            return (match[1],match[3]), match[2] == 'connect'
    return None


def check_engine(node, src, warn):
    if src not in {'domain','application'}:
        return
    if node.type not in {'identifier','using_directive','qualified_name','extends_statement'}:
        return
    match = ENGINE.search(text(node))
    if match:
        warn('engine_or_io', node.start_point.row+1, match[0])


def inspect_nodes(path, nodes, warn):
    src = role(path, nodes)
    deps, attached, detached = set(), {}, set()
    for n in nodes:
        line = n.start_point.row + 1
        check_engine(n, src, warn)
        if n.type in IMPORT:
            check_target(src, layer(text(n)), 'namespace', line, warn)
        ref = reference(n, path)
        if ref:
            deps.add(ref)
            check_target(src, layer(ref), 'script', line, warn)
        change = event(n)
        if change:
            key, add = change
            if add:
                attached[key] = line
            else:
                detached.add(key)
    for key in sorted(attached.keys()-detached):
        warn('subscription_review', attached[key], key[0])
    return dict(layer=src, dependencies=sorted(deps))


def cycles(graph):
    # Iterative DFS. Report back edges with a concrete path, not every possible cycle.
    done = set()
    for start in sorted(graph):
        if start in done:
            continue
        active = {}
        stack = [(start, False)]
        while stack:
            name, leaving = stack.pop()
            if leaving:
                active.pop(name)
                done.add(name)
            elif name in active:
                yield list(active)[active[name]:] + [name]
            elif name in graph and name not in done:
                active[name] = len(active)
                stack.append((name, True))
                stack.extend((dest, False) for dest in reversed(graph[name]))
