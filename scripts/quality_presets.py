"""Temporarily detach runnable Android presets in the disposable editor project."""
from contextlib import contextmanager
import hashlib
import json
import re
from benchmark import require

# Skip quoted strings (including multiline Windows export scripts) and comments.
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[;#][^\n]*|["\n{}\[\]()]', re.S)
CLOSE = {'[': ']', '{': '}', '(': ')'}
SECTION = re.compile(r'\[([^\]\n]+)\]')
PRESET = re.compile(r'preset\.[0-9]+')
INVALID = 'Ambiguous export_presets.cfg'


def records(text):
    # Newlines inside a Variant (e.g. customized_files) are not field boundaries.
    stack = []
    start = 0
    for match in TOKEN.finditer(text + '\n'):
        token = match[0]
        require(token != '"', INVALID)
        if token in CLOSE:
            stack.append(CLOSE[token])
        elif token in '])}':
            require(stack and stack.pop() == token, INVALID)
        if stack or token[0] not in '\n;#':
            continue
        line = text[start:match.start()]
        if line.strip():
            yield start + len(line) - len(line.lstrip()), line.strip()
        start = match.end()
    require(not stack, INVALID)


def string_value(raw):
    try:
        value = json.loads(raw)
    except ValueError:
        raise ValueError(INVALID) from None
    require(isinstance(value, str), INVALID)
    return value


def fields(text):
    sections = {}
    section = None
    for offset, body in records(text):
        header = SECTION.fullmatch(body)
        if header:
            section = header[1].strip()
            require(section not in sections, INVALID)
            sections[section] = {}
        elif body.startswith('[preset.') or body.startswith('[runnable_presets'):
            raise ValueError(INVALID)
        elif section == 'runnable_presets':
            read_field(sections[section], offset, body, {'Android'})
        elif section and PRESET.fullmatch(section):
            read_field(sections[section], offset, body, {'platform', 'name', 'runnable'})
    return sections


def read_field(dest, offset, body, wanted):
    key, sep, raw = body.partition('=')
    key = key.strip()
    if key.startswith('"'):
        key = string_value(key)
    if key not in wanted:
        return
    require(sep and raw.strip() and key not in dest, INVALID)
    dest[key] = (raw.strip(), offset, offset + len(body))


def android_edits(sections):
    binding = sections.get('runnable_presets', {}).get('Android')
    target = string_value(binding[0]) if binding else None
    names = set()
    for section, props in sections.items():
        if not PRESET.fullmatch(section):
            continue
        require('platform' in props, INVALID)
        if string_value(props['platform'][0]) != 'Android':
            continue
        require('name' in props, INVALID)
        name = string_value(props['name'][0])
        require(name and name not in names, INVALID)
        names.add(name)
        if name == target:
            yield binding[1], binding[2], ''
        if 'runnable' in props:
            raw, _, end = props['runnable']
            require(raw in ('true', 'false'), INVALID)
            if raw == 'true':
                yield end - len(raw), end, 'false'


def detached(original):
    text = original.decode('utf-8')
    start = int(text.startswith('\ufeff'))
    body = text[start:]
    parts = [text[:start]]
    cursor = 0
    for left, right, value in sorted(android_edits(fields(body))):
        parts.extend((body[cursor:left], value))
        cursor = right
    parts.append(body[cursor:])
    return ''.join(parts).encode('utf-8')


def read_preset(path):
    require(not path.is_symlink(), 'Linked export preset')
    if not path.exists():
        return None
    require(path.is_file() and path.stat().st_nlink == 1, 'Expected a private export preset')
    return path.read_bytes()


def preview(root):
    before = read_preset(root/'export_presets.cfg')
    active = before is not None and detached(before) != before
    return dict(action='planned' if active else 'unchanged', restored=None)


def restore(path, before, info):
    path.write_bytes(before)
    info['restored'] = read_preset(path) == before
    require(info['restored'], 'Export preset restoration failed')


def checked_read(path):
    require(path.parent.resolve() == path.parent, 'Project directory changed during import')
    return read_preset(path)


def verify_unchanged(path, before, info):
    try:
        require(checked_read(path) == before, 'Export preset changed during editor preparation')
    except (OSError, ValueError):
        info.update(action='blocked')
        raise


@contextmanager
def isolated_editor(root, workspace, info):
    require(root.resolve() == root and root.is_relative_to(workspace), 'Expected a disposable project')
    path = root/'export_presets.cfg'
    before = read_preset(path)
    after = detached(before) if before is not None else None
    if after == before:
        info.update(action='unchanged')
        try:
            yield
        finally:
            verify_unchanged(path, before, info)
        return
    info.update(action='detached', restored=False, sha256=hashlib.sha256(before).hexdigest())
    prepared = False
    primary = None
    try:
        path.write_bytes(after)
        require(checked_read(path) == after, 'Could not isolate Android preset')
        prepared = True
        yield
    except (OSError, ValueError) as exc:
        primary = exc
        raise
    finally:
        try:
            current = checked_read(path)
            restore(path, before, info)
            if prepared:
                require(current == after, 'Export preset changed during editor preparation')
        except (OSError, ValueError) as rollback:
            if primary is not None:
                raise ValueError(f'{primary} | restoration: {rollback}') from primary
            raise
