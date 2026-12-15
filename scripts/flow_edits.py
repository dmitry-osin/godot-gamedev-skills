"""Exact replacements, review artifacts and reversible publication. Author: Dmitry Osin."""
import difflib
import hashlib
import os
from pathlib import Path
import shutil
import tempfile
from benchmark import require
from flow_workspace import MAX_SOURCE, hash_file, plain, save, script, snapshot, verify
from quality_scan import digest, read_json


def edits(response,root,allowed):
    require(set(response)=={'edits'} and isinstance(response['edits'],list),'Expected edits')
    result = {}
    for item in response['edits']:
        require(set(item)=={'path','old','new'},'Invalid edit fields')
        name,old,new = item['path'],item['old'],item['new']
        require(name in allowed and name not in result,'Outside scope or duplicate edit')
        require(isinstance(old,str) and old and isinstance(new,str) and old!=new,'Invalid replacement')
        file = script(root,name)
        text = file.read_bytes().decode('utf-8')
        require(text.find(old)>=0 and text.find(old)==text.rfind(old),'Expected exactly one match')
        data = text.replace(old,new,1).encode('utf-8')
        require(0<len(data)<=MAX_SOURCE and b'\x00' not in data, 'Invalid source')
        result[name] = data
    require(result,'Empty patch')
    return result


def revise(response,root,allowed):
    changes = edits(response,root,allowed)
    for name,data in changes.items():
        script(root,name).write_bytes(data)
    return list(changes)


def diff(name,previous,current):
    a,b = [p.read_bytes().decode('utf-8').splitlines(True) for p in (previous,current)]
    return ''.join(line if line.endswith('\n') else line+'\n\\ No newline at end of file\n'
                   for line in difflib.unified_diff(a,b,'a/'+name,'b/'+name))


def bundle(dest,info,work,report):
    root = verify(info)
    changes,review = {},[]
    for name in info['files']:
        old,new = script(root,name),script(work,name)
        if hash_file(old)==hash_file(new):
            continue
        changes[name] = dict(before=hash_file(old),after=hash_file(new))
        review.append(diff(name,old,new))
        for side,path in [('before',old),('after',new)]:
            copy = dest/side/name
            copy.parent.mkdir(parents=True,exist_ok=True)
            shutil.copyfile(path,copy)
    require(changes,'No net changes')
    patch = dest/'review.diff'
    patch.write_bytes(''.join(review).encode())
    candidate = dict(plan_id=digest(info),changes=changes,source=snapshot(work),report=report.name,
                     evidence=hash_file(report/'report.json'),junit=hash_file(report/'junit.xml'),diff=hash_file(patch))
    save(dest/'ready.json',candidate)
    return digest(candidate)


def validated(dest,info,approval):
    data = read_json(plain(dest/'ready.json'))
    require(digest(data)==approval and data['plan_id']==digest(info),'Wrong candidate or plan')
    require(data['changes'] and set(data['changes'])<=set(info['files']),'Scope changed')
    require(hash_file(plain(dest/'review.diff'))==data['diff'],'Review changed')
    report = plain(dest/data['report']/'report.json')
    require(report.parent.parent==dest and hash_file(report)==data['evidence'],'Report changed')
    require(hash_file(plain(report.with_name('junit.xml')))==data['junit'],'JUnit changed')
    require(read_json(report)['status']=='PASS','Checks failed')
    return data


def replace(path,data):
    with tempfile.NamedTemporaryFile(dir=path.parent,delete=False) as handle:
        temp = Path(handle.name)
        handle.write(data)
    try:
        shutil.copymode(path,temp)
        os.replace(temp,path)
    finally:
        temp.unlink(missing_ok=True)


def replacements(dest,root,data,side,other):
    batch = []
    for name,pair in data['changes'].items():
        target = script(root,name)
        require(hash_file(target)==pair[other],'Target changed')
        before,after = (script(dest/key,name).read_bytes() for key in (other,side))
        require(before==target.read_bytes() and hash_bytes(after)==pair[side],'Backup or candidate changed')
        batch.append((target,before,after))
    return batch


def hash_bytes(data):
    return hashlib.sha256(data).hexdigest()


def commit(batch,root,expected):
    written = []
    try:
        for path,before,after in batch:
            require(path.read_bytes()==before,'Concurrent edit')
            replace(path,after)
            written.append((path,before,after))
        require(snapshot(root)==expected,'Post-write snapshot mismatch')
    except BaseException:
        for path,before,after in reversed(written):
            if path.read_bytes()==after:
                replace(path,before)
        raise


def publish(dest,info,args):
    data = validated(dest,info,args.approve)
    undo = args.mode=='rollback'
    side,other = ('before','after') if undo else ('after','before')
    root = verify(info,revision=data['source'] if undo else info['source'])
    batch = replacements(dest,root,data,side,other)
    if not args.apply:
        return dict(status='PREVIEW',files=list(data['changes']))
    commit(batch,root,info['source'] if undo else data['source'])
    return dict(status='ROLLED_BACK' if undo else 'PUBLISHED',candidate_id=args.approve)
