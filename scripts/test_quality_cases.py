"""Contract tests for the explicit project runner."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from quality_cases import cases, matrix, script_step
from quality_runtime import evaluate
from quality_report import decisions


class ProjectCases(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root/'run.gd').touch()
        self.entry = dict(suite='script', id='play', script='res://run.gd', expect='PASS game')
        self.file = self.root/'cases.json'

    def test_arguments_stay_after_separator(self):
        extra = ['--path','a b','--headless','--','--wide','*','']
        step = cases(SimpleNamespace(suite='script', project=self.root, script='res://run.gd',
                                     expect_prefix='PASS ', user_args=extra))[0]
        self.assertEqual(step.args, ('--script','res://run.gd','--',*extra))
        self.assertEqual(step.display, 'headless')
        self.assertEqual(step.match, 'prefix')

    def test_path(self):
        for path in ('res:///run.gd', 'res://../run.gd', 'run.gd', 'res://.\\run.gd',
                     'res://C:/run.gd','res://./run.gd','res://absent.gd','res://run.gd:run.gd',
                     'res://run.gd/../run.gd','res://x.tscn',None):
            with self.subTest(path=path), self.assertRaises(ValueError):
                script_step(self.root, dict(self.entry, script=path))

    def test_manifest(self):
        self.file.write_text(json.dumps([{'suite':'boot'}, self.entry]))
        result = matrix(self.root,self.file)
        self.assertEqual([s.name for s in result], ['boot','script.play'])
        for obj in ([],{},[self.entry]*2,[self.entry,dict(self.entry,id='PLAY')],
                    [{'suite':'boot','args':[]}],[{'suite':'boot'}]*2,
                    [self.entry]*65,
                    [dict(self.entry,id='bad.id')], [dict(self.entry,command='ignored')],
                    [dict(self.entry,args='--foo')], [dict(self.entry,args=[3])]):
            self.file.write_text(json.dumps(obj))
            with self.assertRaises(ValueError):
                matrix(self.root,self.file)
        self.file.write_text('[{"suite":"script","suite":"boot"}]')
        with self.assertRaises(ValueError):
            matrix(self.root,self.file)

    def test_invalid_options(self):
        for extra in ({'expect':None},{'expect':' '},{'expect':'x\ny'},{'expect':'PASS\u2028x'},
                      {'expect_prefix':'X'},{'args':['\0']},{'resolution':'1x2'}, {'display':'auto'},
                      *({'display':'windowed','resolution':r} for r in ('',None,'-1x2','0x1','1x2x3','16385x1'))):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                script_step(self.root, dict(self.entry,**extra))
        for extra in ({'display':'headless'}, {'user_args':[]}, {'matrix':self.file}, {'expect':'PASS'}):
            with self.assertRaises(ValueError):
                cases(SimpleNamespace(suite='boot', **extra))

    def test_exact_and_prefix(self):
        step = script_step(self.root,self.entry)
        prefix = script_step(self.root,dict(id='case',script='res://run.gd',expect_prefix='PASS game '))
        for item,log,passed in [(step,'PASS game',True),(step,'PASS game more',False),
                                (prefix,'PASS game 24',True),(prefix,'a PASS game 24',False),
                                (step,'a\u2028PASS game',False),(step,'\x1b[31mPASS game\x1b[0m\r',True)]:
            self.assertEqual(evaluate(item,0,log)['status'], 'PASS' if passed else 'FAIL')
        for marker in ('orbit_json','ATLAS PASS 28','QUALITY PASS reload checks='):
            item = script_step(self.root, dict(self.entry,expect=marker))
            self.assertEqual(evaluate(item,0,marker)['status'],'PASS')

    def test_no_false_success(self):
        step = script_step(self.root,self.entry)
        for code,out,err in [(0,'','PASS game'),(0,'',''),(1,'PASS game',''),
                             (0,'PASS game','ERROR: broken'),(0,'PASS game\nSCRIPT ERROR: bad',''),
                             (0,'PASS game','FAIL'), (0,'FAIL: bad\nPASS game',''),
                             (0,'FAIL bad\nPASS game',''),(0,'PASS game','QUALITY FAIL!')]:
            self.assertEqual(evaluate(step,code,out,err)['status'], 'FAIL')

    def test_skips_cannot_cancel_cases(self):
        step = script_step(self.root,self.entry)
        for skip in (['script=x'],['matrix=y'],['boot='],['x=1','x=2']):
            with self.assertRaises(ValueError):
                decisions(SimpleNamespace(cases=[step], suite='matrix',skip=skip))
