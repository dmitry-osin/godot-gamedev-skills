"""Resolve literal Godot and MSBuild references. Author: Dmitry Osin."""
from fnmatch import fnmatchcase
import os
from pathlib import Path
import posixpath
import re
import xml.etree.ElementTree as ET
from inspect_architecture import EXCLUDED
from layer_rules import cycles, layer, BLOCK

RESOURCE = re.compile(r'^\s*\[ext_resource\s+.*?\bpath="([^"]+)"')
ENTRY = re.compile(r'^\s*run/main_scene\s*=\s*"([^"]+)"')
AUTO = re.compile(r'^\s*\w+\s*=\s*"\*?(res://[^"]+)"')


def issue(code, path, detail, line=1):
    return dict(rule=code,path=path,line=line,detail=detail)


def inventory(root,errors):
    files = set()
    def failed(exc):
        errors.append(issue('unreadable',Path(exc.filename).relative_to(root).as_posix(),'directory'))
    for base,dirs,names in os.walk(root,onerror=failed):
        dirs[:] = sorted(n for n in dirs if n not in EXCLUDED)
        for name in sorted(dirs+names):
            path = Path(base)/name
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)():
                errors.append(issue('link_skipped',path.relative_to(root).as_posix(),'linked path'))
                if name in dirs:
                    dirs.remove(name)
            elif name not in dirs:
                files.add(path.relative_to(root).as_posix())
    return files


def target(source, value):
    if value.startswith('res://'):
        return posixpath.normpath(value[6:])
    return posixpath.normpath(posixpath.join(posixpath.dirname(source),value))


def scene_edges(path, lines, notes):
    section = ''
    for number,line in enumerate(lines,1):
        if line.startswith('['):
            section = line.strip()
        pattern = RESOURCE
        if path=='project.godot':
            pattern = AUTO if section=='[autoload]' else ENTRY
        match = pattern.match(line)
        if not match:
            continue
        if match[1].startswith('uid://'):
            notes.append(issue('uid_review',path,'Resolve in editor',number))
            continue
        yield number,target(path,match[1])


def inspect_edge(src,dest,number,rules):
    source,other = layer(src),layer(dest)
    if other in BLOCK.get(source,()):
        yield issue('forbidden_dependency',src,dest,number)
    for rule in rules:
        if fnmatchcase(src,rule['from']) and fnmatchcase(dest,rule['to']):
            yield issue('forbidden_dependency',src,dest,number)


def project_edges(path, xml, notes):
    tree = ET.fromstring(xml)
    for group in tree.findall('ItemGroup'):
        for item in group.findall('ProjectReference'):
            ref = item.get('Include','').replace(chr(92),'/')
            literal = re.fullmatch(r'[\w ./+-]+\.csproj',ref)
            if not literal or 'Condition' in group.attrib or 'Condition' in item.attrib:
                notes.append(issue('msbuild_review',path,'Conditional or computed reference'))
                continue
            yield 1,target(path,ref)


def references(root,path,notes):
    if path.endswith('.csproj'):
        return list(project_edges(path,(root/path).read_bytes(),notes))
    if path=='project.godot' or path.endswith(('.tscn','.tres')):
        lines = (root/path).read_text(encoding='utf-8-sig').splitlines()
        return list(scene_edges(path,lines,notes))
    return []


def graph_of(root, files, scripts, errors, notes):
    graph = {}
    for path in sorted(files):
        try:
            edges = references(root,path,notes)
        except (OSError,ValueError,ET.ParseError,LookupError) as exc:
            errors.append(issue('incomplete',path,type(exc).__name__))
            continue
        if edges:
            graph[path] = edges
    for script in scripts:
        graph[script['path']] = [(1,ref) for ref in script['dependencies']]
    return graph


def check_links(root, scripts, rules, errors, notes):
    files = inventory(root,errors)
    graph = graph_of(root,files,scripts,errors,notes)
    deps = {}
    for path,edges in graph.items():
        deps[path] = sorted({ref for _,ref in edges})
        for number,ref in edges:
            if ref.split('/')[0] in EXCLUDED or ref.startswith('../') and path.endswith('.csproj'):
                notes.append(issue('external_review',path,ref,number))
            elif ref not in files:
                yield issue('missing_dependency',path,ref,number)
            yield from inspect_edge(path,ref,number,rules)
    for loop in cycles(deps):
        yield issue('cycle',loop[0],' -> '.join(loop))
