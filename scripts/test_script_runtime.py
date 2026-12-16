"""Run explicit script regressions on a real Godot editor in disposable projects."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from test_quality_runtime import CONFIG, SCENE

TOOL = Path(__file__).with_name('quality.py')
PROGRAM = '''extends SceneTree
func _initialize():
    var args = OS.get_cmdline_user_args()
    if args.size() != 3 or args[1] != "--wide" or args[2] != "two words":
        quit(3)
        return
    if args[0] == "missing":
        quit(0)
        return
    if args[0] == "timeout":
        return
    for path in ["res://.godot/save", "user://save"]:
        if FileAccess.file_exists(path):
            quit(4)
            return
        var f = FileAccess.open(path,FileAccess.WRITE)
        f.store_line("written")
        f.close()
    print("PASS script")
    if args[0] == "error":
        push_error("visible failure")
    quit(0)
'''


def verify(home, engine, case, expected):
    project = home/'game'
    dest = home/case
    args = [sys.executable,'-B',str(TOOL),'test','--project',str(project),
            '--engine',engine,'--out',str(dest)]
    if case!='preview':
        args += ['--apply']
    if case=='batch':
        entries = [dict(id=name, suite='script', script='res://run.gd', expect='PASS script',
                        args=['ok','--wide','two words']) for name in ('first','second')]
        manifest = home/'cases.json'
        manifest.write_text(json.dumps(entries))
        args += ['--suite','matrix','--matrix',str(manifest)]
    else:
        if case=='timeout':
            args += ['--timeout','10']
        args += ['--suite','script','--script','res://run.gd','--expect-prefix','PASS scr',
                 '--',case,'--wide','two words']
    proc = subprocess.run(args,capture_output=True,timeout=100)
    result = json.loads(proc.stdout)
    assert proc.returncode==expected and result['status']==['PASS','FAIL','BLOCKED','NOT_RUN'][expected],result
    if case=='preview':
        assert not dest.exists() and all(s['status']=='NOT_RUN' for s in result['steps'])
    else:
        assert json.loads((dest/'report.json').read_bytes())==result
        xml = ET.parse(dest/'junit.xml').getroot()
        assert int(xml.get('failures'))==expected and xml.get('errors')=='0'
        assert [x.get('name') for x in xml.findall('testcase')]==[s['name'] for s in result['steps']]
        last = result['steps'][-1]
        if case=='error':
            assert last['exit_code']==0 and 'visible failure' in last['message'] and last['marker']
        if case=='timeout':
            assert last['message']=='Timeout'
        if case=='missing':
            assert last['message']=='Missing success marker'
    print(case,result['status'],'as expected',flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--engine',required=True)
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as folder:
        home = Path(folder)
        game = home/'game'
        game.mkdir()
        files = {'project.godot':CONFIG, 'Main.tscn':SCENE,'Test.gd':'extends Node\n','run.gd':PROGRAM}
        for path,body in files.items():
            (game/path).write_text(body)
        for case,expected in [('preview',3),('ok',0),('error',1),('missing',1),('batch',0),('timeout',1)]:
            verify(home,args.engine,case,expected)
        assert {p.name:p.read_text() for p in game.iterdir()}==files


if __name__ == '__main__':
    main()
