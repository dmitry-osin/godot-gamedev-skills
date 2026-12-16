"""Run an explicit suite in a disposable copy. Author: Dmitry Osin."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import sys
import time
import uuid
from benchmark import ignored, require
from quality_presets import apply_edits, isolated_editor, preview, records, string_value
from quality_suites import install_probe, plan
from quality_cases import script_path


def process_lines(stream):
    # Only process line endings delimit protocol records. Unicode separators
    # such as U+2028 can be ordinary characters in JSON string values.
    return re.split(r'\r\n?|\n',stream)


def marker_line(step, log):
    if not step.marker:
        return None
    for line in process_lines(log):
        if step.match != 'builtin':
            if (line.startswith(step.marker) if step.match=='prefix' else line==step.marker):
                return line[:250]
        elif step.marker=='orbit_json':
            if orbit_pass(line):
                return line
        elif matches(line,step.marker):
            return line[:250]
    return None


def matches(line,marker):
    if marker.endswith('checks='):
        return cars_marker(line,marker)
    minimum = {'ATLAS PASS ':29, 'WORKSHOP PASS ':46}
    if marker in minimum:
        match = re.fullmatch(re.escape(marker)+r'([1-9][0-9]{0,8})',line)
        return bool(match and int(match[1])>=minimum[marker])
    return line==marker


def cars_marker(line,marker):
    match = re.fullmatch(re.escape(marker)+r'([1-9][0-9]{0,8}) parts=([0-9]{1,9}) locks=([0-9]{1,9})',line)
    if not match:
        return False
    checks,parts,locks = map(int,match.groups())
    if marker=='QUALITY PASS assembly checks=':
        return checks>=1415 and parts==207 and locks==18
    return marker=='QUALITY PASS reload checks=' and checks>=21 and parts==0 and locks==0


def orbit_pass(line):
    if not line.startswith('{'):
        return False
    try:
        data = json.loads(line)
    except ValueError:
        return False
    return isinstance(data,dict) and type(data.get('checks')) is int and data['checks']>=78 and data.get('failures')==[]


ANSI = re.compile(r'\x1b\[[0-9;]*m')
# Consume complete, escaped quotations before testing for a failure token.
# This includes JSON strings. A single quote in a contraction is not an opener.
DIAGNOSTIC = re.compile(
    r'"(?:\\.|[^"\\])*"|(?<!\w)\'(?:\\.|[^\'\\])*\'|\x60(?:\\.|[^\x60\\])*\x60'
    r'|(?P<fail>\bQUALITY FAIL\b)|(?P<engine>SCRIPT ERROR:|ERROR:)'
)


def first_error(stream):
    lines = process_lines(stream)
    for i,line in enumerate(lines):
        text = line.lstrip()
        if text.startswith(('SCRIPT ERROR:', 'ERROR:', 'FAIL ')):
            return text
        if 'QUALITY FAIL' not in line and 'ERROR:' not in line:
            continue
        # A progress message can precede a Godot error with a stack trace.
        trace = i+1 < len(lines) and lines[i+1].lstrip().startswith('at: ')
        for match in DIAGNOSTIC.finditer(line):
            if match['fail'] or (trace and match['engine']):
                return line[match.start():]
    return None


def evaluate(step,code,log,stderr=''):
    log, stderr = ANSI.sub('',log), ANSI.sub('',stderr or '')
    marker = marker_line(step,log)
    error = first_error(log) or first_error(stderr)
    if stderr:
        log += '\n' + stderr
    if step.match != 'builtin' and not error:
        error = next((line for line in process_lines(log) if re.match(r'^\s*FAIL(?:$|\s|:)',line)), None)
    if step.display == 'windowed' and (code or error) and any(token in log.lower() for token in (
            'can\'t open display', 'cannot open display', 'could not open display',
            'unable to open display', 'unable to create display server', 'failed to initialize display server')):
        return dict(name=step.name,status='BLOCKED',exit_code=code,message='Display unavailable',tail=log[-1200:])
    if code or error or (step.marker and not marker):
        detail = error or ('Exit '+str(code) if code else 'Missing success marker')
        status = 'BLOCKED' if step.name in ('editor_scan','import') or code<0 else 'FAIL'
        return dict(name=step.name,status=status,exit_code=code,
                    message=detail,marker=marker,tail=log.strip()[-1200:])
    warnings = [s[:200] for s in process_lines(log) if s.startswith('WARNING:')]
    return dict(name=step.name,status='PASS',exit_code=code,marker=marker,warnings=warnings[:6])


def executable(name):
    found = shutil.which(str(name))
    require(found, 'Required executable not found: '+str(name))
    return str(Path(found).resolve())


def display_available(env):
    if os.name == 'nt':
        import ctypes
        desktop = ctypes.windll.user32.OpenInputDesktop
        desktop.restype = ctypes.c_void_p
        handle = desktop(0, False, 1)
        if handle:
            ctypes.windll.user32.CloseDesktop(ctypes.c_void_p(handle))
        return bool(handle)
    return sys.platform == 'darwin' or bool(env.get('DISPLAY') or env.get('WAYLAND_DISPLAY'))


def process_options(step,args,root,env):
    if step.tool=='dotnet':
        return [executable(args.dotnet)],env
    home = Path(env['XDG_DATA_HOME']).parent
    isolated = dict(env,XDG_CACHE_HOME=str(home/'cache'),XDG_CONFIG_HOME=str(home/'config'),
                    XDG_STATE_HOME=str(home/'state'))
    if os.name=='nt':
        isolated.update(APPDATA=str(home/'data'),LOCALAPPDATA=str(home/'local'))
    if step.display == 'windowed':
        require(display_available(env), 'Display unavailable')
    cmd = [executable(args.engine),'--'+step.display,'--path',str(root)]
    if step.resolution:
        cmd.extend(['--resolution',step.resolution])
    return cmd,isolated


def execute(step,args,root,env):
    start = time.monotonic()
    try:
        cmd,env = process_options(step,args,root,env)
        p = subprocess.run(cmd+list(step.args),cwd=root,env=env,stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE,timeout=args.timeout,text=True,
                           encoding='utf-8',errors='replace',creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        result = evaluate(step,p.returncode,p.stdout.replace(str(root),'<game>'),
                          (p.stderr or '').replace(str(root),'<game>'))
    except subprocess.TimeoutExpired:
        status = 'BLOCKED' if step.match == 'builtin' else 'FAIL'
        result = dict(name=step.name,status=status,message='Timeout')
    except (OSError,ValueError) as exc:
        result = dict(name=step.name,status='BLOCKED',message=str(exc))
    result['seconds'] = round(time.monotonic()-start,3)
    return result


def editor_result(step, args, root, env, temp):
    info = dict(action='blocked', restored=None)
    result = dict(name=step.name)
    try:
        with isolated_editor(root, temp/'workspace', info):
            result = execute(step, args, root, env)
    except (OSError, ValueError) as exc:
        message = str(exc)
        if result.get('message'):
            message = result['message'] + ' | ' + message
        result.update(status='BLOCKED', message=message)
    result['android_run'] = info
    return result


def private_copy(base, names):
    for name in names:
        path = Path(base)/name
        require(not path.is_symlink() and not path.is_junction(), 'Linked path in prepared workspace')
    return ()


def run_case(step,args,root,env,temp):
    if step.match != 'builtin':
        script_path(root,step.args[1])
    if getattr(args, 'suite', None) != 'matrix':
        return execute(step,args,root,env)
    with tempfile.TemporaryDirectory(dir=temp) as folder:
        home = Path(folder)
        workspace = temp/'workspace'
        shutil.copytree(workspace,home/'workspace',ignore=private_copy)
        project = home/'workspace'/root.relative_to(workspace)
        isolate(project,None)
        return execute(step,args,project,dict(env,XDG_DATA_HOME=str(home/'data')))


def perform(args, root, steps, temp):
    env = dict(os.environ,GODOT_MCP_RUNTIME='0',XDG_DATA_HOME=str(temp/'data'),
               DOTNET_CLI_TELEMETRY_OPTOUT='1',DOTNET_NOLOGO='1')
    env.pop('DEEPSEEK_API_KEY',None)
    results = []
    for step in steps:
        if results and results[-1]['status']!='PASS':
            results.append(dict(name=step.name,status='NOT_RUN',message='Earlier step failed'))
            continue
        # Builds, import plugins and earlier scenes can regenerate settings.
        if step.tool=='godot':
            try:
                require(root.resolve()==root and root.is_relative_to(temp/'workspace'),
                        'Expected a disposable project')
                enable_diagnostics(root)
            except (OSError,ValueError) as exc:
                results.append(dict(name=step.name,status='BLOCKED',message=str(exc)))
                continue
        if args.isolate_android_run and step.name in ('import', 'editor_scan'):
            results.append(editor_result(step, args, root, env, temp))
        elif step.name=='boot' or step.match!='builtin':
            try:
                results.append(run_case(step,args,root,env,temp))
            except (OSError,ValueError) as exc:
                results.append(dict(name=step.name,status='BLOCKED',message=str(exc)))
        else:
            results.append(execute(step,args,root,env))
    return results


def diagnostic_config(text):
    """Expose engine errors without changing other settings or embedded strings."""
    patches = []
    for record in records(text):
        if record.key is None:
            continue
        key = record.section+'/'+record.key if record.section else record.key
        setting = key.partition('.')[0]
        if setting == 'application/config/project_settings_override':
            require(record.raw in ('""','"res://override.cfg"'), 'Custom project override may suppress stderr')
        if setting == 'application/run/disable_stderr':
            require(record.raw in ('true','false'), 'Expected a boolean for disable_stderr')
            if record.raw == 'true':
                patches.append((record.value_start,record.end,"false"))
    return apply_edits(text,patches)


def write_settings(path, original, updated):
    """Preserve the UTF-8 BOM and literal line breaks in untouched records."""
    encoding = 'utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'
    payload = updated.encode(encoding)
    path.write_bytes(payload)
    require(path.read_bytes()==payload,'Could not verify settings in '+path.name)


def enable_diagnostics(root):
    for name in ('project.godot','override.cfg'):
        path = root/name
        require(not path.is_symlink() and not getattr(path,'is_junction',lambda:False)(),
                'Linked diagnostics settings: '+name)
        if not path.exists():
            continue
        require(path.is_file() and path.stat().st_nlink==1,'Expected private settings: '+name)
        data = path.read_bytes()
        # Decode every key before comparison. A setting can contain spaces
        # or escaped letters and need not occur verbatim in the source.
        try:
            text = data.decode('utf-8-sig')
            updated = diagnostic_config(text)
        except ValueError as exc:
            raise ValueError(f'Cannot ensure stderr in {name}: {exc}') from exc
        if updated != text:
            write_settings(path,data,updated)


def runtime_targets(steps):
    """Report the actual arguments, including an auto-selected project."""
    targets = {}
    for step in steps:
        if step.name=='project_scene':
            targets['scene'] = step.args[0]
        elif step.name=='build':
            targets['csproj'] = step.args[1]
    return targets


def toolkit_autoload(entry):
    """Only detach the known toolkit singleton, never a project script with the same name."""
    if entry.section!='autoload' or entry.key!='MCPRuntimeServer':
        return False
    try:
        path = string_value(entry.raw)
    except ValueError:
        # Leave unrecognised values for Godot to interpret and diagnose.
        return False
    return path=='*res://addons/godot_mcp_toolkit/runtime/mcp_runtime_server.gd'


def isolate(root, suite):
    """Give the disposable project its own profile without editing other records."""
    path = root/'project.godot'
    require(path.is_file() and not path.is_symlink() and path.stat().st_nlink==1,
            'Expected private project.godot')
    # Text mode turns a CR inside a value or a comment into a line feed.
    data = path.read_bytes()
    text = data.decode('utf-8-sig')
    edits = []
    application = None
    profile = {'config/name','config/use_custom_user_dir','config/custom_user_dir_name'}
    plugin = 'PackedStringArray("res://addons/godot_mcp_toolkit/plugin.cfg")'
    for entry in records(text):
        if entry.key is None:
            if entry.section=='application' and application is None:
                application = entry.end
        elif (entry.section=='application' and entry.key in profile) or toolkit_autoload(entry):
            edits.append((entry.start,entry.end,entry.comment))
        elif entry.section=='editor_plugins' and entry.key=='enabled' and entry.raw==plugin:
            edits.append((entry.value_start,entry.end,'PackedStringArray()'))
    require(application is not None, 'Missing application section')
    eol = '\r\n' if text.startswith('\r\n',application) else '\n'
    settings = eol.join(('',f'config/name="Quality-{uuid.uuid4().hex}"','config/use_custom_user_dir=false',''))
    edits.append((application,application,settings))
    write_settings(path,data,apply_edits(text,edits))
    install_probe(root,suite)


def run(args, report=None):
    project = args.project.resolve(strict=True)
    workspace = (args.workspace or project).resolve(strict=True)
    relative = project.relative_to(workspace)
    require(workspace!=Path(workspace.anchor),'Select a project workspace')
    require(1<=args.timeout<=1800,'Use a timeout from 1 to 1800 seconds')
    steps = plan(project,args.suite,args.scene,args.csproj,getattr(args,'cases',None))
    if report is not None:
        report.update(runtime_targets(steps))
    if not args.apply:
        rows = [dict(name=s.name,status='NOT_RUN',message='Preview',tool=s.tool,args=s.args) for s in steps]
        if args.isolate_android_run:
            editor = next(row for row in rows if row['name'] in ('import', 'editor_scan'))
            editor['android_run'] = preview(project)
        return rows
    with tempfile.TemporaryDirectory(prefix='gd-check-') as name:
        temp = Path(name).resolve()
        require(not temp.is_relative_to(workspace),'Temporary folder is inside source')
        shutil.copytree(workspace,temp/'workspace',ignore=ignored)
        root = temp/'workspace'/relative
        isolate(root,'boot' if any(s.name=='boot' for s in steps) else args.suite)
        return perform(args,root,steps,temp)
