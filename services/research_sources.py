"""Source admission, restricted discovery and bounded document reading."""
from html.parser import HTMLParser
from io import BytesIO
from urllib.parse import quote, unquote, urlencode, urljoin, urlsplit, urlunsplit
from xml.etree import ElementTree
import ipaddress
import json
import re
import ssl
import unicodedata

import yaml
from pypdf import PdfReader
from services.model_api import PinnedHTTPS, public_addresses


class Rejected(ValueError):
    """The address must never appear in a report or be fetched."""


def compact(value):
    return ' '.join(str(value).split())


def canonical(url):
    try:
        p = urlsplit(str(url).strip())
        host = (p.hostname or '').encode('idna').decode('ascii').lower().rstrip('.')
        port = p.port
    except (ValueError, UnicodeError) as exc:
        raise Rejected('Допуск не подтверждён') from exc
    path = unquote(p.path or '/')
    if (p.scheme.lower() != 'https' or not host or p.username or p.password or port not in (None, 443)
        or not re.fullmatch(r'[a-z0-9.-]+', host) or '..' in host or '\\' in path
        or any(x in ('.', '..') for x in path.split('/')) or '%' in path
        or re.search(r'[\x00-\x20\x7f]', str(url))):
        raise Rejected('Допуск не подтверждён')
    try:
        ipaddress.ip_address(host)
        raise Rejected('Допуск не подтверждён')
    except ValueError as exc:
        if isinstance(exc, Rejected):
            raise
    return urlunsplit(('https', host, quote(path, safe='/:@-._~!$&()*+,;='), p.query, ''))


def domain_matches(host, domain):
    domain = str(domain).lower().strip().rstrip('.')
    return bool(domain and (host == domain or host.endswith('.' + domain)))


def org_name(name):
    return re.sub(r'[^\w]+', '', unicodedata.normalize('NFKC', str(name)).casefold())


def organization_names(values):
    return list(dict.fromkeys(compact(v) for v in values if isinstance(v, str)
                              and 1 <= len(compact(v)) <= 250
                              and not re.search(r'https?://|^www\.', v.strip(), re.I)))


class Policy:
    def __init__(self, path):
        raw = path.read_bytes()
        import hashlib
        self.hash = hashlib.sha256(raw).hexdigest()
        try:
            data = yaml.safe_load(raw.decode('utf-8-sig')) or {}
        except (yaml.YAMLError, UnicodeError) as exc:
            raise ValueError('Не удалось прочитать конфигурацию источников') from exc
        if not isinstance(data, dict):
            raise ValueError('Некорректная конфигурация источников')
        self.version = str(data.get('meta', {}).get('version', ''))
        self.allowed = data.get('allowed') or []
        self.denied = data.get('denied') or []
        if not isinstance(self.allowed, list) or not isinstance(self.denied, list):
            raise ValueError('Некорректная конфигурация источников')
        for rule in self.allowed + self.denied:
            if not isinstance(rule, dict) or not rule.get('reason') or not rule.get('decided_at'):
                raise ValueError('Для правила источников нужны основание и дата')

    def admission(self, url, organizations=None):
        url = canonical(url)
        p = urlsplit(url)
        for rule in self.denied:
            if rule.get('domain') and domain_matches(p.hostname, rule['domain']):
                raise Rejected('Исключён политикой')
            if rule.get('url'):
                denied = urlsplit(canonical(rule['url']))
                if (p.hostname == denied.hostname and p.path == denied.path
                        and (not denied.query or p.query == denied.query)):
                    raise Rejected('Исключён политикой')
        matches = [r for r in self.allowed if r.get('domain') and domain_matches(p.hostname, r['domain'])
                   and (not r.get('paths') or any(unquote(p.path).startswith(x) for x in r['paths']))]
        if not matches:
            raise Rejected('Допуск не подтверждён')
        org_rules = [r for r in self.denied if r.get('organization')]
        if org_rules and organizations is not None:
            if not organizations:
                raise Rejected('Авторство не установлено')
            actual = {org_name(o) for o in organizations}
            for rule in org_rules:
                names = {org_name(x) for x in [rule['organization'], *rule.get('aliases', [])]}
                if actual & names:
                    raise Rejected('Исключён по авторству')
        return url

    def search_scopes(self):
        result = []
        for rule in self.allowed:
            host = rule.get('domain', '')
            if not re.fullmatch(r'[a-zA-Z0-9.-]+', host):
                continue
            for path in rule.get('paths') or ['']:
                scope = host + (path if re.fullmatch(r'/[\w/.-]*', path) else '')
                if scope not in result:
                    result.append(scope)
        return result


def https_get(url, limit=2_000_000, timeout=15):
    p = urlsplit(canonical(url))
    addresses = public_addresses(p.hostname, 443)
    conn = PinnedHTTPS(p.hostname, 443, addresses[0], timeout)
    try:
        conn.request('GET', p.path + ('?' + p.query if p.query else ''),
                     headers={'Accept': 'text/html,application/pdf,application/json,application/rss+xml,*/*;q=0.5',
                              'User-Agent': 'ParaVibe-Research/1.0'})
        response = conn.getresponse()
        headers = {k.lower(): v for k, v in response.getheaders()}
        body = response.read(limit + 1)
        if len(body) > limit:
            raise ValueError('Источник превышает допустимый размер')
        return response.status, headers, body
    finally:
        conn.close()


class Document(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.blocks, self.entries, self.organizations, self.meta = [], [], [], {}
        self.current, self.tag, self.skip, self.script = [], '', 0, None
        self.section, self.heading, self.heading_text = '', None, []

    def flush(self):
        value = compact(' '.join(self.current))
        if value:
            self.blocks.append(value)
            self.entries.append((self.section, value))
        self.current = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag in ('script', 'style', 'nav', 'footer', 'header', 'noscript'):
            if not self.skip and tag == 'script' and attrs.get('type') == 'application/ld+json':
                self.script = []
            self.skip += 1
            return
        if self.skip:
            return
        if tag in ('h1', 'h2', 'h3', 'h4'):
            self.flush()
            self.heading, self.heading_text = tag, []
        if tag == 'meta':
            key = (attrs.get('property') or attrs.get('name') or '').lower()
            value = attrs.get('content', '')
            if key and value:
                self.meta[key] = value
                if key in ('author', 'article:author', 'citation_author', 'citation_publisher', 'dc.creator', 'publisher'):
                    self.organizations.append(value)
        if tag in ('p', 'li', 'h1', 'h2', 'h3', 'h4', 'section', 'br', 'div', 'td'):
            self.flush()

    def handle_endtag(self, tag):
        if self.skip:
            if tag in ('script', 'style', 'nav', 'footer', 'header', 'noscript'):
                self.skip -= 1
                if not self.skip and self.script is not None:
                    try:
                        self.read_ld(json.loads(''.join(self.script)))
                    except (ValueError, TypeError):
                        pass
                    self.script = None
            return
        if tag == self.heading:
            self.section = compact(' '.join(self.heading_text))[:250]
            self.heading = None
        if tag in ('p', 'li', 'h1', 'h2', 'h3', 'h4', 'section', 'div', 'td'):
            self.flush()

    def read_ld(self, value):
        if isinstance(value, list):
            for x in value:
                self.read_ld(x)
        elif isinstance(value, dict):
            for key in ('author', 'publisher', 'copyrightHolder'):
                items = value.get(key, [])
                for item in items if isinstance(items, list) else [items]:
                    name = item.get('name') if isinstance(item, dict) else item
                    if isinstance(name, str) and name:
                        self.organizations.append(name)
            for key in ('datePublished', 'dateModified', 'headline'):
                if isinstance(value.get(key), str):
                    self.meta[key] = value[key]
            if '@graph' in value:
                self.read_ld(value['@graph'])

    def handle_data(self, data):
        if self.skip:
            if self.script is not None:
                self.script.append(data)
        else:
            self.current.append(data)
            if self.heading:
                self.heading_text.append(data)


def passages(blocks, query):
    words = {w.casefold() for w in re.findall(r'[\w-]{4,}', query)}
    chunks = []
    for block in blocks:
        for i in range(0, len(block), 700):
            part = block[i:i + 700].strip()
            if len(part) >= 45:
                score = sum(w in part.casefold() for w in words)
                chunks.append((score, part))
    chunks.sort(key=lambda x: -x[0])
    return list(dict.fromkeys(part for _, part in chunks))[:6]


def read_source(url, policy, query, fetch=https_get):
    """Every hop is checked before I/O. Return only admitted evidence."""
    for _ in range(6):
        url = policy.admission(url)
        code, headers, body = fetch(url)
        if code in (301, 302, 303, 307, 308):
            location = headers.get('location')
            if not location:
                raise ValueError('Источник недоступен')
            url = policy.admission(urljoin(url, location))
            continue
        if not 200 <= code < 300:
            raise ValueError('Источник недоступен')
        mime = headers.get('content-type', '').lower()
        coverage = 'Доступный текст страницы'
        if 'pdf' in mime or body.startswith(b'%PDF-'):
            coverage = 'PDF, первые 20 страниц'
            reader = PdfReader(BytesIO(body))
            blocks = []
            for i, page in enumerate(reader.pages[:20], 1):
                text = compact(page.extract_text() or '')
                if text:
                    blocks.append((f'Страница {i}', text))
            organizations = organization_names([reader.metadata.author] if reader.metadata and reader.metadata.author else [])
            policy.admission(url, organizations)
            meta = {}
        elif 'json' in mime and urlsplit(url).hostname == 'api.crossref.org':
            coverage = 'Аннотация Crossref'
            data = json.loads(body).get('message', {})
            authors = [compact(a.get('name') or (a.get('given', '') + ' ' + a.get('family', '')))
                       for a in data.get('author', []) if isinstance(a, dict)]
            organizations = organization_names([data.get('publisher', ''), *authors])
            policy.admission(url, organizations)
            doc = Document()
            doc.feed(data.get('abstract') or '')
            doc.flush()
            blocks = [('Аннотация', x) for x in doc.blocks]
            date_parts = ((data.get('published') or data.get('issued') or {}).get('date-parts') or [[]])[0]
            published = '-'.join(str(n).zfill(2) for n in date_parts[:3])
            meta = {'title': (data.get('title') or [''])[0], 'datePublished': published,
                    'preprint': data.get('subtype') == 'preprint'}
        else:
            if mime and not any(t in mime for t in ('text/html', 'text/plain', 'application/xhtml')):
                raise ValueError('Формат источника не поддерживается')
            doc = Document()
            doc.feed(body.decode('utf-8', errors='replace'))
            doc.flush()
            organizations, meta = organization_names(doc.organizations), doc.meta
            policy.admission(url, organizations)
            blocks = doc.entries
        candidates = []
        for section, block in blocks:
            candidates.extend((section, x) for x in passages([block], query))
        ranked = passages([x for _, x in candidates], query)
        evidence = [{'section': re.sub(r'https?://\S+', '', next(s for s, t in candidates if t == x))[:250],
                     'text': x} for x in ranked]
        if not evidence:
            raise ValueError('Содержание источника недоступно')
        if coverage == 'Доступный текст страницы' and all(
                re.search(r'abstract|аннотаци', e['section'], re.I) for e in evidence):
            coverage = 'Аннотация'
        def date(value):
            match = re.match(r'^\d{4}(?:-\d{2}(?:-\d{2})?)?', str(value or ''))
            return match.group() if match else ''
        title = re.sub(r'https?://\S+', '', compact(meta.get('headline') or meta.get('title') or ''))[:250]
        return {'url': url, 'title': title or urlsplit(url).hostname, 'coverage': coverage,
                'published': date(meta.get('datePublished') or meta.get('article:published_time')),
                'updated': date(meta.get('dateModified')), 'organizations': organizations,
                'preprint': domain_matches(urlsplit(url).hostname, 'arxiv.org') or bool(meta.get('preprint')),
                'evidence': evidence[:6]}
    raise ValueError('Слишком много перенаправлений')


def links_in(text):
    urls = re.findall(r'https?://[^\s<>"\]\)]+', text)
    dois = re.findall(r'\b10\.\d{4,9}/[^\s<>"\]]+', text, re.I)
    urls.extend('https://api.crossref.org/works/' + quote(d.rstrip('.,;)'), safe='/') for d in dois)
    return list(dict.fromkeys(x.rstrip('.,;:)') for x in urls))


def search(query, scopes, start, end, fetch=https_get):
    """Use site-restricted RSS queries; discard snippets and recheck all result URLs."""
    urls, failed = [], False
    terms = ' '.join('"' + word + '"' for word in re.findall(r'\w{2,}', query)[:20])
    for i in range(0, len(scopes), 4):
        sites = ' OR '.join('site:' + s for s in scopes[i:i + 4])
        dates = f' after:{start} before:{end}' if start else ''
        q = f'({sites}) {terms}{dates}'
        address = 'https://www.bing.com/search?' + urlencode({'format': 'rss', 'q': q})
        try:
            code, _, body = fetch(address)
            if code != 200:
                raise ValueError()
            root = ElementTree.fromstring(body)
            urls.extend(item.findtext('link') for item in root.findall('.//item') if item.findtext('link'))
        except Exception:
            failed = True
    return list(dict.fromkeys(urls))[:12], failed
