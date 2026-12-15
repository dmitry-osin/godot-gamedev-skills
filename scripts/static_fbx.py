"""Convert one trusted static FBX in Blender background mode. Dmitry Osin."""
import sys
from pathlib import Path
import bpy


def check_scene():
    if bpy.data.actions or bpy.data.armatures or bpy.data.shape_keys:
        raise ValueError('Static props only')
    if not any(mesh.polygons for mesh in bpy.data.meshes):
        raise ValueError('No mesh faces')
    if any(not image.has_data for image in bpy.data.images):
        raise ValueError('Missing texture data')


def main():
    if not bpy.app.background:
        raise ValueError('Use Blender in background mode')
    src, dst = map(Path, sys.argv[sys.argv.index('--')+1:])
    if src.suffix.lower() != '.fbx' or dst.suffix.lower() != '.glb' or dst.exists():
        raise ValueError('Expected FBX input and new GLB output')
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if 'FINISHED' not in bpy.ops.import_scene.fbx(filepath=str(src.resolve())):
        raise ValueError('Import failed')
    check_scene()
    result = bpy.ops.export_scene.gltf(filepath=str(dst.resolve()), export_format='GLB',
                                      export_animations=False, export_extras=True)
    if 'FINISHED' not in result:
        raise ValueError('Export failed')


if __name__ == '__main__':
    main()
