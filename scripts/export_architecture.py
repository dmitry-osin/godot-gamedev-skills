"""Create an isolated Godot .NET workshop. Author: Dmitry Osin."""
import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from export_ui import publish

ARCH_FILES = ('Domain/AssemblySession.cs', 'Application/Workshop.cs',
              'Infrastructure/MemoryProgress.cs', 'Presentation/WorkshopView.cs',
              'WorkshopRoot.cs', 'Tests/ArchitectureChecks.cs')
ARCH_PROJECT = """config_version=5
[application]
config/name="Workshop"
config/features=PackedStringArray("4.8", "C#", "GL Compatibility")
run/main_scene="res://Main.tscn"
[display]
window/size/viewport_width=800
window/size/viewport_height=540
[dotnet]
project/assembly_name="Workshop"
[rendering]
renderer/rendering_method="gl_compatibility"
"""
ARCH_SDK = """<Project Sdk="Godot.NET.Sdk/4.8.0">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <EnableDynamicLoading>true</EnableDynamicLoading>
    <Nullable>enable</Nullable>
  </PropertyGroup>
</Project>
"""


def arch_scene(script, node, layout=''):
    return f'''[gd_scene load_steps=2 format=3]

[ext_resource type="Script" path="res://{script}.cs" id="1"]

[node name="{Path(script).name}" type="{node}"]
{layout}script = ExtResource("1")
'''.encode()


def workshop(dest, sources, apply):
    dest = dest.absolute()
    if any((folder/'project.godot').exists() for folder in dest.parents):
        raise SystemExit('Choose a path outside other Godot projects')
    layout = 'anchors_preset = 15\nanchor_right = 1.0\nanchor_bottom = 1.0\n'
    publish(dest, {**sources, 'project.godot': ARCH_PROJECT.encode(),
                   'Workshop.csproj': ARCH_SDK.encode(),
                   'Main.tscn': arch_scene('WorkshopRoot', 'Control', layout),
                   'Checks.tscn': arch_scene('Tests/ArchitectureChecks', 'Node')}, apply)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]/'assets/architecture'
    workshop(args.out, {n:(root/(n+'.txt')).read_bytes() for n in ARCH_FILES}, args.apply)


if __name__ == '__main__':
    main()
