"""Pack discovery. Metadata never authorizes a download or a license. Dmitry Osin."""
import json
import re
import tempfile
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request

BUNDLE = json.loads((Path(__file__).resolve().parents[1]/'assets/catalog.json').read_bytes())
PAGES = {'kenney': 'https://kenney.nl/assets',
         'quaternius': 'https://quaternius.com/',
         'kenney-kits': 'https://api.github.com/users/KenneyNL/repos?per_page=100'}
WORDS = {
    'car': 'машина машины машин машинки авто автомобиль автомобили cars',
    'truck': 'грузовик грузовики', 'ui': 'интерфейс', 'button': 'кнопка кнопки',
    'checkbox': 'чекбокс флажок', 'sound': 'звуки звук аудио', 'menu': 'меню',
    'tree': 'дерево деревья', 'forest': 'лес', 'nature': 'природа',
    'animal': 'животные животное', 'character': 'герой персонаж персонажи',
    'racing': 'гонка гонки', 'city': 'город', 'furniture': 'мебель',
    'vehicle': 'транспорт', 'space': 'космос', 'animated': 'анимация анимированный',
    'pixel': 'пиксельный пиксельные', 'low-poly': 'низкополигональный низкополигональные lowpoly',
    'platformer': 'платформер', 'road': 'дорога дороги', 'building': 'здание здания',
    'fantasy': 'фэнтези', 'food': 'еда', 'texture': 'текстуры текстура', 'house': 'дом дома'
}
ALIASES = {word: key for key, words in WORDS.items() for word in words.split()}


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read_url(url, limit=4_000_000):
    request = Request(url, headers={'User-Agent':'GodotGameDev/0.9.3'})
    with build_opener(NoRedirect).open(request, timeout=15) as result:
        body = result.read(limit + 1)
    if not body or len(body) > limit:
        raise ValueError('Empty response or size limit exceeded')
    return body


def page_for(key):
    if not re.fullmatch(r'(kenney|quaternius):[a-z0-9][a-z0-9-]{0,89}', key):
        raise ValueError('Expected provider:slug')
    source, slug = key.split(':')
    if source == 'quaternius':
        return 'https://quaternius.com/packs/' + slug + '.html'
    if slug.startswith('starter-kit-'):
        title = slug.title().replace('Fps', 'FPS')
        return 'https://github.com/KenneyNL/' + title
    return 'https://kenney.nl/assets/' + slug


def pack(key, title, kind='unknown', style='unknown', tags=''):
    return dict(id=key, title=' '.join(title.split())[:120], kind=kind, style=style,
                tags=tags, page=page_for(key), license='check-required')


class Links(HTMLParser):
    def __init__(self):
        super().__init__()
        self.links = []
        self.pending = None
        self.titles = {}
        self.categories = {}
        self.asset = None

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == 'a' and values.get('href'):
            self.pending = values['href']
            self.links.append(self.pending)
            self.track_category(self.pending)
        if self.pending and 'PackText' in (values.get('class') or '').split():
            self.titles[self.pending] = ''

    def track_category(self, link):
        if '/assets/category:' in link and self.asset:
            kind = link.split('category:')[-1].lower()
            self.categories.setdefault(self.asset, set()).add(kind)
        elif re.search('/assets/[a-z0-9-]+$', link):
            self.asset = link

    def handle_data(self, text):
        if self.pending in self.titles and text.strip() and not self.titles[self.pending]:
            self.titles[self.pending] = text.strip()


def html_rows(provider, body):
    parser = Links()
    parser.feed(body.decode('utf-8'))
    base = PAGES[provider]
    pattern = r'/packs/([a-z0-9-]+)\.html' if provider == 'quaternius' else r'/assets/([a-z0-9-]+)/?'
    for link in dict.fromkeys(parser.links):
        parsed = urlsplit(urljoin(base, link))
        match = re.fullmatch(pattern, parsed.path, re.I)
        if not match or parsed.netloc != urlsplit(base).netloc:
            continue
        slug = match[1].lower()
        title = parser.titles.get(link) or slug.replace('-', ' ').title()
        kind = ' '.join(sorted(parser.categories.get(link, [])))
        yield pack(provider + ':' + slug, title, '3d' if provider == 'quaternius' else kind or 'unknown')


def github_rows(body):
    for item in json.loads(body):
        name = item['name']
        if re.fullmatch('Starter-Kit-[A-Za-z0-9-]+', name):
            yield pack('kenney:' + name.lower(), name.replace('-', ' '))


def retrieve(source, pages):
    if source == 'kenney-kits':
        return list(github_rows(read_url(PAGES[source])))
    rows = []
    for index in range(1, (pages if source == 'kenney' else 1) + 1):
        suffix = '' if index == 1 else '/page:' + str(index)
        current = list(html_rows(source, read_url(PAGES[source] + suffix)))
        if not current:
            raise ValueError('Unrecognized page ' + str(index))
        rows.extend(current)
    return rows


def save_index(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        handle.write(json.dumps(rows, ensure_ascii=False).encode())
    try:
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


def previous(path):
    if not path.is_file():
        return []
    records = json.loads(path.read_bytes())
    if not all(isinstance(r['kind'], str) and isinstance(r['title'], str) for r in records):
        raise ValueError('Malformed metadata')
    return [pack(r['id'], r['title'], r['kind']) for r in records]


def update(source, path, args):
    error = ''
    try:
        if args.online:
            rows = retrieve(source, args.pages)
            if not rows:
                raise ValueError('No recognizable entries')
            if args.apply:
                save_index(path, rows)
            return rows, {'status':'live', 'count':len(rows)}
    except (OSError, ValueError, KeyError, TypeError) as exc:
        error = str(exc)[:160]
    try:
        rows = previous(path)
    except (ValueError, KeyError, TypeError, OSError, AttributeError):
        rows, error = [], error + ' Invalid cached index'
    return rows, dict(status='cached' if rows else 'unavailable', count=len(rows), error=error)


def score(row, query):
    title = row['title'].casefold()
    text = ' '.join([title, row['tags'], row['kind'], row['style'], row['id']]).casefold()
    words = set(re.findall(r'[\w-]+', text) + text.replace('-', ' ').split())
    tokens = [ALIASES.get(w, w) for w in query.casefold().split()]
    if not all(t in words or t+'s' in words for t in tokens):
        return -1
    return sum(3 if t in title else 1 for t in tokens)


def catalog(args):
    rows = {}
    diagnostics = {}
    sources = [k for k in PAGES if args.provider in ('all', k.split('-')[0])]
    for name in sources:
        path = args.cache/'indexes'/(name + '.json')
        if not path.resolve().is_relative_to(args.cache):
            raise ValueError('Linked index outside cache')
        items, diagnostics[name] = update(name, path, args)
        for r in items:
            rows[r['id']] = dict(r, via=diagnostics[name]['status'])
    merge_bundled(rows,args.provider)
    return rows, diagnostics


def merge_bundled(rows,provider):
    for key, title, kind in BUNDLE.get('index', []):
        if provider in ('all', key.split(':')[0]):
            if key not in rows:
                rows[key] = dict(pack(key, title, kind), via='bundled')
            elif rows[key]['kind'] == 'unknown':
                rows[key]['kind'] = kind
    for item in BUNDLE['packs']:
        if provider in ('all', item[0].split(':')[0]):
            rows[item[0]] = dict(pack(*item), via=rows.get(item[0], {}).get('via','bundled'))


def matches_filters(row,args):
    if 'ui' in row['title'].casefold().split() and 'ui' not in row['kind'].split():
        row['kind'] += ' ui'
    if 'pixel' in row['kind'].split() or 'pixel' in row['title'].casefold().split():
        row['style'] = 'pixel'
    if args.kind != 'any' and args.kind not in row['kind'].split():
        return False
    return args.style == 'any' or args.style == row['style']


def search(args):
    rows, diagnostics = catalog(args)
    hits = []
    for row in rows.values():
        if not matches_filters(row,args):
            continue
        rank = score(row, args.query)
        if rank >= 0:
            hits.append(dict(row, score=rank, download=BUNDLE['downloads'].get(row['id'],{}).get('channel','manual')))
    hits.sort(key=lambda hit: (-hit['score'], hit['id']))
    return dict(sources=diagnostics, indexed=len(rows), total=len(hits), results=hits[:args.limit])
