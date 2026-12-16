"""Temporarily detach runnable Android presets in the disposable editor project."""
from contextlib import contextmanager
from dataclasses import dataclass
import hashlib
import json
import re
from benchmark import require

# ConfigFile separates records by the end of a Variant, not a physical line.
# Keep offsets into the original text so untouched fields stay byte-identical.
SPACE = ''.join(map(chr, range(1,33)))
BARE_KEY = str.maketrans('', '', SPACE)
GAP = re.compile(r'(?:[\x01-\x20]|;[^\n]*(?:\n|\Z))*')
STRING = re.compile(r'"(?:\\.|[^"\\])*"', re.S)
TOKEN = re.compile(r'"(?:\\.|[^"\\])*"|[;#][^\n]*|["{}\[\]()]', re.S)
# Godot 4.8 consumes e/E and its optional sign even without exponent
# digits. In x=1eAndroid="Mobile", the next key is Android.
NUMBER = re.compile(r'-?[0-9]+(?:\.[0-9]*)?(?:[eE][+-]?[0-9]*)?')
IDENTIFIER = re.compile(r'-?[a-zA-Z_][a-zA-Z_0-9]*')
CLOSE = {'[': ']', '{': '}', '(': ')'}
PRESET = re.compile(r'preset\.[0-9]+')
INVALID = 'Ambiguous ConfigFile record'


@dataclass(frozen=True)
class Record:
    section: str
    key: str | None  # None marks a section header.
    start: int
    end: int
    raw: str = ''
    comment: str = ''

    @property
    def value_start(self):
        return self.end - len(self.raw)


def quoted_end(text, start):
    match = STRING.match(text,start)
    require(match is not None, INVALID)
    return match.end()


def group_end(text, start):
    """Skip a balanced container without interpreting its nested Variants."""
    stack = [CLOSE[text[start]]]
    for match in TOKEN.finditer(text,start+1):
        token = match[0]
        require(token != '"', INVALID)
        if token in CLOSE:
            stack.append(CLOSE[token])
        elif token in '])}':
            require(stack.pop()==token, INVALID)
            if not stack:
                return match.end()
    raise ValueError(INVALID)


def value_end(text, start):
    require(start < len(text), INVALID)
    if text[start]=='"' or text.startswith('&"',start):
        return quoted_end(text,start+int(text[start]=='&'))
    if text[start] in '[{':
        return group_end(text,start)
    number = NUMBER.match(text,start)
    if number:
        return number.end()
    name = IDENTIFIER.match(text,start)
    require(name is not None, INVALID)
    if name[0] in ('true','false','null','nil','inf','-inf','nan'):
        return name.end()
    pos = GAP.match(text,name.end()).end()
    if name[0] in ('Array','Dictionary') and text.startswith('[',pos):
        pos = GAP.match(text,group_end(text,pos)).end()
    require(text.startswith('(',pos), INVALID)
    return group_end(text,pos)


def field_key(text, start):
    if text[start]=='"':
        end = quoted_end(text,start)
        key = string_value(text[start:end])
        pos = GAP.match(text,end).end()
        require(text.startswith('=',pos) and ';' not in text[end:pos], INVALID)
    else:
        pos = text.find('=',start)
        # records() handles '[' at the start of a record. In a bare key
        # brackets are ordinary characters, including an initial ']'.
        require(pos!=-1, INVALID)
        bare = text[start:pos]
        require('"' not in bare and ';' not in bare, INVALID)
        key = bare.translate(BARE_KEY)
    require(key, INVALID)
    return key,pos+1


def records(text):
    """Yield section headers and complete assignments for both consumers."""
    require('\x00' not in text, INVALID)
    pos = 0
    section = ''
    while True:
        start = GAP.match(text,pos).end()
        if start==len(text):
            return
        if text[start]=='[':
            close = text.find(']',start+1)
            require(close!=-1, INVALID)
            # ConfigFile decodes the bytes inside [] before trimming spaces.
            # Ignore one leading UTF-8 BOM only when comparing section names.
            section = text[start+1:close].removeprefix('\ufeff').strip(SPACE)
            pos = close+1
            yield Record(section,None,start,pos)
            continue
        # A leading # can be part of a key. Allow trailing annotation at EOF.
        if text[start]=='#' and text.find('=',start)==-1:
            return
        key,after_key = field_key(text,start)
        value = GAP.match(text,after_key).end()
        pos = value_end(text,value)
        gap = text[after_key:value]
        yield Record(section,key,start,pos,text[value:pos],gap if ';' in gap else '')


def unicode_escape(match):
    # ConfigFile accepts six-digit \U escapes in addition to JSON's \u.
    # A pair of escaped backslashes represents a literal backslash.
    if match[1] is None:
        return match[0]
    return json.dumps(chr(int(match[1],16)))[1:-1]


def string_value(raw):
    # ConfigFile emits &"..." for StringName and literal tabs/newlines in strings.
    if raw.startswith('&"'):
        raw = raw[1:]
    require(raw.startswith('"'), INVALID)
    try:
        # ConfigFile.load unescapes a byte stream, then decodes it as UTF-8.
        # Latin-1 maps each byte to one character while JSON handles escapes.
        # Thus literal é and \u00c3\u00a9 produce the same two bytes.
        raw = raw.encode('utf-8').decode('latin-1')
        raw = re.sub(r'\\\\|\\U([a-fA-F0-9]{6})', unicode_escape, raw)
        value = json.loads(raw, strict=False)
        require(isinstance(value, str) and '\x00' not in value, INVALID)
        return value.encode('latin-1').decode('utf-8-sig')
    except ValueError:
        # Do not guess when Godot would substitute invalid bytes or code points.
        raise ValueError(INVALID) from None



def fields(text):
    sections = {}
    for record in records(text):
        section,key = record.section,record.key
        if key is None:
            require(section not in sections, INVALID)
            sections[section] = {}
        elif ((section=='runnable_presets' and key=='Android') or
              (PRESET.fullmatch(section) and key in ('platform','name','runnable'))):
            require(key not in sections[section], INVALID)
            sections[section][key] = record
    return sections


def android_edits(sections):
    binding = sections.get('runnable_presets', {}).get('Android')
    target = string_value(binding.raw) if binding else None
    names = set()
    for section, props in sections.items():
        if not PRESET.fullmatch(section):
            continue
        require('platform' in props, INVALID)
        if string_value(props['platform'].raw) != 'Android':
            continue
        require('name' in props, INVALID)
        name = string_value(props['name'].raw)
        require(name and name not in names, INVALID)
        names.add(name)
        if name == target:
            yield binding.start, binding.end, binding.comment
        if 'runnable' in props:
            flag = props['runnable']
            require(flag.raw in ('true','false'), INVALID)
            if flag.raw == 'true':
                yield flag.value_start, flag.end, 'false'


def apply_edits(text, edits):
    """Preserve the boundary between two Variants when deleting a record."""
    parts = []
    cursor = 0
    for left,right,value in sorted(edits):
        require(cursor<=left<=right<=len(text), INVALID)
        parts.append(text[cursor:left])
        if (not value and left and right<len(text)
                and text[left-1] not in SPACE+'"])}' and text[right] not in SPACE+'[;'):
            # Other=1Android="Mobile"2a=42 would otherwise become Other=12a=42.
            value = ' '
        parts.append(value)
        cursor = right
    parts.append(text[cursor:])
    return ''.join(parts)


def detached(original):
    text = original.decode('utf-8')
    start = int(text.startswith('\ufeff'))
    body = text[start:]
    return (text[:start]+apply_edits(body,android_edits(fields(body)))).encode('utf-8')


def read_preset(path):
    require(not path.is_symlink(), 'Linked export preset')
    if not path.exists():
        return None
    require(path.is_file() and path.stat().st_nlink == 1, 'Expected a private export preset')
    return path.read_bytes()


def active_preset(root):
    before = read_preset(root/'export_presets.cfg')
    return before if before is not None and detached(before) != before else None


def preview(root):
    return dict(action='planned' if active_preset(root) is not None else 'unchanged', restored=None)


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
