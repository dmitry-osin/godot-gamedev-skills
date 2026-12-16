"""One set of outcomes for JSON, JUnit and command exit codes. Author: Dmitry Osin."""
import json
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
from benchmark import new_path, require

EXIT = {'PASS':0,'FAIL':1,'BLOCKED':2,'NOT_RUN':3}
XML_TAG = {'FAIL':'failure','BLOCKED':'error','NOT_RUN':'skipped'}


def outcome(steps):
    statuses = {step['status'] for step in steps}
    for status in ('BLOCKED','FAIL','NOT_RUN'):
        if status in statuses:
            return status
    return 'PASS' if statuses=={'PASS'} else 'BLOCKED'


def clean(value):
    return re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]', '', str(value))


def junit(result):
    steps = result['steps']
    counts = {tag:sum(s['status']==tag for s in steps) for tag in EXIT}
    suite = ET.Element('testsuite',name='godot-quality',tests=str(len(steps)),
                       failures=str(counts['FAIL']),errors=str(counts['BLOCKED']),
                       skipped=str(counts['NOT_RUN']),time=str(round(sum(s.get('seconds',0) for s in steps),3)))
    targets = [key for key in ('scene','csproj') if key in result]
    if targets:
        properties = ET.SubElement(suite,'properties')
        for key in targets:
            ET.SubElement(properties,'property',name=key,value=clean(result[key]))
    for step in steps:
        case = ET.SubElement(suite,'testcase',name=step['name'],classname='godot.'+result['mode'],
                             time=str(step.get('seconds',0)))
        tag = XML_TAG.get(step['status'])
        if tag:
            message = clean(step.get('message',step['status']))
            ET.SubElement(case,tag,message=message[:200]).text = message
        if 'android_run' in step:
            ET.SubElement(case,'system-out').text = json.dumps({'android_run':step['android_run']})
        elif step.get('marker'):
            ET.SubElement(case,'system-out').text = clean(step['marker'])
    ET.indent(suite)
    return ET.tostring(suite,encoding='utf-8',xml_declaration=True)


def encode(data):
    return json.dumps(data,ensure_ascii=True,allow_nan=False,indent=2)+'\n'


def destination(args):
    dest = new_path(args.out)
    workspace = (args.workspace or args.project).resolve()
    require(not dest.is_relative_to(workspace),'Choose an output outside the workspace')
    return dest


def publish(dest, result, baseline):
    dest.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as temp:
        stage = Path(temp)/'report'
        stage.mkdir()
        (stage/'report.json').write_text(encode(result),encoding='utf-8')
        (stage/'junit.xml').write_bytes(junit(result))
        if baseline is not None and result['status']=='PASS':
            (stage/'baseline.json').write_text(encode(baseline),encoding='utf-8')
        new_path(dest)
        stage.rename(dest)
