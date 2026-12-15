"""Frame and memory summaries. Author: Dmitry Osin."""
import json
import math
from statistics import median
from benchmark import ASSETS, SCENARIOS, require

BUDGETS = json.loads((ASSETS/'budgets.json').read_text(encoding='utf-8'))
BASE = {'frame_ms','process_ms','physics_ms','nodes','objects','orphans','resources','static_bytes'}
RENDER = {'viewport_cpu_ms','viewport_gpu_ms','draw_calls','primitives','render_objects',
          'texture_bytes','video_bytes'}
SHAPE = {'scene','scenario','project','device','label','profile','frames','warmup','probe','managed'}
ENV = {'engine','os','adapter','renderer','driver','display','render','window','viewport',
       'cap','vsync','debug','editor_binary','scale_3d'}


def numeric(value):
    return type(value) in (float,int) and math.isfinite(value) and value >= 0


def columns(data, expected, length):
    require(isinstance(data,dict) and set(data) == expected, 'Missing or unexpected counters')
    for key, values in data.items():
        require(isinstance(values,list) and len(values)==length, 'Bad length: '+key)
        require(all(map(numeric,values)), 'Invalid value: '+key)


def check_options(config):
    require(set(config)==SHAPE and config['probe']=='0.7.0','Unknown probe settings')
    require(config['profile'] in BUDGETS and config['scenario'] in SCENARIOS,'Unknown preset')
    require(type(config['managed']) is bool,'Expected managed flag')
    for key in ('scene','device','label','project'):
        require(isinstance(config[key],str) and config[key].strip(),'Missing '+key)
    for key,low,high in [('frames',30,36000),('warmup',1,10000)]:
        require(type(config[key]) is int and low <= config[key] <= high,'Invalid '+key)


def check_managed(data, enabled, n):
    if not enabled:
        require(data=={},'Unexpected managed data')
        return
    keys = {'allocated_bytes','heap_bytes','gc_gen0'}
    keys.update(k for k in data if k in ('gc_gen1','gc_gen2'))
    columns(data,keys,n+1)
    for name in keys-{'heap_bytes'}:
        values = data[name]
        require(all(a<=b for a,b in zip(values,values[1:])),'Counter reset: '+name)


def check_environment(env):
    require(set(env)==ENV, 'Incomplete environment')
    flags = {'render','debug','editor_binary'}
    for key in flags:
        require(type(env[key]) is bool, 'Invalid '+key)
    for key in ENV-flags-{'cap','vsync','scale_3d'}:
        require(isinstance(env[key],str) and env[key].strip(), 'Missing '+key)
    require(type(env['cap']) is int and env['cap']>=0, 'Invalid frame cap')
    require(type(env['vsync']) is int and env['vsync']>=-1, 'Invalid VSync')
    scale = env['scale_3d']
    require(numeric(scale) and scale>0, 'Invalid rendering scale')
    require(env['render']==(env['display']!='headless'),'Invalid render flag')


def validate(data):
    require(type(data['schema']) is int and data['schema']==1, 'Unknown report schema')
    config, env = data['settings'],data['environment']
    check_options(config)
    check_environment(env)
    n = config['frames']
    columns(data['series'],BASE | (RENDER if env['render'] else set()),n)
    require(min(data['series']['frame_ms'])>0, 'Nonpositive interval')
    check_managed(data['managed'],config['managed'],n)
    expected = [] if config['scenario']=='main' else [[i*n//4,i] for i in range(4)]
    require(data['events']==expected,'Missing action checkpoints')


def percentile(ordered, pct):
    return ordered[math.ceil(pct*len(ordered)/100)-1]


def stats(values):
    seq = sorted(values)
    return dict(median=median(seq),p95=percentile(seq,95),
                p99=percentile(seq,99),peak=seq[-1])


def memory(values):
    return dict(start=values[0],end=values[-1],delta=values[-1]-values[0],peak=max(values))


def summarize_frames(values, budget):
    limit = 1000/budget['fps']
    over = sum(v > limit for v in values)
    spikes = [i for i,v in enumerate(values) if v > budget['spike_ms']]
    pct = over*100/len(values)
    return dict(**stats(values),fps=1000*len(values)/sum(values),budget_ms=limit,
                over_pct=pct,over_count=over,within_budget=pct<=budget['max_over_pct'],
                spikes=len(spikes),first_spike_frames=spikes[:20],
                worst_frame=values.index(max(values)))


def summarize(data):
    validate(data)
    settings = data['settings']
    series = data['series']
    budget = BUDGETS[settings['profile']]
    missing = RENDER-set(series)
    counters = {}
    for key,values in series.items():
        if key=='frame_ms':
            continue
        if key.endswith(('_ms','_bytes')) and not any(values):
            missing.add(key)
            continue
        counters[key] = stats(values) if key.endswith('_ms') else memory(values)
    managed = {k:memory(v) for k,v in data['managed'].items()}
    gc = {k:[i for i,(a,b) in enumerate(zip(v,v[1:])) if b>a][:20]
          for k,v in data['managed'].items() if k.startswith('gc_gen')}
    return dict(frames=summarize_frames(series['frame_ms'],budget),counters=counters,
                unavailable=sorted(missing),managed=managed,gc_frames=gc)
