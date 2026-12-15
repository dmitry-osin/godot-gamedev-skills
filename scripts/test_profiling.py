"""Offline regression fixtures for Godot profiling. Author: Dmitry Osin."""
from copy import deepcopy
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import wave
sys.dont_write_bytecode = True
from asset_metrics import inventory
from compare_runs import aggregate, compare
from frame_metrics import BASE, ENV, RENDER, summarize, validate
from hot_paths import inspect

TOOL = Path(__file__).with_name('profile_game.py')


def fixture(value=10, n=300):
    options = dict(scene='res://Main.tscn',scenario='main',project='Game',device='test',
                   label='a',profile='pc60',frames=n,warmup=20,probe='0.7.0',managed=False)
    env = dict.fromkeys(ENV, 'test')
    env.update(os='Linux',display='headless',render=False,cap=0,vsync=-1,scale_3d=1.0,debug=True,editor_binary=True)
    series = {key:[1]*n for key in BASE}
    series['frame_ms'] = [value]*n
    return dict(schema=1,settings=options,environment=env,events=[],series=series,managed={})


class Statistics(unittest.TestCase):
    def test_intervals(self):
        data = fixture(n=100)
        data['series']['frame_ms'] = list(range(1,101))
        frames = summarize(data)['frames']
        self.assertEqual((frames['median'],frames['p95'],frames['p99']),(50.5,95,99))
        self.assertAlmostEqual(frames['fps'],1000/50.5)
        self.assertEqual((frames['over_count'],frames['spikes'],frames['worst_frame']),(84,67,99))

    def test_android(self):
        data = fixture(25)
        data['settings']['profile'] = 'android30'
        self.assertTrue(summarize(data)['frames']['within_budget'])
        self.assertIn('platform_mismatch',aggregate([data])['warnings'])
        data['settings']['profile'] = 'android60'
        self.assertFalse(summarize(data)['frames']['within_budget'])

    def test_no_renderer(self):
        data = fixture()
        self.assertIn('viewport_gpu_ms',summarize(data)['unavailable'])
        data['environment'].update(display='X11',render=True)
        data['series'].update({k:[0]*300 for k in RENDER})
        data['series']['viewport_cpu_ms'] = [3]*300
        result = summarize(data)
        self.assertIn('viewport_gpu_ms',result['unavailable'])
        self.assertEqual(result['counters']['viewport_cpu_ms']['p95'],3)
        self.assertEqual(result['counters']['draw_calls']['peak'],0)

    def test_managed(self):
        data = fixture()
        data['settings']['managed'] = True
        data['managed'] = dict(heap_bytes=[80]+[48]*300,allocated_bytes=list(range(301)),
                               gc_gen0=[1]*60+[2]*241)
        result = summarize(data)
        self.assertEqual(result['managed']['heap_bytes']['delta'],-32)
        self.assertEqual(result['managed']['allocated_bytes']['delta'],300)
        self.assertEqual(result['gc_frames']['gc_gen0'],[59])
        data['managed']['gc_gen0'][-1] = 0
        self.assertRaises(ValueError,validate,data)

    def test_invalid_frames(self):
        for bad in [0,-1,None,True,float('nan'),float('inf')]:
            data = fixture()
            data['series']['frame_ms'][10] = bad
            self.assertRaises(ValueError,validate,data)
        data = fixture()
        data['series']['nodes'].pop()
        self.assertRaises(ValueError,validate,data)

    def test_bad_environment(self):
        for key,value in [('os',''),('cap','0'),('cap',True),('vsync',1.2),('debug',1),
                          ('editor_binary',None),('scale_3d',float('nan')),('scale_3d',0)]:
            data = fixture()
            data['environment'][key] = value
            self.assertRaises(ValueError,compare,[data]*3,[data]*3)
        data = fixture()
        data['schema'] = True
        self.assertRaises(ValueError,validate,data)

    def test_decisions(self):
        a,b = fixture(),fixture(15)
        b['settings']['label'] = 'next'
        b['series']['nodes'][-1] = 12
        diff = compare([a]*3,[b]*3)
        self.assertEqual(diff['counter_delta']['nodes.peak'],11)
        self.assertEqual(diff['verdict'],'regression')
        self.assertEqual(compare([a],[b])['verdict'],'inconclusive')
        self.assertEqual(compare([a]*3,[fixture(10.2)]*3)['verdict'],'no_p95_regression')
        self.assertEqual(compare([a]*3,[a,a,fixture(30)])['verdict'],'inconclusive')

    def test_incompatible(self):
        a = fixture()
        for key in ['device','profile','scenario','project','warmup']:
            b = deepcopy(a)
            b['settings'][key] = 'other'
            self.assertRaises(ValueError,compare,[a],[b])
        b = deepcopy(a)
        b['environment']['cap'] = 30
        self.assertRaises(ValueError,compare,[a],[b])
        self.assertRaises(ValueError,compare,[a],[a,a])

    def test_events(self):
        data = fixture(n=301)
        data['settings']['scenario'] = 'orbit'
        self.assertRaises(ValueError,validate,data)
        data['events'] = [[0,0],[75,1],[150,2],[225,3]]
        validate(data)


class Project(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.root = self.base/'game'
        self.root.mkdir()
        self.conf = self.root/'project.godot'
        self.conf.write_text('[application]\nconfig/name="Test"\nrun/main_scene="res://Main.tscn"\n')

    def cli(self, expected, *args):
        r = subprocess.run([sys.executable,str(TOOL),*map(str,args)],capture_output=True,text=True)
        self.assertEqual(r.returncode,expected,r.stderr[:180])
        return r.stdout

    def test_prepare(self):
        out = self.base/'bench'
        command = ['prepare','--project',self.root,'--device','test','--label','a','--project-id','x']
        before = self.conf.read_bytes()
        self.cli(0,*command,'--out',out)
        self.assertFalse(out.exists())
        self.cli(2,*command,'--out',self.root/'bad','--apply')
        self.cli(0,*command,'--out',out,'--apply')
        self.cli(2,*command,'--out',out,'--apply')
        self.assertNotEqual(before,(out/'project.godot').read_bytes())
        self.assertEqual(before,self.conf.read_bytes())
        self.assertFalse((out/'gd_profile/ManagedProbe.cs').exists())
        self.cli(0,'run','--project',out,'--engine',sys.executable,'--out',self.base/'data')
        self.assertFalse((self.base/'data').exists())

    def test_compare_exit(self):
        a,b = self.base/'a',self.base/'b'
        for folder,value in ((a,10),(b,18)):
            folder.mkdir()
            for i in range(3):
                (folder/f'{i}.json').write_text(json.dumps(fixture(value)))
        self.cli(1,'compare',a,b,'--strict')
        self.cli(3,'compare',a/'1.json',b/'1.json','--strict')
        self.cli(2,'compare',a,b/'1.json','--strict')
        self.cli(0,'compare',a,a,'--strict')

    def test_assets(self):
        header = b'\x89PNG\r\n\x1a\n\0\0\0\rIHDR'+struct.pack('>II',2048,2048)
        for file in ('a.png','b.png'):
            (self.root/file).write_bytes(header)
        with wave.open(str(self.root/'s.wav'),'wb') as sound:
            sound.setparams((1,2,8000,0,'NONE',''))
            sound.writeframes(bytes(16000))
        d = inventory(self.root)
        self.assertEqual(len(d['review_large']),2)
        self.assertEqual(len(d['duplicate_groups']),1)
        self.assertEqual(d['assets'][0]['seconds'],1)
        (self.root/'c.png').write_bytes(b'bad')
        self.cli(2,'scan','--assets-only','--project',self.root)

    def test_model(self):
        blob = b'{"meshes":[{"primitives":[{},{}]}]} '
        glb = struct.pack('<4sIII4s',b'glTF',2,len(blob)+20,len(blob),b'JSON')+blob
        (self.root/'a.glb').write_bytes(glb)
        self.assertEqual(inventory(self.root)['assets'][0]['primitive_groups'],2)
        (self.root/'a.glb').write_bytes(glb[:15])
        self.assertTrue(inventory(self.root)['errors'])

    def test_syntax(self):
        (self.root/'a.gd').write_text('func _process(d):\n    # load("a")\n    for i in 2: print("get_node")\n')
        (self.root/'b.cs').write_text('class A { void _Process(double d){ var a = new int[1]; GetNode<B>("x"); } }')
        d = inspect(self.root)
        self.assertFalse(d['errors'])
        self.assertEqual(sorted(f['rule'] for f in d['findings']),['construction','format','lookup'])
        self.assertEqual(sum(f['in_loop'] for f in d['findings']),1)
        (self.root/'bad.gd').write_text('func missing(')
        self.assertTrue(inspect(self.root)['errors'])


if __name__ == '__main__':
    unittest.main()
