"""Offline asset checks for both import paths. Author: Dmitry Osin."""
import base64
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from types import SimpleNamespace
import unittest
sys.dont_write_bytecode = True
from asset_store import install, reuse
from library_asset import plan, read_glb, describe

PNG = base64.b64decode('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII=')


def glb(doc):
    payload = json.dumps(doc).encode()
    payload += b' '*(-len(payload)%4)
    header = struct.pack('<4sIII4s',b'glTF',2,20+len(payload),len(payload),b'JSON')
    return header+payload


class Assets(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name).resolve()
        project = root/'game'
        project.mkdir()
        (project/'project.godot').write_text('config_version=5')
        self.args = SimpleNamespace(project=project,cache=root/'cache',source='local',author='Fixture',
                                    id='pixel',changes='none',evidence='fixture',apply=True,
                                    license='LicenseRef-ProjectOwned')

    def test_bad_formats(self):
        for ext in ('.png','.jpg','.webp','.wav','.ogg','.glb'):
            with self.assertRaises(ValueError):
                plan(self.args,(ext,b'not media'))
            with self.assertRaises(ValueError):
                install(self.args,ext,b'not media',None)
        self.assertFalse(self.args.cache.exists())
        self.assertFalse((self.args.project/'assets').exists())

    def test_invalid_glb(self):
        for payload in [b'glTF',glb({}),glb({'asset':{'version':'2.0'},'images':[{'uri':'missing.png'}]})]:
            with self.assertRaises(ValueError):
                read_glb(payload)
        with self.assertRaises(ValueError):
            describe(glb({'asset':{'version':'2.0'}}))

    def test_metadata(self):
        doc = dict(asset=dict(version='2.0'),accessors=[dict(count=3)],meshes=[
            dict(primitives=[dict(attributes=dict(POSITION=0),indices=-1)])])
        with self.assertRaises(ValueError):
            describe(glb(doc))
        doc['meshes'][0]['primitives'][0]['indices']=0
        self.assertEqual(describe(glb(doc))['mesh_triangles'],1)

    def test_reuse(self):
        result = install(self.args,'.png',PNG,None)
        self.args.receipt = result['receipt']
        self.args.id='copy'
        self.assertEqual(reuse(self.args)['status'],'reuse-existing')
        self.assertFalse((self.args.project/'assets/catalog/copy').exists())

    def test_conflict(self):
        result = install(self.args,'.png',PNG,None)
        path = self.args.project/result['resource'][6:]
        path.write_bytes(b'local edits')
        with self.assertRaises(ValueError):
            install(self.args,'.png',PNG,None)
        self.assertEqual(path.read_bytes(),b'local edits')

    def test_cli_mismatch(self):
        src = self.args.project.parent/'sample.png'
        src.write_text('text')
        args = [sys.executable,str(Path(__file__).with_name('library_asset.py')),'--file',str(src),'--apply']
        for key in ('id','project','cache','source','author','license','evidence','changes'):
            args.extend(['--'+key,str(getattr(self.args,key))])
        result = subprocess.run(args,capture_output=True,text=True)
        self.assertNotEqual(result.returncode,0)
        self.assertIn('mismatched format',result.stderr)
        self.assertFalse(self.args.cache.exists())


if __name__=='__main__':
    unittest.main()
