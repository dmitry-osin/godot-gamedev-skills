"""Compare medians of repeated compatible captures. Author: Dmitry Osin."""
import json
from statistics import median
from benchmark import require
from frame_metrics import summarize, BUDGETS

TRACKED = ('median','p95','p99','fps','spikes','over_pct')


def read_runs(path):
    paths = sorted(path.glob('*.json')) if path.is_dir() else [path]
    require(1 <= len(paths) <= 30,'Expected 1..30 reports')
    return [json.loads(p.read_text(encoding='utf-8-sig')) for p in paths]


def counter_medians(reports):
    values = {}
    for group in ('counters','managed'):
        shared = set.intersection(*(set(report[group]) for report in reports))
        for key in sorted(shared):
            for field in ('p95','peak','delta'):
                if field in reports[0][group][key]:
                    values[key+'.'+field] = median(r[group][key][field] for r in reports)
    return values


def sample_warnings(count,options,env,spans,p95):
    warnings = []
    if count<3 or options['frames']<300:
        warnings.append('short_sample')
    if not env['render']:
        warnings.append('headless_only')
    if options['profile'].startswith('android') != (env['os']=='Android'):
        warnings.append('platform_mismatch')
    if max(spans)-min(spans) > max(1,p95*.20):
        warnings.append('noisy_p95')
    return warnings


def aggregate(runs):
    require(bool(runs),'Empty run set')
    first = runs[0]
    options,env = first['settings'],first['environment']
    for data in runs:
        require(data['settings']==options and data['environment']==env,'Mixed runs in series')
    reports = [summarize(r) for r in runs]
    metrics = {k:median(r['frames'][k] for r in reports) for k in TRACKED}
    spans = [r['frames']['p95'] for r in reports]
    warnings = sample_warnings(len(runs),options,env,spans,metrics['p95'])
    return dict(settings=options,environment=env,runs=len(runs),median_of_runs=metrics,
                p95_range_ms=[min(spans),max(spans)],budget=BUDGETS[options['profile']],
                counters=counter_medians(reports),warnings=warnings,details=reports)


def compare(first, second):
    a,b = aggregate(first),aggregate(second)
    require(a['environment']==b['environment'],'Incompatible devices or render settings')
    require(a['runs']==b['runs'],'Different repeat counts')
    for key in set(a['settings'])-{'label'}:
        require(a['settings'][key]==b['settings'][key],'Different '+key)
    base,new = a['median_of_runs'],b['median_of_runs']
    delta = {key:new[key]-base[key] for key in TRACKED}
    pct = 100*delta['p95']/base['p95']
    budget = a['budget']
    slower = delta['p95'] > budget['noise_ms'] and pct > budget['regression_pct']
    warnings = sorted(set(a['warnings']+b['warnings']))
    uncertain = {'short_sample','noisy_p95','platform_mismatch'}.intersection(warnings)
    verdict = 'regression' if slower else 'no_p95_regression'
    if uncertain:
        verdict = 'inconclusive'
    common = a['counters'].keys() & b['counters'].keys()
    changes = {k:b['counters'][k]-a['counters'][k] for k in sorted(common)}
    return dict(counter_delta=changes,verdict=verdict,warnings=warnings,p95_change_pct=pct,delta=delta,
                scope='rendered' if a['environment']['render'] else 'headless',
                before=a,after=b)
