"""Bounded file selection and reusable content records. Dmitry Osin."""
import hashlib
import json
import re
import stat
from pathlib import Path, PurePosixPath
from zipfile import ZipFile

from asset_sources import BUNDLE, page_for, read_url
from library_asset import FORMATS, plan, preflight, write_once

MAX_FILE = 64 * 1024**2
MAX_PACK = 256 * 1024**2


def check(ok, message):
    if not ok:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def within(root, path):
    check(path.resolve() == path and path.is_relative_to(root), 'Unexpected linked path')
    return path


def fetch(args):
    entry = BUNDLE['downloads'].get(args.pack)
    if not entry:
        return dict(status='manual', page=page_for(args.pack))
    dest = within(args.cache, args.cache/'downloads'/entry['sha256']/entry['filename'])
    note = dict(entry, page=page_for(args.pack), path=str(dest))
    if dest.exists():
        check(dest.stat().st_size <= MAX_PACK and sha(dest.read_bytes()) == entry['sha256'], 'Cache mismatch')
        return dict(note, status='cached')
    if not args.apply:
        return dict(note, status='preview')
    check(entry['channel'] == 'author' or args.allow_mirror, 'Confirm the displayed mirror with --allow-mirror')
    data = read_url(entry['url'], MAX_PACK)
    check(sha(data) == entry['sha256'], 'Unexpected download hash')
    write_once(dest, data)
    return dict(note, status='downloaded')


def selected(info):
    name = info.filename
    path = PurePosixPath(name)
    if path.suffix.lower() not in FORMATS or info.is_dir():
        return False
    check(not path.is_absolute() and '..' not in path.parts, 'Invalid archive name')
    check('\\' not in name and ':' not in name and name.isprintable(), 'Ambiguous name')
    check(not stat.S_ISLNK(info.external_attr >> 16), 'Linked member')
    check(not info.flag_bits & 1 and 0 < info.file_size <= MAX_FILE, 'Encrypted, empty or oversized file')
    check(info.file_size <= 250 * max(1, info.compress_size), 'Unexpected compression ratio')
    return True


def members(archive):
    check(len(archive.infolist()) <= 12000, 'Too many ZIP members')
    files = [x for x in archive.infolist() if selected(x)]
    check(len({x.filename.casefold() for x in files}) == len(files), 'Duplicate member')
    return files


def listing(args):
    check(args.file.stat().st_size <= MAX_PACK, 'ZIP too large')
    with ZipFile(args.file) as archive:
        files = members(archive)
        return dict(count=len(files), files=[dict(member=x.filename, bytes=x.file_size) for x in files])


def payload(args):
    file = args.file
    if file.suffix.lower() != '.zip':
        check(not args.member and file.stat().st_size <= MAX_FILE, 'Check --member and size')
        return file.suffix.lower(), file.read_bytes(), None
    check(file.stat().st_size <= MAX_PACK and args.member, 'Specify --member for a bounded ZIP')
    with ZipFile(file) as archive:
        match = next((x for x in members(archive) if x.filename == args.member), None)
        check(match is not None, 'No such supported member')
        data = archive.read(match)
    return Path(args.member).suffix.lower(), data, sha(file.read_bytes())


def existing(project, digest, exclude):
    catalog = project.resolve()/'assets/catalog'
    for manifest in sorted(catalog.glob('*/source.json')):
        if manifest == exclude or manifest.resolve() != manifest:
            continue
        row = json.loads(manifest.read_bytes())
        if row.get('sha256') == digest:
            file = manifest.with_name(row['file'])
            check(file.resolve() == file and sha(file.read_bytes()) == digest, 'Project object changed')
            return 'res://' + file.relative_to(project.resolve()).as_posix()
    return None


def install(args, ext, data, origin):
    outputs = plan(args, (ext, data), origin)
    preflight(outputs)
    record = json.loads(outputs[0][1])
    other = existing(args.project, record['sha256'], outputs[0][0])
    if other:
        return dict(status='reuse-existing', resource=other, sha256=record['sha256'])
    resource = 'res://' + outputs[1][0].relative_to(args.project.resolve()).as_posix()
    if args.apply:
        for path, content in reversed(outputs):
            write_once(path, content)
    return dict(status='verified' if args.apply else 'preview', resource=resource,
                record=record, receipt=outputs[3][0].stem)


def add(args):
    check(args.confirm_cc0, 'Confirm CC0 for this exact asset first')
    args.source = page_for(args.pack)
    args.license = 'CC0-1.0'
    ext, data, archive_hash = payload(args)
    origin = dict(pack=args.pack, member=args.member, archive_sha256=archive_hash,
                  location=args.origin, original_sha256=args.original_sha256)
    if args.original_sha256:
        check(re.fullmatch('[a-f0-9]{64}', args.original_sha256), 'Invalid original hash')
    check(args.origin.strip(), 'Record the actual source')
    return install(args, ext, data, origin)


def read_record(cache, path):
    within(cache, path)
    raw = path.read_bytes()
    check(sha(raw) == path.stem, 'Receipt mismatch')
    record = json.loads(raw)
    check(record['sha256'] == path.parent.name, 'Content reference mismatch')
    return record


def receipts(args):
    found = []
    for path in sorted((args.cache/'records').glob('*/*.json')):
        record = read_record(args.cache, path)
        fields = ('source','id','author','changes','sha256','origin')
        if args.query.casefold() in ' '.join(str(record.get(f,'')) for f in fields).casefold():
            found.append(dict(receipt=path.stem, **record))
    return dict(count=len(found), results=found[:args.limit])


def reuse(args):
    check(re.fullmatch('[a-f0-9]{64}', args.receipt), 'Use a full receipt hash')
    paths = list((args.cache/'records').glob('*/' + args.receipt + '.json'))
    check(len(paths) == 1, 'Expected exactly one receipt')
    record = read_record(args.cache, paths[0])
    for key in ('source','author','changes','license','evidence'):
        setattr(args, key, record[key])
    digest = record['sha256']
    check(re.fullmatch('[a-f0-9]{64}', digest), 'Invalid hash')
    ext = Path(record['file']).suffix
    check(ext in FORMATS, 'Unsupported extension')
    obj = within(args.cache, args.cache/'objects'/digest[:2]/(digest + ext))
    check(obj.stat().st_size <= MAX_FILE, 'Object too large')
    data = obj.read_bytes()
    check(sha(data) == digest, 'Cached object changed')
    return install(args, ext, data, record.get('origin'))
