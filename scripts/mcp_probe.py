"""Check an explicitly selected local MCP server. Python 3.11+, mcp 1.x. Dmitry Osin."""
import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client


def require(condition, label):
    if not condition:
        raise ValueError(label)


def executable(path):
    require(path.is_file(), 'Expected an installed executable')
    return str(path.absolute())


def settings(args):
    env = {k: os.environ[k] for k in ('XDG_DATA_HOME', 'XDG_CONFIG_HOME', 'XDG_CACHE_HOME') if k in os.environ}
    command = executable(args.executable)
    argv = []
    if args.target == 'godot':
        require((args.project/'project.godot').is_file(), 'Select a Godot project')
        env.update(GODOT_MCP_PROJECT_PATH=str(args.project.resolve()), GODOT_MCP_CONFIG_VERSION='1',
                   GODOT_MCP_READ_ONLY='1')
        argv = [executable(args.server_js)]
    elif args.target == 'assetmcp':
        require(args.cache.is_dir() and args.file.is_file(), 'Use an existing cached GLB')
        require(args.file.resolve().is_relative_to(args.cache.resolve()), 'File outside library')
        require(args.file.suffix.lower() == '.glb', 'Expected GLB')
        env.update(ASSETMCP_LIBRARY_DIR=str(args.cache.resolve()), ASSETMCP_TRANSPORT='stdio',
                   ASSETMCP_PREVIEW_DIR=str(args.cache.resolve()/'previews'))
        argv = ['-m', 'assetmcp.server']
    else:
        env.update(BLENDER_MCP_DISABLE_TELEMETRY='1', BLENDERMCP_NO_UPDATE_CHECK='1')
    return StdioServerParameters(command=command, args=argv, env=env)


async def call(client, name, **params):
    reply = await client.call_tool(name, params)
    require(not reply.isError and reply.content, name + ' failed')
    value = getattr(reply.content[0], 'text', '').strip()
    require(value and not value.lower().startswith(('error', 'could not')), name + ' returned an error')
    return value


async def godot(client, args):
    source = (args.project/args.scene).resolve(strict=True)
    require(source.is_relative_to(args.project.resolve()) and source.is_file(), 'Invalid scene')
    uri = 'res://' + source.relative_to(args.project.resolve()).as_posix()
    await call(client, 'discover_tools', request='asset_ops', activate=True)
    names = {t.name for t in (await client.list_tools()).tools}
    require('asset_get_dependencies' in names, 'Missing asset_ops tools')
    data = json.loads(await call(client, 'asset_get_dependencies', file_path=uri))
    require(data.get('success') is True and data.get('path') == uri, 'Scene lookup failed')
    paths = {item['path'] for item in data['dependencies']}
    require(args.expect in paths and args.expect in source.read_text(encoding='utf-8'), 'Dependency mismatch')
    return 'scene dependency matched'


async def assetmcp(client, args):
    data = json.loads(await call(client, 'inspect_asset', path=str(args.file.resolve())))
    require(Path(data['path']).resolve() == args.file.resolve(), 'Returned a different file')
    require(data['size_bytes'] == args.file.stat().st_size, 'Unexpected GLB size')
    count = data['model']['geometry_count']
    require(count > 0, 'No geometry')
    return f'GLB matched, geometries={count}'


async def blender(client, args):
    value = await call(client, 'get_addon_status', update=False)
    status, _ = json.JSONDecoder().raw_decode(value)
    require(status.get('blender_version') and status.get('addon_version'), 'Missing add-on status')
    summary = await call(client, 'get_scene_info', query=args.expect, limit=20)
    require(any(line.startswith(args.expect + ' | ') for line in summary.splitlines()), 'Object not found')
    return 'Blender object matched'


async def run(args):
    async with stdio_client(settings(args)) as streams:
        async with ClientSession(*streams) as client:
            info = await client.initialize()
            tools = (await client.list_tools()).tools
            print(f'Initialized {args.target}, tools={len(tools)}')
            require(info.serverInfo and tools, 'No tools')
            return await args.check(client, args)


def reason(error):
    if isinstance(error, BaseExceptionGroup):
        return reason(error.exceptions[0])
    if type(error) is ValueError:
        return str(error)
    return type(error).__name__


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest='target', required=True)
    for check, paths in [(godot, ['project', 'server-js', 'scene']), (assetmcp, ['cache', 'file']), (blender, [])]:
        sub = subs.add_parser(check.__name__)
        sub.set_defaults(check=check)
        for key in ['executable', *paths]:
            sub.add_argument('--' + key, type=Path, required=True)
        if check != assetmcp:
            sub.add_argument('--expect', required=True)
    args = parser.parse_args()
    try:
        result = asyncio.run(asyncio.wait_for(run(args), timeout=45))
    except Exception as error:
        sys.exit(f'NOT VERIFIED: {reason(error)}')
    print('PASS:', result)


if __name__ == '__main__':
    main()
