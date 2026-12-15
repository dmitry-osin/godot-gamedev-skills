"""Generate an isolated Atlas C# and GDScript example. Author: Dmitry Osin."""
import argparse
from pathlib import Path
import sys
sys.dont_write_bytecode = True
from export_ui import CORE, publish
from export_architecture import arch_scene

NET_FILES = ('Core/Terrain.cs','Core/Survey.cs','Checks/Program.cs',
             'Game/ShellPort.cs','Game/SurveyHost.cs','Game/SurveyChecks.cs')
NET_CONFIG = """config_version=5
[application]
config/name="Atlas"
config/features=PackedStringArray("4.8", "C#", "GL Compatibility")
run/main_scene="res://Main.tscn"
config/quit_on_go_back=false
[display]
window/size/viewport_width=960
window/size/viewport_height=640
window/subwindows/embed_subwindows=true
[input_devices]
pointing/emulate_mouse_from_touch=true
[dotnet]
project/assembly_name="Atlas"
[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
"""


def net_project(kind):
    sdk = 'Godot.NET.Sdk/4.8.0' if kind == 'Game' else 'Microsoft.NET.Sdk'
    options = {'Game':'    <EnableDynamicLoading>true</EnableDynamicLoading>\n',
               'Core':'', 'Checks':'    <OutputType>Exe</OutputType>\n'}
    reference = '' if kind == 'Core' else '''  <ItemGroup>
    <ProjectReference Include="../Core/Atlas.Core.csproj" />
  </ItemGroup>
'''
    return f'''<Project Sdk="{sdk}">
  <PropertyGroup>
    <TargetFramework>net10.0</TargetFramework>
    <Nullable>enable</Nullable>
{options[kind]}  </PropertyGroup>
{reference}</Project>
'''.encode()


def atlas(dest, files, apply):
    dest = dest.absolute()
    if any((folder/'project.godot').exists() for folder in dest.parents):
        raise SystemExit('Choose a directory outside any existing game')
    layout = 'anchors_preset = 15\nanchor_right = 1.0\nanchor_bottom = 1.0\n'
    publish(dest, {**files,
                   'Core/Atlas.Core.csproj':net_project('Core'),
                   'Checks/Atlas.Checks.csproj':net_project('Checks'),
                   'Game/Atlas.csproj':net_project('Game'),
                   'Game/project.godot':NET_CONFIG.encode(),
                   'Game/Main.tscn':arch_scene('SurveyHost','Control',layout),
                   'Game/Checks.tscn':arch_scene('SurveyChecks','Node')}, apply)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', required=True, type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    base = Path(__file__).resolve().parents[1]/'assets'
    files = {n:(base/'dotnet'/(n+'.txt')).read_bytes() for n in NET_FILES}
    files.update({'Game/ui/'+n:(base/'ui_kit'/n).read_bytes() for n in CORE})
    atlas(args.out, files, args.apply)


if __name__ == '__main__':
    main()
