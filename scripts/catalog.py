"""Search and reuse Godot resources. Python 3.10+. Dmitry Osin."""
import argparse
import json
import struct
import sys
import zipfile
from pathlib import Path

sys.dont_write_bytecode = True
from asset_sources import search
from asset_store import add, fetch, listing, receipts, reuse, check


def command(subs, name, func, **options):
    parser = subs.add_parser(name)
    parser.set_defaults(run=func)
    for key, kind in options.items():
        parser.add_argument('--' + key, type=kind, required=True)
    if name not in ('list', 'local'):
        parser.add_argument('--apply', action='store_true')
    if name in ('search', 'local'):
        parser.add_argument('query', nargs='?', default='')
        parser.add_argument('--limit', type=int, default=20)
    return parser


def parse():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument('--cache', type=Path, required=True)
    subs = cli.add_subparsers(dest='action', required=True)
    lookup = command(subs, 'search', search)
    lookup.add_argument('--online', action='store_true')
    lookup.add_argument('--provider', choices=['all','kenney','quaternius'], default='all')
    lookup.add_argument('--kind', choices=['any','3d','2d','ui','audio','textures'], default='any')
    lookup.add_argument('--style', choices=['any','low-poly','flat','pixel'], default='any')
    lookup.add_argument('--pages', type=int, choices=range(1, 21), default=1)
    command(subs, 'fetch', fetch, pack=str).add_argument('--allow-mirror', action='store_true')
    command(subs, 'list', listing, file=Path)
    command(subs, 'local', receipts)
    command(subs, 'reuse', reuse, receipt=str, id=str, project=Path)
    transfer = command(subs, 'add', add, file=Path, pack=str, project=Path, id=str,
                       evidence=str, origin=str, author=str, changes=str)
    transfer.add_argument('--member')
    transfer.add_argument('--original-sha256')
    transfer.add_argument('--confirm-cc0', action='store_true')
    return cli.parse_args()


def main():
    args = parse()
    args.cache = args.cache.resolve()
    check(1 <= getattr(args, 'limit', 1) <= 500, 'Limit must be 1..500')
    if any((folder/'project.godot').is_file() for folder in (args.cache, *args.cache.parents)):
        raise ValueError('Use a cache outside all Godot projects')
    if args.action == 'search':
        check(not args.apply or args.online, 'Index refresh requires --online')
    print(json.dumps(args.run(args), ensure_ascii=False, indent=2))


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, IndexError, AttributeError,
            zipfile.BadZipFile, struct.error, NotImplementedError) as error:
        sys.exit(str(error))
