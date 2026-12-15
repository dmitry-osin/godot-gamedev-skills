"""Build a static mobile candidate in a fresh Blender background process."""
import sys
from pathlib import Path
import bpy


def simplify(obj, ratio):
    if len(obj.data.polygons) < 100:
        return
    modifier = obj.modifiers.new("Mobile candidate", 'DECIMATE')
    modifier.ratio = ratio
    modifier.use_collapse_triangulate = True


def check_scene():
    if bpy.data.actions or bpy.data.armatures or bpy.data.shape_keys:
        raise ValueError('Static props only')
    if not any(mesh.polygons for mesh in bpy.data.meshes):
        raise ValueError('No mesh faces')
    if any(not image.has_data for image in bpy.data.images):
        raise ValueError('Missing texture data')


def main():
    if not bpy.app.background:
        raise ValueError("Use a separate background process")
    source, target, ratio = sys.argv[sys.argv.index("--") + 1:]
    src, dst = Path(source).resolve(), Path(target).resolve()
    if dst.exists() or dst.suffix.lower() != '.glb' or src.suffix.lower() != '.glb':
        raise ValueError("Use GLB input and a new GLB output")
    if not 0 < float(ratio) <= 1:
        raise ValueError("Expected 0 < ratio <= 1")
    bpy.ops.wm.read_factory_settings(use_empty=True)
    if 'FINISHED' not in bpy.ops.import_scene.gltf(filepath=str(src)):
        raise ValueError("Import failed")
    check_scene()
    for obj in bpy.context.scene.objects:
        if obj.type == 'MESH':
            simplify(obj, float(ratio))
    result = bpy.ops.export_scene.gltf(filepath=str(dst), export_format='GLB',
        export_apply=True, export_animations=False, export_extras=True)
    if 'FINISHED' not in result:
        raise ValueError("Export failed")


if __name__ == '__main__':
    main()
