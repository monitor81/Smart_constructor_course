"""Convert Markdown to a restricted, editable HTML document."""
from html.parser import HTMLParser
from html import escape
import re
from urllib.parse import urlsplit

import bleach
from markdown_it import MarkdownIt
from services.theory_math import install_math_rules

TAGS = {'p', 'br', 'h1', 'h2', 'h3', 'h4', 'strong', 'b', 'em', 'i', 'ul', 'ol',
        'li', 'a', 'table', 'thead', 'tbody', 'tr', 'th', 'td', 'blockquote',
        'pre', 'code', 'hr', 'figure', 'figcaption', 'img', 'span', 'div'}
ASSET = re.compile(r'assets/[a-f0-9]{32}\.(?:png|jpg|webp|gif|svg)')
ASSET_MIME = {'png': 'image/png', 'jpg': 'image/jpeg', 'webp': 'image/webp',
              'gif': 'image/gif', 'svg': 'image/svg+xml'}
WIDTH = re.compile(r'\s*width\s*:\s*(?:[1-9]\d?|100)%\s*;?\s*', re.I)


class WidthSanitizer:
    def sanitize_css(self, value):
        return value if WIDTH.fullmatch(value) else ''


def allowed_attribute(tag, name, value):
    if tag == 'a' and name == 'href':
        return value.startswith('#') or urlsplit(value).scheme.lower() in ('https', 'http', 'mailto')
    if tag == 'img':
        if name == 'src':
            return bool(ASSET.fullmatch(value))
        if name == 'alt':
            return True
        if name == 'style':
            return bool(WIDTH.fullmatch(value))
    if tag == 'figure' and name == 'class':
        return value in ('align-left', 'align-center', 'align-right')
    if tag == 'div':
        if name == 'class':
            return value in ('image-row', 'image-frame')
        if name in ('data-frame-width', 'data-frame-height'):
            low, high = (80, 1200) if name == 'data-frame-width' else (60, 1000)
            return len(value) <= 4 and value.isascii() and value.isdigit() and low <= int(value) <= high
        if name == 'data-frame-fit':
            return value in ('contain', 'cover')
    if tag in ('td', 'th') and name in ('colspan', 'rowspan'):
        return value.isdigit() and 1 <= int(value) <= 20
    return False


class ImageReferences(HTMLParser):
    def __init__(self):
        super().__init__()
        self.refs = []

    def handle_starttag(self, tag, attrs):
        if tag == 'img':
            self.refs.append(dict(attrs).get('src', ''))


def asset_reference(src, lecture, origin=None):
    """Resolve only this lecture's local media URLs to their stored names."""
    if not isinstance(src, str):
        return None
    if ASSET.fullmatch(src):
        return src
    try:
        url = urlsplit(src)
    except ValueError:
        return None
    if url.query or url.fragment:
        return None
    if url.scheme or url.netloc:
        if not origin or (url.scheme.lower(), url.netloc.lower()) != (
                urlsplit(origin).scheme.lower(), urlsplit(origin).netloc.lower()):
            return None
    prefix = '/theory-media/' + lecture + '/'
    if url.path.startswith(prefix):
        ref = url.path[len(prefix):]
        if ASSET.fullmatch(ref):
            return ref
    return None


class NormalizeImages(HTMLParser):
    """Validate before sanitizing so a stripped src cannot hide the cause."""
    def __init__(self, lecture, folder, origin):
        super().__init__(convert_charrefs=False)
        self.lecture, self.folder, self.origin = lecture, folder, origin
        self.parts, self.count = [], 0

    def handle_starttag(self, tag, attrs):
        if tag != 'img':
            self.parts.append(self.get_starttag_text())
            return
        self.count += 1
        values = dict(reversed(attrs))
        ref = asset_reference(values.get('src'), self.lecture, self.origin)
        if not ref or not (self.folder / ref).is_file():
            label = (values.get('alt') or '').strip()[:100]
            name = f'«{label}»' if label else f'№{self.count}'
            raise ValueError(f'Изображение {name} отсутствует в материалах лекции. Загрузите его повторно.')
        values['src'] = ref
        self.parts.append('<img' + ''.join(
            ' ' + escape(key, quote=True) + '="' + escape(val or '', quote=True) + '"'
            for key, val in values.items()) + '>')

    def handle_startendtag(self, tag, attrs):
        if tag == 'img':
            self.handle_starttag(tag, attrs)
        else:
            self.parts.append(self.get_starttag_text())

    def handle_endtag(self, tag):
        self.parts.append('</' + tag + '>')

    def handle_data(self, data):
        self.parts.append(data)

    def handle_entityref(self, name):
        self.parts.append('&' + name + ';')

    def handle_charref(self, name):
        self.parts.append('&#' + name + ';')

    def handle_comment(self, data):
        self.parts.append('<!--' + data + '-->')

    def handle_decl(self, decl):
        self.parts.append('<!' + decl + '>')


def clean_html(value, lecture, folder, origin=None):
    if not isinstance(value, str) or len(value) > 2_000_000:
        raise ValueError('Документ слишком велик')
    images = NormalizeImages(lecture, folder, origin)
    images.feed(value)
    images.close()
    value = ''.join(images.parts)
    cleaner = bleach.Cleaner(tags=TAGS, attributes=allowed_attribute,
                             protocols={'https', 'http', 'mailto'}, strip=True,
                             css_sanitizer=WidthSanitizer())
    value = cleaner.clean(value)
    refs = ImageReferences()
    refs.feed(value)
    for ref in refs.refs:
        if not ASSET.fullmatch(ref) or not (folder / ref).is_file():
            raise ValueError('Изображение отсутствует в материалах лекции')
    return value


def from_markdown(text, lecture, folder):
    if not isinstance(text, str) or not text.strip():
        raise ValueError('Провайдер вернул пустой текст')
    if len(text) > 1_000_000:
        raise ValueError('Ответ слишком велик')
    fenced = re.fullmatch(r'\s*```(?:markdown|md)\s*\n(.*?)\n```\s*', text, re.S | re.I)
    if fenced:
        text = fenced.group(1)
    renderer = MarkdownIt('commonmark', {'html': False}).enable('table')
    install_math_rules(renderer)
    # Remote images in model output are never fetched.
    renderer.renderer.rules['image'] = lambda tokens, idx, options, env: bleach.clean(
        '[Изображение: ' + tokens[idx].content + ']', tags=[], strip=True)
    result = clean_html(renderer.render(text), lecture, folder)
    if not re.sub(r'<[^>]+>', '', result).strip():
        raise ValueError('Ответ не содержит текста')
    return result
