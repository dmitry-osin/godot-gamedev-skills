"""Offline regression tests for inspect_architecture. Author: Dmitry Osin."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True
from inspect_architecture import DEFAULT, report
from layer_rules import cycles


class ArchitectureTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.write('project.godot', '[autoload]\nGame="*res://a.gd"\n[display]\nx=2')

    def write(self, name, data):
        file = self.root/name
        file.parent.mkdir(parents=True,exist_ok=True)
        file.write_text(data,encoding='utf-8')
        return file

    def scan(self):
        return report(self.root, DEFAULT)

    def cli(self, expected, *args):
        tool = Path(__file__).with_name('inspect_architecture.py')
        p = subprocess.run([sys.executable,str(tool),'--project',str(self.root),*args],
                           capture_output=True,text=True)
        self.assertEqual(p.returncode,expected,p.stderr)
        self.assertNotIn(str(self.root),p.stdout)
        return json.loads(p.stdout)

    def test_metrics_and_read_only(self):
        src = '''# if a and b
func check(a,b):
    if a and b:
        if b: return "if if if"
    return ""
'''
        f = self.write('a.gd',src)
        before = f.read_bytes()
        data = self.cli(0)
        self.assertEqual(data['autoload'],['Game'])
        self.assertEqual(data['files'][0]['methods'],[
            dict(name='check',line=2,lines=4,cyclomatic=4,cognitive=4)])
        self.assertEqual(self.cli(1,'--strict','--cyclomatic','3')['findings'][0]['line'],2)
        self.assertEqual(f.read_bytes(),before)
        self.assertEqual(len(list(self.root.iterdir())),2)

    def test_cs(self):
        self.write('Model.cs','''using Godot;
namespace Game.Domain;
class C {
 bool a,b;
 bool M() { if (a || b) return true; return false; }
 void Bind() { button.Pressed += Save; }
}''')
        data = self.scan()
        self.assertTrue(data['complete'])
        file = data['files'][0]
        self.assertEqual(file['layer'],'domain')
        self.assertEqual(file['boolean_declarations'],2)
        self.assertEqual(file['methods'][0]['cyclomatic'],3)
        self.assertEqual({i['rule'] for i in data['findings']},{'engine_or_io','subscription_review'})

    def test_cycle(self):
        self.write('Domain/a.gd','const B = preload("../Presentation/b.gd")')
        self.write('Presentation/b.gd','const A = preload("res://Domain/a.gd")')
        self.assertEqual({i['rule'] for i in self.scan()['findings']},{'cycle','layer'})
        self.assertEqual(list(cycles({'a':['b','c'],'b':['c'],'c':[]})),[])

    def test_ignored_and_paired(self):
        self.write('addons/x.gd','func ???')
        self.write('.godot/y.gd','func ???')
        self.write('Domain/A.cs','class A { string x = "Godot.FileAccess"; }')
        self.write('Main.gd','func f():\n    a.connect(b)\n    a.disconnect(b)')
        data = self.cli(0,'--strict')
        self.assertEqual(len(data['files']),2)
        self.assertFalse(data['findings'])

    def test_import(self):
        self.write('Domain/A.cs','using Game.Presentation; class C {}')
        self.assertEqual(self.scan()['findings'][0]['rule'],'layer')

    def test_bad_input(self):
        self.write('a.gd','func broken(')
        self.write('b.cs','class B {')
        self.write('valid.cs','class Valid {}')
        data = self.cli(2,'--strict')
        self.assertFalse(data['complete'])
        self.assertEqual(len(data['errors']),2)
        self.assertEqual(len(data['files']),1)

    def test_empty(self):
        self.assertEqual(self.cli(2)['errors'][0]['reason'],'no_scripts')

    def test_link(self):
        f = self.write('safe.gd','extends Node')
        try:
            (self.root/'skip.gd').symlink_to(f)
        except OSError:
            self.skipTest('No symlink support')
        self.assertEqual(self.cli(2)['errors'][0]['reason'],'link_skipped')


if __name__ == '__main__':
    unittest.main()
