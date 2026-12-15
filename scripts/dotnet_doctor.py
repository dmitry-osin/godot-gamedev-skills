"""Inspect Godot and .NET project declarations without executing them. Author: Dmitry Osin."""
import argparse
import json
import os
from pathlib import Path
import re
import sys
import xml.etree.ElementTree as ET

EXCLUDE = {'.godot','.mono','.git','.agents','.opencode','.claude','bin','obj',
           'addons','node_modules','.venv','__pycache__'}


def linked(path):
    return path.is_symlink() or getattr(path, 'is_junction', lambda: False)()


def scan(root):
    counts = {'.gd': 0, '.cs': 0}
    def failed(error):
        raise error
    for base, dirs, names in os.walk(root, onerror=failed):
        dirs[:] = [n for n in dirs if n not in EXCLUDE and not linked(Path(base)/n)]
        for name in names:
            file = Path(base)/name
            if file.suffix in counts and not linked(file):
                counts[file.suffix] += 1
    return counts


def config(root):
    path = root/'project.godot'
    if linked(path) or not path.is_file():
        raise ValueError('project_godot_required')
    text = path.read_text(encoding='utf-8-sig')
    assembly = re.search(r'^\s*project/assembly_name\s*=\s*"([^"]+)"', text, re.M)
    features = re.search(r'^\s*config/features\s*=(.*)', text, re.M)
    line = features[1] if features else ''
    version = re.search(r'"(\d+\.\d+)(?:\.\d+)?"', line)
    return dict(assembly=assembly[1] if assembly else None, csharp='"C#"' in line,
                series=version[1] if version else None)


def choose_name(choices, filename):
    if filename and filename not in choices:
        raise ValueError('unknown_csproj')
    if not filename and len(choices) > 1:
        raise ValueError('specify_csproj')
    if not choices:
        return None
    return filename or choices[0]


def select(root, filename, data):
    data['projects'] = sorted(p.name for p in root.glob('*.csproj'))
    name = choose_name(data['projects'], filename)
    if not name:
        return None
    path = root/name
    if linked(path) or not path.is_file():
        raise ValueError('invalid_project_file')
    return path


def properties(xml):
    values = {}
    conditional = False
    for group in xml.findall('PropertyGroup'):
        for prop in group:
            if prop.tag not in {'TargetFramework','TargetFrameworks','AssemblyName','Nullable'}:
                continue
            if 'Condition' in group.attrib or 'Condition' in prop.attrib:
                conditional = True
                continue
            values[prop.tag] = (prop.text or '').strip()
    return values, conditional


def reference_state(root, raw):
    # Only check relative project references inside the game's parent folder.
    name = raw.replace(chr(92), '/')
    if not re.fullmatch(r'[\w ./+-]+\.csproj', name) or name.startswith('/'):
        return 'review'
    parts = Path(name).parts
    if '..' in parts[1:]:
        return 'review'
    current = root
    for part in parts:
        current = current/part
        if linked(current):
            return 'review'
    return 'present' if current.is_file() else 'missing'


def check_references(xml, root, data):
    states = []
    for group in xml.findall('ItemGroup'):
        for item in group.findall('ProjectReference'):
            if 'Condition' in group.attrib or 'Condition' in item.attrib:
                states.append('review')
            else:
                states.append(reference_state(root, item.get('Include','')))
    if 'missing' in states:
        data['errors'].append('missing_project_reference')
    if 'review' in states:
        data['warnings'].append('review_project_references')
    return states


def project(path, data):
    xml = ET.fromstring(path.read_bytes())
    if xml.tag != 'Project':
        raise ValueError('unsupported_project_xml')
    values, conditional = properties(xml)
    data['project_references'] = check_references(xml, path.parent, data)
    tfm = values.get('TargetFrameworks') or values.get('TargetFramework','')
    return dict(path=path.name, sdk=xml.get('Sdk',''), assembly=values.get('AssemblyName',path.stem),
                targets=[x.strip() for x in tfm.split(';') if x.strip()],
                nullable=values.get('Nullable'), conditional=conditional,
                imports=bool(xml.findall('Import')))


def check_framework(cs, data, sdk):
    if not cs['targets']:
        data['warnings'].append('target_unresolved')
    for target in cs['targets']:
        match = re.fullmatch(r'net(\d+)\.\d+(?:-.*)?',target)
        if not match:
            data['warnings'].append('review_target')
        elif sdk and int(sdk.split('.')[0]) < int(match[1]):
            data['errors'].append('sdk_older_than_target')
    check_properties(cs, data)


def check_properties(cs, data):
    if cs['conditional'] or cs['imports']:
        data['warnings'].append('review_msbuild_conditions')
    if cs['nullable'] != 'enable':
        data['warnings'].append('check_nullable')


def check_engine(cs, data, engine):
    if engine and '.mono.' not in engine:
        data['errors'].append('expected_dotnet_editor')
    sdk = re.match(r'^Godot\.NET\.Sdk/(\d+\.\d+)(?:\.|$)',cs['sdk'],re.I)
    if not sdk:
        data['warnings'].append('godot_sdk_unresolved')
        return
    if engine and not engine.startswith(sdk[1]+'.'):
        data['warnings'].append('editor_sdk_series_differ')
    series = data['config']['series']
    if series and series != sdk[1]:
        data['warnings'].append('feature_sdk_series_differ')


def check_assembly(cs, data):
    expected = data['config']['assembly']
    if not expected or '$(' in cs['assembly'] or cs['conditional'] or cs['imports']:
        data['warnings'].append('check_evaluated_assembly')
    elif expected != cs['assembly']:
        data['errors'].append('assembly_name_mismatch')


def inspect(root, filename=None, engine=None, sdk=None):
    data = dict(schema=1, config=config(root), sources=scan(root), excluded=sorted(EXCLUDE),
                errors=[], warnings=[], editor_version=engine, sdk_version=sdk,
                evaluation='static', build='not_run', android_export='not_run')
    path = select(root,filename,data)
    if not path:
        data['kind'] = 'no_managed_project'
        if data['sources']['.cs'] or data['config']['csharp']:
            data['errors'].append('missing_root_csproj')
        return data
    data['kind'] = 'managed_candidate'
    data['managed'] = cs = project(path,data)
    check_engine(cs,data,engine)
    check_framework(cs,data,sdk)
    check_assembly(cs,data)
    if not data['sources']['.cs']:
        data['warnings'].append('no_local_csharp')
    return data


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--project',required=True,type=Path)
    cli.add_argument('--csproj',help='Exact filename in the project root')
    cli.add_argument('--godot-version',help='Output of the trusted editor --version')
    cli.add_argument('--sdk-version',help='Output of dotnet --version')
    args = cli.parse_args()
    for version in (args.godot_version,args.sdk_version):
        if version and not re.fullmatch(r'\d+\.\d+\.[\w.+-]+',version):
            cli.error('Pass a version string, not an executable')
    try:
        data = inspect(args.project,args.csproj,args.godot_version,args.sdk_version)
    except (ET.ParseError, OSError, UnicodeError, ValueError, LookupError) as error:
        code = str(error) if type(error) is ValueError else type(error).__name__
        print(json.dumps(dict(schema=1,errors=[code],evaluation='incomplete')))
        return 2
    print(json.dumps(data,indent=2))
    return int(bool(data['errors']))


if __name__ == '__main__':
    sys.exit(main())
