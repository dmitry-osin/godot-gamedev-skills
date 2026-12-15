"""Source asset inventory. No engine execution or decoding. Author: Dmitry Osin."""
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import struct
import wave
from benchmark import EXCLUDED, read_config, require

TYPES = {'texture':'png jpg jpeg webp svg tga bmp exr hdr ktx dds',
         'model':'glb gltf fbx dae obj blend mesh',
         'audio':'wav mp3 ogg flac'}
EXT = {'.'+suffix:kind for kind,names in TYPES.items() for suffix in names.split()}


def png(path):
    with path.open('rb') as f:
        header = f.read(24)
    require(header[:16]==b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR','bad_png_header')
    w,h = struct.unpack('>II',header[16:])
    require(w>0 and h>0,'empty_png')
    return dict(width=w,height=h,rgba8_no_mips_bytes=w*h*4)


def svg(path):
    with path.open('rb') as f:
        tag = re.search(rb'<svg\b[^>]*>',f.read(16384))
    require(tag,'missing_svg_header')
    sizes = {k.decode():float(v) for k,v in re.findall(
        rb'''\s(width|height)\s*=\s*["']([0-9.]+)(?:px)?["']''',tag[0])}
    return {'declared_px':sizes}


def sound(path):
    with wave.open(str(path),'rb') as wav:
        frames = wav.getnframes()
        return dict(seconds=frames/wav.getframerate(),channels=wav.getnchannels(),
                    sample_rate=wav.getframerate(),pcm_bytes=frames*wav.getnchannels()*wav.getsampwidth())


def model(path):
    with path.open('rb') as f:
        if path.suffix.lower()=='.glb':
            magic,version,total,length,tag = struct.unpack('<4sIII4s',f.read(20))
            require(magic==b'glTF' and version==2 and total==path.stat().st_size,'bad_glb')
            require(tag==b'JSON' and 0<length<=total-20,'bad_json_chunk')
        else:
            length = path.stat().st_size
        require(length<=16777216,'model_metadata_over_16MiB')
        data = json.loads(f.read(length))
    meshes = data.get('meshes',[])
    return dict(meshes=len(meshes),materials=len(data.get('materials',[])),
                primitive_groups=sum(len(m.get('primitives',[])) for m in meshes))


META = {'.png':png,'.svg':svg,'.wav':sound,'.glb':model,'.gltf':model}


def describe(root, path):
    ext = path.suffix.lower()
    size = path.stat().st_size
    entry = dict(path=path.relative_to(root).as_posix(),kind=EXT[ext],source_bytes=size)
    if ext in META:
        entry.update(META[ext](path))
    digest = hashlib.sha256()
    with path.open('rb') as f:
        for chunk in iter(lambda:f.read(1024*1024),b''):
            digest.update(chunk)
    entry['sha256'] = digest.hexdigest()
    return entry


def asset_paths(root, errors):
    def failed(exc):
        errors.append(dict(path=Path(exc.filename).relative_to(root).as_posix(),reason='unreadable'))
    for base,dirs,files in os.walk(root,onerror=failed):
        dirs[:] = sorted(d for d in dirs if d not in EXCLUDED and d!='addons')
        for name in sorted(files+dirs):
            path = Path(base)/name
            if path.is_symlink() or getattr(path,'is_junction',lambda:False)():
                errors.append(dict(path=path.relative_to(root).as_posix(),reason='link_skipped'))
                if name in dirs:
                    dirs.remove(name)
            elif path.suffix.lower() in EXT and path.is_file():
                yield path


def inventory(root):
    read_config(root)
    assets,errors = [],[]
    hashes = defaultdict(list)
    for path in asset_paths(root,errors):
        try:
            item = describe(root,path)
        except (OSError,ValueError,TypeError,EOFError,struct.error,wave.Error,AttributeError) as exc:
            errors.append(dict(path=path.relative_to(root).as_posix(),reason=type(exc).__name__))
            continue
        hashes[item['sha256']].append(item['path'])
        assets.append(item)
    return dict(assets=sorted(assets,key=lambda item:-item['source_bytes']),errors=errors,
                source_bytes=sum(a['source_bytes'] for a in assets),
                duplicate_groups=[v for v in hashes.values() if len(v)>1],
                review_large=[a['path'] for a in assets if a['source_bytes']>=8388608
                              or a.get('rgba8_no_mips_bytes',0)>=16777216])
