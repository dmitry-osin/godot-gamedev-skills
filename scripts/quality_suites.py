"""Fixed Godot checks, never shell commands from project metadata. Author: Dmitry Osin."""
from dataclasses import dataclass
from pathlib import Path
import re
import shutil
import uuid
from benchmark import read_config, require, EXCLUDED
import os

ASSETS = Path(__file__).resolve().parents[1]/'assets/quality'
SUITES = ('boot','cars','orbit','atlas','workshop','scene')
TEST_SCENE = 'res://gd_quality/Checks.tscn'


@dataclass(frozen=True)
class Step:
    name: str
    args: tuple
    marker: str = ''
    tool: str = 'godot'
    display: str = 'headless'
    resolution: str = ''
    match: str = 'builtin'


def install_probe(root, suite):
    if suite not in ('boot','cars'):
        return
    folder = root/'gd_quality'
    folder.mkdir()
    shutil.copyfile(ASSETS/(suite+'_checks.gd.txt'),folder/'checks.gd')
    (folder/'Checks.tscn').write_text('''[gd_scene load_steps=2 format=3]

[ext_resource path="res://gd_quality/checks.gd" type="Script" id="1"]

[node name="Quality" type="Node"]
script = ExtResource("1")
''',encoding='utf-8')


def isolate(root, suite):
    config = read_config(root)
    require('[application]' in config, 'Missing application section')
    name = 'Quality-'+uuid.uuid4().hex
    config = re.sub(r'^\s*config/(?:name|use_custom_user_dir|custom_user_dir_name)\s*=.*$',
                    '',config,flags=re.M)
    config = re.sub(r'^MCPRuntimeServer=.*$', '',config,flags=re.M)
    config = config.replace('enabled=PackedStringArray("res://addons/godot_mcp_toolkit/plugin.cfg")',
                            'enabled=PackedStringArray()')
    entry = f'[application]\nconfig/name="{name}"\nconfig/use_custom_user_dir=false'
    (root/'project.godot').write_text(config.replace('[application]',entry,1),encoding='utf-8')
    install_probe(root,suite)


def scene_step(path):
    require(path and path.startswith('res://') and path.endswith('.tscn'),'Specify --scene res://...tscn')
    require('..' not in path and '\\' not in path and not path.startswith('res:///'),'Invalid scene')
    return Step('project_scene',(path,),'QUALITY PASS scene')


def runtime_steps(suite, scene):
    if suite=='scene':
        return [scene_step(scene)]
    require(not scene,'--scene requires --suite scene')
    return {
        'boot':[Step('boot',(TEST_SCENE,), 'QUALITY PASS boot frames=60')],
        'cars':[Step('assembly',(TEST_SCENE,), 'QUALITY PASS assembly checks='),
                Step('reload',(TEST_SCENE,'--','--reload-progress'), 'QUALITY PASS reload checks=')],
        'orbit':[Step('orbit',('--script','res://ui/game_ui/ui_checks.gd'),'orbit_json')],
        'atlas':[Step('atlas',('res://Checks.tscn',),'ATLAS PASS ')],
        'workshop':[Step('workshop',('res://Checks.tscn',),'WORKSHOP PASS ')]
    }[suite]


def editor_step(root):
    # A fresh editor can exit too early on projects with no files to import.
    native = {'.gd','.cs','.tscn','.tres','.csproj','.sln','.uid','.godot','.gdshader'}
    for base,dirs,files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in EXCLUDED]
        if any(Path(f).suffix not in native for f in files):
            return Step('import',('--import',))
    return Step('editor_scan',('--editor','--max-fps','30','--quit-after','90'))


def plan(root,suite,scene,csproj,cases=None):
    read_config(root)
    projects = sorted(p.name for p in root.glob('*.csproj'))
    steps = []
    if projects or csproj or suite in ('workshop','atlas'):
        selected = csproj or (projects[0] if len(projects)==1 else None)
        require(selected in projects and not selected.startswith('-'),'Specify one root --csproj')
        steps.append(Step('build',('build',selected,'-c','Debug','-warnaserror','-v:q'),tool='dotnet'))
    steps.append(editor_step(root))
    checks = runtime_steps(suite,scene) if cases is None else cases
    if suite=='scene':
        require((root/scene[6:]).is_file(),'Test scene not found')
    return steps+checks
