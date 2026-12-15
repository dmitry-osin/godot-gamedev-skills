"""Regression baseline for one project and one policy. Author: Dmitry Osin."""
from collections import defaultdict
from benchmark import require
from quality_scan import digest, read_json, SOFT

RULES = SOFT | {'hot_paths'}


def identity(scan):
    return {key:scan[key] for key in ('project','game','policy_hash')}


def snapshot(scan):
    require(not scan['blockers'] and not scan['errors'],'Cannot record an incomplete or structurally invalid project')
    data = dict(schema='gd-quality-1',**identity(scan),items=scan['items'])
    return dict(data,checksum=digest(data))


def read_baseline(path,scan):
    data = read_json(path)
    require(data.pop('checksum',None)==digest(data),'Invalid baseline checksum')
    require(data['schema']=='gd-quality-1' and identity(data)==identity(scan),'Baseline project or policy mismatch')
    require(isinstance(data['items'],list),'Invalid item array')
    for item in data['items']:
        require(item['rule'] in RULES and type(item['value']) is int and item['value']>0,'Invalid baseline item')
    return data['items']


def groups(items):
    result = defaultdict(list)
    for item in items:
        result[(item['path'],item['rule'],item['symbol'])].append(item)
    for group in result.values():
        group.sort(key=lambda i:-i['value'])
    return result


def classify(before,after):
    if before is None:
        return 'new'
    if after is None:
        return 'removed'
    if after['value']>before['value']:
        return 'worse'
    if after['value']<before['value']:
        return 'better'
    return 'unchanged'


def differences(old,current):
    a,b = groups(old),groups(current)
    for key in sorted(set(a)|set(b)):
        for i in range(max(len(a[key]),len(b[key]))):
            prior = a[key][i] if i<len(a[key]) else None
            now = b[key][i] if i<len(b[key]) else None
            yield dict(now or prior,change=classify(prior,now),
                       previous=prior['value'] if prior else None)


def evaluate(scan,rules,old):
    gated = set(rules['fail_on_new'])
    if rules['hot_paths']=='fail_on_new':
        gated.add('hot_paths')
    changes = list(differences(old,scan['items']))
    regressions = [item for item in changes if item['change'] in ('new','worse') and item['rule'] in gated]
    counts = {name:sum(item['change']==name for item in changes)
              for name in ('new','worse','unchanged','better','removed')}
    return dict(changes=changes,counts=counts,regressions=regressions)
