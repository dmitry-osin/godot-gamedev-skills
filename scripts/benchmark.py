"""Reproducible profiling in a new project copy. Author: Dmitry Osin."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import uuid

ASSETS = Path(__file__).resolve().parents[1]/'assets/profiling'
EXCLUDED = {'.git','.godot','.mono','.opencode','.agents','.claude','.venv',
            'node_modules','__pycache__','obj','bin','.idea','.vs'}
SCENARIOS = ('main','cars','orbit','atlas')


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_config(root):
    path = root/'project.godot'
    require(path.is_file() and not path.is_symlink(),'Expected project.godot')
    return path.read_text(encoding='utf-8-sig')


def options(args, config):
    match = re.search(r'^run/main_scene="((?:res|uid)://[^"]+)"',config,re.M)
    require(match,'Missing main scene')
    require(30 <= args.frames <= 36000 and 1 <= args.warmup <= 10000,'Invalid sample length')
    require(all(v.strip() for v in (args.device,args.label,args.project_id)), 'Specify device, project and build label')
    return dict(project=args.project_id, scene=match[1], scenario=args.scenario, profile=args.profile,
                device=args.device, label=args.label, frames=args.frames, warmup=args.warmup,
                managed=args.managed, probe='0.7.0')


def patch(config, scenario):
    require('[application]' in config, 'Missing application section')
    name = 'Profile-'+uuid.uuid4().hex[:12]
    config = re.sub(r'^(?:run/main_scene|config/name|config/use_custom_user_dir|config/custom_user_dir_name)=.*$',
                    '',config,flags=re.M)
    if scenario == 'cars':
        config = re.sub(r'^MCPRuntimeServer=.*$', '',config,flags=re.M)
        config = config.replace('enabled=PackedStringArray("res://addons/godot_mcp_toolkit/plugin.cfg")',
                                'enabled=PackedStringArray()')
    entry = f'[application]\nconfig/name="{name}"\nconfig/use_custom_user_dir=false\nrun/main_scene="res://gd_profile/Run.tscn"'
    return config.replace('[application]',entry,1)


def install(root, config, settings):
    probe = root/'gd_profile'
    probe.mkdir()
    template = (ASSETS/'frame_probe.gd.txt').read_text(encoding='utf-8')
    source = template.replace('__BENCH_SETTINGS__',json.dumps(settings,ensure_ascii=False))
    (probe/'frame_probe.gd').write_text(source,encoding='utf-8')
    shutil.copyfile(ASSETS/'scenarios.gd.txt',probe/'scenarios.gd')
    if settings['managed']:
        shutil.copyfile(ASSETS/'ManagedProbe.cs.txt',probe/'ManagedProbe.cs')
    scene = '''[gd_scene load_steps=2 format=3]

[ext_resource path="res://gd_profile/frame_probe.gd" type="Script" id="1"]

[node name="ProfileRun" type="Node"]
script = ExtResource("1")
'''
    (probe/'Run.tscn').write_text(scene,encoding='utf-8')
    (root/'project.godot').write_text(patch(config,settings['scenario']),encoding='utf-8')


def ignored(base, names):
    skipped = set(names) & EXCLUDED
    for name in set(names)-skipped:
        item = Path(base)/name
        require(not item.is_symlink() and not getattr(item,'is_junction',lambda:False)(),
                'Linked path in source: '+name)
    return skipped


def new_path(path):
    dest = path.absolute()
    require(dest.resolve()==dest and not dest.exists() and not dest.is_symlink(),
            'Choose a new, unlinked path outside the project')
    require(not any((p/'project.godot').exists() for p in dest.parents),'Nested destination')
    return dest


def prepare(args):
    project = args.project.resolve(strict=True)
    workspace = (args.workspace or project).resolve(strict=True)
    relative = project.relative_to(workspace)
    require(workspace != Path(workspace.anchor),'Refusing filesystem root')
    dest = new_path(args.out)
    require(not dest.is_relative_to(workspace),'Output must be outside source')
    require(not (project/'gd_profile').exists(),'Already instrumented')
    config = read_config(project)
    settings = options(args,config)
    if args.apply:
        dest.parent.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
            stage = Path(temp)/'copy'
            shutil.copytree(workspace,stage,ignore=ignored)
            install(stage/relative,config,settings)
            new_path(dest)
            stage.rename(dest)
    return dict(applied=args.apply, project=str(dest/relative), settings=settings, excludes=sorted(EXCLUDED))


def execute(command, output, timeout):
    cmd = command + ['--','--gd-profile-out='+output.as_posix()]
    flags = getattr(subprocess,'CREATE_NO_WINDOW',0)
    result = subprocess.run(cmd, capture_output=True, timeout=timeout, creationflags=flags,
                            text=True, encoding='utf-8', errors='replace')
    log = result.stdout+'\n'+result.stderr
    failed = result.returncode or 'ERROR:' in log or 'GD_PROFILE_OK' not in log
    require(not failed and output.is_file(),'Godot failed: '+log[-1700:])
    return [line for line in log.splitlines() if 'WARNING:' in line][:5]


def run(args):
    root = args.project.resolve(strict=True)
    require('run/main_scene="res://gd_profile/Run.tscn"' in read_config(root),'Use a prepared copy')
    dest = new_path(args.out)
    require(1 <= args.repeat <= 30 and 1 <= args.timeout <= 3600,'Invalid run limits')
    engine = shutil.which(str(args.engine))
    require(engine,'Editor not found')
    command = [str(Path(engine).resolve()),'--path',str(root)]
    if args.headless:
        command.append('--headless')
    summary = dict(applied=args.apply, command=command,repeat=args.repeat, warnings=[])
    if not args.apply:
        return summary
    from frame_metrics import validate
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        stage = Path(temp)/'reports'
        stage.mkdir()
        for index in range(args.repeat):
            path = stage/f'run-{index+1:02}.json'
            summary['warnings'].extend(execute(command,path,args.timeout))
            validate(json.loads(path.read_text(encoding='utf-8')))
        new_path(dest)
        stage.rename(dest)
    return summary
