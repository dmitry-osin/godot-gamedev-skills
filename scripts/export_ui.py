"""Install optional UI components or create an isolated demo. Author: Dmitry Osin."""
import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

CORE = ('skin.gd', 'widgets.gd', 'options_panel.gd', 'flow.gd', 'pages.gd', 'shell.gd')
DEMO = ('demo.tscn', 'orbit_demo.gd', 'ui_checks.gd')
DEMO_CONFIG = """; Standalone UI sample. Author: Dmitry Osin
config_version=5
[application]
config/name="Orbit UI"
config/quit_on_go_back=false
run/main_scene="res://ui/game_ui/demo.tscn"
[display]
window/size/viewport_width=960
window/size/viewport_height=640
window/subwindows/embed_subwindows=true
[input_devices]
pointing/emulate_mouse_from_touch=true
[rendering]
renderer/rendering_method="gl_compatibility"
renderer/rendering_method.mobile="gl_compatibility"
"""


def plain_folder(path):
    if path.is_symlink() or path.resolve() != path or (path.exists() and not path.is_dir()):
        raise SystemExit(f'Expected an unlinked directory: {path}')


def matches(dest, payload):
    if not dest.exists():
        return False
    for name, data in payload.items():
        path = dest/name
        if path.resolve() != path or not path.is_file() or path.read_bytes() != data:
            raise SystemExit(f'Existing directory kept. Check conflicts: {path}')
    return True


def publish(dest, payload, apply):
    plain_folder(dest)
    if matches(dest, payload):
        print('Already present. No changes.')
        return
    print('Create' if apply else 'Preview only', dest, len(payload), 'files')
    if not apply:
        return
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent) as temp:
        stage = Path(temp)/'new'
        for name, data in payload.items():
            path = stage/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        if dest.exists() or dest.is_symlink():
            raise SystemExit('Destination changed')
        stage.rename(dest)
    matches(dest, payload)


def make_demo(dest, files, apply):
    dest = dest.absolute()
    if any((folder/'project.godot').exists() for folder in dest.parents):
        raise SystemExit('Create the standalone demo outside other Godot projects')
    payload = {'ui/game_ui/'+name:files[name] for name in CORE + DEMO}
    payload['project.godot'] = DEMO_CONFIG.encode()
    publish(dest, payload, apply)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group(required=True)
    modes.add_argument('--project', type=Path)
    modes.add_argument('--demo', type=Path)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    src = Path(__file__).resolve().parents[1]/'assets/ui_kit'
    if args.demo:
        make_demo(args.demo, {k:(src/k).read_bytes() for k in CORE + DEMO}, args.apply)
        return
    root = args.project.resolve(strict=True)
    if not (root/'project.godot').is_file():
        parser.error('Choose the Godot project root')
    plain_folder(root/'ui')
    publish(root/'ui/game_ui', {k:(src/k).read_bytes() for k in CORE}, args.apply)


if __name__ == '__main__':
    main()
