"""Plan or add one self-contained resource. Python 3.10+."""
import argparse
import hashlib
import json
import re
import struct
import sys
from pathlib import Path

FORMATS = {'.png', '.webp', '.jpg', '.glb', '.ogg', '.wav'}
LICENSES = ('CC0-1.0', 'LicenseRef-ProjectOwned')


def check_format(ext, data):
    tests = {
        '.png': len(data)>=33 and data.startswith(b'\x89PNG\r\n\x1a\n') and data[12:16] == b'IHDR',
        '.jpg': data.startswith(b'\xff\xd8\xff'),
        '.webp': data[:4] == b'RIFF' and data[8:12] == b'WEBP',
        '.wav': data[:4] == b'RIFF' and data[8:12] == b'WAVE',
        '.ogg': data.startswith(b'OggS') and b'vorbis' in data[:128],
        '.glb': data.startswith(b'glTF') and len(data) >= 20
    }
    if not tests.get(ext):
        raise ValueError('Unsupported or mismatched format')


def read_glb(data):
    if len(data)<20:
        raise ValueError('Truncated GLB header')
    magic, version, length, size, kind = struct.unpack_from('<4sIII4s', data)
    if (magic, version, length, kind) != (b'glTF', 2, len(data), b'JSON'):
        raise ValueError('Expected glTF 2.0 binary')
    if size % 4 or 20 + size > len(data):
        raise ValueError('Invalid GLB JSON length')
    doc = json.loads(data[20:20+size])
    if not isinstance(doc,dict) or doc.get('asset',{}).get('version')!='2.0':
        raise ValueError('Expected glTF 2.0 metadata')
    for item in doc.get('buffers', []) + doc.get('images', []):
        if 'uri' in item and not item['uri'].startswith('data:'):
            raise ValueError('Pack external dependencies into GLB first')
    return doc


def triangles(doc,p):
    if p.get('mode', 4) != 4:
        raise ValueError('Triangulate the model before measuring')
    idx = p.get('indices', p['attributes']['POSITION'])
    if type(idx) is not int or not 0<=idx<len(doc['accessors']):
        raise ValueError('Invalid geometry accessor')
    count = doc['accessors'][idx]['count']
    if type(count) is not int or count<3 or count%3:
        raise ValueError('Invalid triangle count')
    return count // 3


def describe(data):
    doc = read_glb(data)
    prims = [p for mesh in doc.get('meshes', []) for p in mesh['primitives']]
    if not prims:
        raise ValueError('No mesh primitives')
    total = sum(triangles(doc,p) for p in prims)
    return dict(meshes=len(doc.get('meshes', [])), primitives=len(prims),
                materials=len(doc.get('materials', [])), mesh_triangles=total,
                parts=[n['name'] for n in doc.get('nodes', [])
                       if n.get('name', '').startswith('Part_')])


def write_once(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f'Conflict at {path}. Choose a new asset ID.')
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('xb') as stream:
        stream.write(data)


def unpacked_file(args):
    return args.file.suffix.lower(), args.file.read_bytes()


def locations(args):
    project, cache = args.project.resolve(), args.cache.resolve()
    if not (project/'project.godot').is_file() or cache.is_relative_to(project):
        raise ValueError('Expected a Godot root and a separate external cache')
    if project.is_relative_to(cache):
        raise ValueError('Place the library outside the project tree')
    return project,cache


def metadata(args,ext,data,origin):
    if ext not in FORMATS or not re.fullmatch('[a-z][a-z0-9_-]{1,63}', args.id):
        raise ValueError('Unsupported extension or ID')
    check_format(ext,data)
    digest = hashlib.sha256(data).hexdigest()
    record = dict(id=args.id, source=args.source, author=args.author, license=args.license,
                  evidence=args.evidence, changes=args.changes, sha256=digest, file='asset'+ext)
    if not all(str(value).strip() for value in record.values()) or args.license not in LICENSES:
        raise ValueError('Complete the source, license, author, evidence and changes')
    if origin:
        record['origin'] = origin
    if ext == '.glb':
        record['geometry'] = describe(data)
    return record


def plan(args, supplied=None, origin=None):
    project,cache = locations(args)
    ext,data = supplied or unpacked_file(args)
    record = metadata(args,ext,data,origin)
    digest = record['sha256']
    dest = project/'assets'/'catalog'/args.id
    if not dest.resolve().is_relative_to(project):
        raise ValueError('Output must remain inside this project')
    manifest = (json.dumps(record, indent=2, ensure_ascii=False)+'\n').encode()
    outputs = [(dest/'source.json', manifest), (dest/record['file'], data),
            (cache/'objects'/digest[:2]/(digest+ext), data),
            (cache/'records'/digest/(hashlib.sha256(manifest).hexdigest()+'.json'), manifest)]

    for path, _ in outputs:
        if path.resolve() != path or path.is_symlink():
            raise ValueError('Linked output path')
    return outputs


def preflight(outputs):
    for path, data in outputs:
        if path.exists() and path.read_bytes() != data:
            raise ValueError(f'Conflict at {path}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ('file','project','cache'):
        parser.add_argument('--'+key, type=Path, required=True)
    for key in ('id','source','author','evidence','changes'):
        parser.add_argument('--'+key, required=True)
    parser.add_argument('--license', choices=LICENSES, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    outputs = plan(args)
    preflight(outputs)
    print(outputs[0][1].decode())
    for path, data in outputs:
        print('APPLY' if args.apply else 'PLAN', path)
        if args.apply:
            write_once(path, data)


if __name__ == '__main__':
    try:
        main()
    except (OSError,ValueError,TypeError,KeyError,AttributeError,IndexError,struct.error) as error:
        sys.exit(str(error))
