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


def finish_decisions(result):
    by_name = {s['name']:s for s in result['steps']}
    if result.get('suite') and 'decisions' not in result and 'input' in by_name:
        result['decisions'] = [dict(tool='quality',suite=result['suite'],
                                    decision='blocked',reason=by_name['input']['message'])]
        return
    for row in result.get('decisions', []):
        if 'case' not in row:
            continue
        step = by_name.get(row['case'])
        if not step:
            row.update(decision='blocked',reason='Preparation incomplete')
        elif step['status'] in ('BLOCKED','NOT_RUN'):
            status = 'blocked' if step['status']=='BLOCKED' else 'skipped'
            row.update(decision=status,reason=step.get('message','Unavailable'))


def decisions(args):
    targets = args.cases or []
    rows = []
    for step in targets:
        row = dict(tool='quality', suite='boot' if step.name=='boot' else 'script',
                   case=step.name, decision='used', reason='Explicit selection', display=step.display)
        if step.match != 'builtin':
            row.update(script=step.args[1], resolution=step.resolution, match=step.match,
                       expected=step.marker, args=list(step.args[3:]))
        rows.append(row)
    if not rows:
        first = {'scene':'project_scene','cars':'assembly'}.get(args.suite,args.suite)
        rows.append(dict(tool='quality',suite=args.suite,case=first,decision='used',reason='Explicit selection'))
    names = {row['suite'] for row in rows} | {args.suite}
    for note in args.skip:
        name, _, reason = note.partition('=')
        require(re.fullmatch(r'[a-z][a-z0-9_-]{0,62}', name) and name not in names and reason.strip(),
                'Expected a unique unselected TOOL=REASON')
        names.add(name)
        rows.append(dict(tool=name, decision='skipped', reason=reason))
    return rows


def junit(result):
    steps = result['steps']
    counts = {tag:sum(s['status']==tag for s in steps) for tag in EXIT}
    suite = ET.Element('testsuite',name='godot-quality',tests=str(len(steps)),
                       failures=str(counts['FAIL']),errors=str(counts['BLOCKED']),
                       skipped=str(counts['NOT_RUN']),time=str(round(sum(s.get('seconds',0) for s in steps),3)))
    targets = [key for key in ('scene','csproj') if key in result]
    if targets or result.get('decisions'):
        properties = ET.SubElement(suite,'properties')
        for index,row in enumerate(result.get('decisions',[])):
            ET.SubElement(properties,'property',name=f'decision.{index}',value=json.dumps(row))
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
