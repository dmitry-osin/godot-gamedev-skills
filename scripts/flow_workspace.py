"""Constrain project inputs and identify exact source revisions. Author: Dmitry Osin."""
import hashlib
import json
import os
from pathlib import Path
import tempfile
from benchmark import EXCLUDED, ignored, read_config, require
from quality_scan import digest, read_json

EDITABLE = {'.gd', '.cs'}
READABLE = EDITABLE | {'.tscn', '.tres', '.gdshader'}
MAX_SOURCE = 160000


def plain(path):
    path = path.absolute()
    require(path.resolve() == path and not path.is_symlink(), 'Choose a direct path')
    return path


def session_path(path, root):
    dest = plain(path)
    require(not dest.is_relative_to(root) and not root.is_relative_to(dest), 'Keep session outside project')
    require(not any((p/'project.godot').exists() for p in dest.parents), 'Nested session')
    return dest


def script(root, name, editable=True):
    path = Path(name)
    require(name == path.as_posix() and not path.anchor and ':' not in name and chr(92) not in name, 'Invalid path')
    require(not set(path.parts) & (EXCLUDED | {'..','addons','gd_quality'}), 'Excluded path')
    require(path.suffix in (EDITABLE if editable else READABLE), 'Unsupported file type')
    file = plain(root/path)
    require(file.is_file() and file.stat().st_nlink == 1, 'Expected one existing regular file')
    return file


def hash_file(path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024), b''):
            h.update(chunk)
    return h.hexdigest()


def unreadable(error):
    raise error


def snapshot(root):
    read_config(root)
    files = {}
    for folder, dirs, names in os.walk(root,onerror=unreadable):
        skipped = ignored(folder,dirs+names)
        dirs[:] = sorted(set(dirs)-skipped)
        for name in sorted(set(names)-skipped):
            path = Path(folder)/name
            require(path.is_file(),'Non-regular project input')
            files[path.relative_to(root).as_posix()] = hash_file(path)
    return digest(files)


def sources(root, files, context):
    bundle = {}
    size = 0
    for name in files + context:
        file = script(root,name,name in files)
        size += file.stat().st_size
        require(size <= MAX_SOURCE, 'Reduce selected context')
        bundle[name] = file.read_bytes().decode('utf-8')
    return bundle


def dependency_exists(root,name):
    if not root or not isinstance(name,str):
        return False
    relative = Path(name)
    if relative.anchor or '..' in relative.parts or ':' in name or chr(92) in name:
        return False
    path = plain(root/relative)
    return path.is_file() and path.is_relative_to(root)


def check_dependencies(row,by_name,root):
    deps = row['dependsOn']
    require(isinstance(deps,list) and len(set(deps))==len(deps),'Invalid dependencies')
    require(row['path'] not in deps,'Self dependency')
    for item in deps:
        require(item in by_name or dependency_exists(root,item),'Missing file dependency')


def mapped(contract, files, root=None):
    if not contract:
        return None
    data = read_json(plain(contract))
    entries = data['fileMap']
    tasks = {item['id'] for item in data['tasks']}
    checks = {i['id']:{c.get('task') for c in i['checks']} for i in data['criteria']}
    by_name = {item['path']:item for item in entries}
    require(len(by_name)==len(entries),'Duplicate mapping')
    selected = []
    for name in files:
        row = by_name.get(name)
        require(row and row['kind']=='existing','Missing existing path in fileMap')
        require(row['owner'] in tasks & checks[row['criterion']],'Unknown owner or criterion')
        check_dependencies(row,by_name,root)
        selected.append(row)
    return dict(id=data['id'],path=str(plain(contract)),checksum=digest(data),fileMap=selected)


def contract_current(plan):
    link = plan['contract']
    if not link:
        return True
    return mapped(Path(link['path']),plan['files'],Path(plan['project']))==link


def verify(plan, root=None, revision=None):
    project = plain(Path(plan['project']))
    require(snapshot(root or project)==(revision or plan['source']), 'Source changed. Replan.')
    require(contract_current(plan),'Contract changed. Replan.')
    return project


def save(path, data):
    plain(path)
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as handle:
        temp = Path(handle.name)
        handle.write((json.dumps(data,ensure_ascii=False,indent=2)+'\n').encode())
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)
