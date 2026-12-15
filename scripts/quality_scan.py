"""Combine existing code metrics and strict structural checks. Author: Dmitry Osin."""
import hashlib
import json
from pathlib import Path
import re
from benchmark import require, read_config
from inspect_architecture import report, DEFAULT
from hot_paths import inspect
from quality_links import check_links

DEFAULT_POLICY = Path(__file__).resolve().parents[1]/'assets/quality/policy.json'
SOFT = {*DEFAULT.keys()-{'size','flags'},'flags_review','responsibilities_review','subscription_review'}
HARD = {'layer','engine_or_io'}


def unique(pairs):
    result = {}
    for key,value in pairs:
        require(key not in result,'Duplicate JSON key '+key)
        result[key] = value
    return result


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)


def digest(value):
    src = json.dumps(value,sort_keys=True,allow_nan=False,separators=(',',':'))
    return hashlib.sha256(src.encode()).hexdigest()


def policy(path):
    data = read_json(path or DEFAULT_POLICY)
    require(set(data)=={'schema','thresholds','forbidden_edges','fail_on_new','hot_paths'},'Unknown policy format')
    require(type(data['schema']) is int and data['schema']==1 and data['hot_paths'] in ('review','fail_on_new'),'Bad policy version or hot_paths')
    limits = data['thresholds']
    require(set(limits)==set(DEFAULT),'Required metrics missing')
    require(all(type(n) is int and n>=0 for n in limits.values()),'Invalid thresholds')
    gates = data['fail_on_new']
    require(isinstance(gates,list) and set(gates)<=SOFT,'Unknown gate')
    require(isinstance(data['forbidden_edges'],list),'Expected edge array')
    for edge in data['forbidden_edges']:
        require(isinstance(edge,dict) and set(edge)=={'from','to'} and all(isinstance(s,str) and s.strip() for s in edge.values()),'Bad edge')
    return data


def metric_items(file, limits):
    for method in file['methods']:
        for metric in ('cyclomatic','cognitive','lines'):
            if method[metric]>limits[metric]:
                yield metric,method['name'],method['line'],method[metric]
    if file['boolean_declarations']>limits['flags']:
        yield 'flags_review','file',1,file['boolean_declarations']
    if file['lines']>limits['size'] and len(file['methods'])>=10:
        yield 'responsibilities_review','file',1,file['lines']


def findings(arch,hot):
    for file in arch['files']:
        for rule,symbol,line,value in metric_items(file,arch['thresholds']):
            yield dict(path=file['path'],rule=rule,line=line,symbol=symbol,value=value)
    for item in arch['findings']:
        if item['rule']=='subscription_review':
            yield dict(path=item['path'],rule=item['rule'],line=item['line'],symbol=item['detail'],value=1)
    for item in hot['findings']:
        slot = 'loop' if item['in_loop'] else 'body'
        yield dict(path=item['path'],rule='hot_paths',line=item['line'],value=1,
                   symbol='/'.join([item['method'],slot,item['rule'],item['operation']]))


def scan(root, project_id, rules):
    config = read_config(root)
    require(project_id.strip(),'Specify a non-empty project ID')
    require(not (root/'gd_quality').exists(),'Remove the previous test harness from the input')
    arch = report(root,rules['thresholds'])
    hot = inspect(root)
    errors = arch['errors'] + [e for e in hot['errors'] if e not in arch['errors']]
    notes = []
    hard = [f for f in arch['findings'] if f['rule'] in HARD]
    hard.extend(check_links(root,arch['files'],rules['forbidden_edges'],errors,notes))
    soft = list(findings(arch,hot))
    name = re.search(r'^\s*config/name\s*=\s*"([^"]+)"',config,re.M)
    return dict(project=project_id,game=name[1] if name else '',policy_hash=digest(rules),
                files=len(arch['files']),methods=sum(len(f['methods']) for f in arch['files']),
                autoload=arch['autoload'],excluded=arch['excluded'],errors=errors,
                blockers=hard,review=notes,items=soft)
