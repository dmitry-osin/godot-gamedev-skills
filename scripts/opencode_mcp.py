"""Preview or add one disabled local MCP server. Preserve existing entries."""
import argparse
import json
import os
import shutil
import uuid
import tempfile
from pathlib import Path


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('Duplicate JSON keys. Merge by hand.')
        result[key] = value
    return result


def section(parent, key):
    value = parent.setdefault(key, {})
    if not isinstance(value, dict):
        raise ValueError(f'Expected an object for {key}')
    return value


def read_config(root):
    path = root/'opencode.json'
    if (root/'opencode.jsonc').exists() or path.is_symlink():
        raise ValueError('Use a manual diff for JSONC or links')
    original = path.read_bytes() if path.exists() else None
    content = json.loads(original, object_pairs_hook=unique) if original is not None else {}
    if not isinstance(content, dict):
        raise ValueError('Expected JSON object')
    mcp = section(content, 'mcp')
    if set(mcp) - {'servers'}:
        raise ValueError('Check the local OpenCode schema before editing')
    return path, original, content, section(mcp, 'servers')


MARKERS = {
    'godot-mcp-toolkit': ('godot-mcp-toolkit', 'godot-mcp-server'),
    'blender': ('blender_mcp', 'blender-mcp', 'mcp-for-blender', 'blendermcp'),
    'assetmcp': ('assetmcp', 'asset-mcp'),
}


def conflicts(servers, name):
    for key, entry in servers.items():
        if not isinstance(entry, dict):
            raise ValueError('Check existing server definitions first')
        command = entry.get('command', [])
        if not isinstance(command, list) or not all(isinstance(s, str) for s in command):
            raise ValueError('Expected an array of command arguments')
        if key.casefold() == name:
            return True
        if any(m in arg.casefold() for arg in command for m in MARKERS[name]):
            return True
    return False


def godot_args(args):
    if not args.server_js or not args.server_js.is_file():
        raise ValueError('Provide the installed local Node server via --server-js')
    if args.server_js.suffix not in ('.js', '.mjs', '.cjs'):
        raise ValueError('Expected a JavaScript entry point')
    return {'GODOT_MCP_PROJECT_PATH': str(args.project.resolve()),
            'GODOT_MCP_CONFIG_VERSION': '1', 'GODOT_MCP_READ_ONLY': '1'}


def server_entry(args):
    # Resolving a venv symlink can silently select the system interpreter.
    exe = args.executable.absolute()
    if not exe.is_file():
        raise ValueError('Supply the path of a local executable')
    command = [str(exe)]
    env = {}
    if args.add == 'godot-mcp-toolkit':
        env = godot_args(args)
        command.append(str(args.server_js.absolute()))
    elif args.add == 'blender':
        env.update(BLENDER_MCP_DISABLE_TELEMETRY='1', BLENDERMCP_NO_UPDATE_CHECK='1')
    elif args.add == 'assetmcp':
        env['ASSETMCP_TRANSPORT'] = 'stdio'
        if not args.cache or args.cache.resolve().is_relative_to(args.project.resolve()):
            raise ValueError('Provide an external --cache')
        command.extend(['-m', 'assetmcp.server'])
        env['ASSETMCP_LIBRARY_DIR'] = str(args.cache.resolve())
        env['ASSETMCP_PREVIEW_DIR'] = str(args.cache.resolve()/'previews')
    return dict(type='local', command=command, environment=env, disabled=True)


def save(path, original, content):
    with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=path.parent, delete=False) as temp:
        temp.write(json.dumps(content, indent=2, ensure_ascii=False)+'\n')
    staged = Path(temp.name)
    try:
        if original is not None:
            if path.read_bytes() != original:
                raise ValueError('Configuration changed. Repeat inspection.')
            with path.with_suffix('.json.before-godot-dev-'+uuid.uuid4().hex[:8]).open('xb') as backup:
                backup.write(original)
            shutil.copymode(path, staged)
            os.replace(staged, path)
        else:
            with path.open('xb') as output:
                output.write(staged.read_bytes())
    finally:
        staged.unlink(missing_ok=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--project', type=Path, required=True)
    p.add_argument('--cache', type=Path)
    p.add_argument('--server-js', type=Path)
    p.add_argument('--add', choices=sorted(MARKERS))
    p.add_argument('--executable', type=Path)
    p.add_argument('--apply', action='store_true')
    args = p.parse_args()
    if not (args.project/'project.godot').is_file():
        p.error('Choose the Godot project root')
    path, original, config, servers = read_config(args.project)
    print('Configured names:', sorted(servers))
    if not args.add:
        return
    if conflicts(servers, args.add) or not args.executable:
        p.error('Possible duplicate server or missing --executable. Inspect existing commands.')
    servers[args.add] = server_entry(args)
    print(json.dumps({args.add:servers[args.add]}, indent=2))
    if args.apply:
        save(path, original, config)


if __name__ == '__main__':
    try:
        main()
    except (ValueError, OSError) as exc:
        raise SystemExit(str(exc)) from None
