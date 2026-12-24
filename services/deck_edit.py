"""Apply bounded edits to source HTML without serializing the running document."""
from html import escape, unescape
from html.parser import HTMLParser
import base64
import re
import uuid

VOID = set('area base br col embed hr img input link meta param source track wbr'.split())
TEXT = set('h1 h2 h3 h4 h5 p li figcaption'.split())
EDITABLE_TEXT = TEXT | {'text'}


class Node:
    def __init__(self, tag, attrs, start, opening_end, parent):
        self.tag, self.attrs = tag, dict(attrs)
        self.start, self.opening_end = start, opening_end
        self.end_start = self.end = opening_end
        self.parent = parent

    def inside(self, predicate):
        p = self.parent
        while p:
            if predicate(p):
                return True
            p = p.parent
        return False


class Source(HTMLParser):
    def __init__(self, html):
        super().__init__(convert_charrefs=False)
        self.html = html
        self.lines = [0] + [m.end() for m in re.finditer('\n', html)]
        self.nodes, self.stack = [], []
        self.feed(html)

    def source_offset(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        start = self.source_offset()
        n = Node(tag, attrs, start, start + len(self.get_starttag_text()), self.stack[-1] if self.stack else None)
        self.nodes.append(n)
        if tag not in VOID:
            self.stack.append(n)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        if self.stack and self.stack[-1].tag == tag:
            self.stack.pop()

    def handle_endtag(self, tag):
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i].tag == tag:
                n = self.stack[i]
                n.end_start = self.source_offset()
                n.end = self.html.find('>', n.end_start) + 1
                del self.stack[i:]
                return


def slide(n):
    return n.tag == 'section' and 'slide' in (n.attrs.get('class') or '').split()


def image_box(n):
    """Return a validated local SVG rectangle for an editable image group."""
    if n.tag != 'g' or 'data-editable' not in n.attrs:
        return None
    values = (n.attrs.get('data-image-box') or '').split()
    if len(values) != 4 or any(not re.fullmatch(r'-?\d+(?:\.\d+)?', v) for v in values):
        return None
    if any(abs(float(v)) > 10000 for v in values) or min(map(float, values[2:])) <= 0:
        return None
    return values


def attr_tag(raw, key, value):
    pattern = re.compile(r'(?<![\w:-])' + re.escape(key) + r'\s*=\s*(?:"[^"]*"|\'[^\']*\'|[^\s>]+)', re.I)
    addition = f'{key}="{escape(str(value), quote=True)}"'
    if pattern.search(raw):
        return pattern.sub(lambda _: addition, raw, count=1)
    return re.sub(r'(\s*/?>)$', lambda m: ' ' + addition + m.group(1), raw)


def annotate(html):
    parsed = Source(html)
    patches = []
    used = {n.attrs.get('data-studio-id') for n in parsed.nodes if n.attrs.get('data-studio-id')}
    seen = set()
    counter = 0
    for n in parsed.nodes:
        is_slide = slide(n)
        in_slide = n.inside(slide)
        in_svg = n.inside(lambda p: p.tag in ('svg', 'symbol', 'defs'))
        simple_svg_text = (n.tag == 'text' and in_svg and n.end_start >= n.opening_end
                           and '<' not in html[n.opening_end:n.end_start])
        editable = is_slide or (in_slide and (simple_svg_text or bool(image_box(n)) or (not in_svg and
                    (n.tag in TEXT | {'img', 'svg', 'canvas'} or 'data-editable' in n.attrs))))
        existing = n.attrs.get('data-studio-id')
        if existing and existing not in seen:
            seen.add(existing)
            continue
        if not editable:
            continue
        counter += 1
        ident = f'studio-{counter}'
        while ident in used:
            counter += 1
            ident = f'studio-{counter}'
        used.add(ident)
        seen.add(ident)
        raw = html[n.start:n.opening_end]
        patches.append((n.start, n.opening_end, attr_tag(raw, 'data-studio-id', ident)))
    return patch(html, patches)


def patch(html, patches):
    for start, end, value in sorted(patches, reverse=True):
        html = html[:start] + value + html[end:]
    return html


def info(html):
    parsed = Source(html)
    out = []
    for n in parsed.nodes:
        if slide(n):
            title = n.attrs.get('data-title') or ''
            if not title:
                heading = next((x for x in parsed.nodes if x.tag in ('h1', 'h2') and x.inside(lambda p: p is n)), None)
                if heading:
                    title = unescape(re.sub('<[^>]*>', '', html[heading.opening_end:heading.end_start]))
            out.append({'id': n.attrs.get('data-studio-id'), 'title': title or f'Слайд {len(out)+1}'})
    return out


def freshen(fragment, nonce):
    parsed = Source(fragment)
    mapping = {}
    for n in parsed.nodes:
        for key in ('id', 'data-studio-id'):
            if n.attrs.get(key):
                mapping[n.attrs[key]] = n.attrs[key] + '-' + nonce
    patches = []
    for n in parsed.nodes:
        raw = fragment[n.start:n.opening_end]
        for key, value in n.attrs.items():
            if value is None:
                continue
            updated = value
            if key in ('id', 'data-studio-id'):
                updated = mapping.get(value, value)
            elif key in ('aria-labelledby', 'aria-describedby', 'for', 'href', 'xlink:href', 'style') or '#' in value:
                for old, new in mapping.items():
                    updated = re.sub(r'(?<![\w-])' + re.escape(old) + r'(?![\w-])', new, updated)
            if updated != value:
                raw = attr_tag(raw, key, updated)
        if raw != fragment[n.start:n.opening_end]:
            patches.append((n.start, n.opening_end, raw))
    return patch(fragment, patches)


def apply_ops(source, operations):
    html = annotate(source)
    if not isinstance(operations, list) or len(operations) > 500:
        raise ValueError('Слишком много изменений')
    for op in operations:
        if not isinstance(op, dict):
            raise ValueError('Некорректное изменение')
        parsed = Source(html)
        slides = [n for n in parsed.nodes if slide(n)]
        nodes = {n.attrs['data-studio-id']: n for n in parsed.nodes if n.attrs.get('data-studio-id')}
        kind = op.get('type')
        node = nodes.get(op.get('id'))
        if kind in ('text', 'style', 'delete', 'replace_image', 'duplicate'):
            if not node or slide(node):
                raise ValueError('Объект не найден')
        if kind == 'text':
            if node.tag not in EDITABLE_TEXT or node.end_start < node.opening_end:
                raise ValueError('Объект не является текстом')
            value = str(op.get('text', ''))[:20000]
            html = patch(html, [(node.opening_end, node.end_start, escape(value))])
            if node.tag in ('h1', 'h2'):
                parent = node.parent
                while parent and not slide(parent):
                    parent = parent.parent
                if parent and 'data-title' in parent.attrs:
                    updated = Source(html)
                    p = next((n for n in updated.nodes if slide(n) and n.attrs.get('data-studio-id') == parent.attrs.get('data-studio-id')), None)
                    if p:
                        html = patch(html, [(p.start, p.opening_end, attr_tag(html[p.start:p.opening_end], 'data-title', value))])
        elif kind == 'style':
            styles = op.get('styles', {})
            allowed = {'translate', 'width', 'height', 'font-size', 'color', 'fill', 'font-weight', 'text-align',
                       'opacity', 'rotate', 'z-index', 'position'}
            if not isinstance(styles, dict) or set(styles) - allowed:
                raise ValueError('Недопустимые свойства')
            for value in styles.values():
                if not re.fullmatch(r'[\w#.,% ()+-]{1,80}', str(value)) or 'url' in str(value).lower():
                    raise ValueError('Недопустимое значение CSS')
            old = node.attrs.get('style') or ''
            declarations = [x.strip() for x in old.split(';') if x.strip() and x.split(':', 1)[0].strip().lower() not in styles]
            declarations += [f'{k}:{v}' for k, v in styles.items()]
            raw = attr_tag(html[node.start:node.opening_end], 'style', ';'.join(declarations))
            html = patch(html, [(node.start, node.opening_end, raw)])
        elif kind == 'delete':
            html = patch(html, [(node.start, node.end, '')])
        elif kind == 'replace_image':
            path = op.get('path', '')
            box = image_box(node)
            if (node.tag not in ('img', 'svg', 'canvas') and not box) or not re.fullmatch(r'assets/[a-f0-9]{32}\.(png|jpg|webp|gif|svg)', path):
                raise ValueError('Недопустимое изображение')
            w, h = max(16, min(2000, int(op.get('width', 320)))), max(16, min(2000, int(op.get('height', 180))))
            if box:
                x, y, width, height = box
                image = (f'<image href="{path}" x="{x}" y="{y}" width="{width}" height="{height}" '
                         'preserveAspectRatio="xMidYMid meet" />')
                html = patch(html, [(node.opening_end, node.end_start, image)])
            elif node.tag == 'img':
                raw = attr_tag(html[node.start:node.opening_end], 'src', path)
                style = ';'.join(s.strip() for s in (node.attrs.get('style') or '').split(';')
                                 if s.strip() and s.split(':', 1)[0].strip().lower() not in ('width', 'height', 'object-fit'))
                raw = attr_tag(raw, 'style', f'{style};width:{w}px;height:{h}px;object-fit:contain')
                html = patch(html, [(node.start, node.opening_end, raw)])
            else:
                cls = escape(node.attrs.get('class') or '', quote=True)
                style = escape(node.attrs.get('style') or '', quote=True)
                old_id = f' id="{escape(node.attrs["id"], quote=True)}"' if node.attrs.get('id') else ''
                image = (f'<img data-studio-id="{escape(node.attrs["data-studio-id"], quote=True)}" '
                         f'class="{cls}" src="{path}" alt="Изображение"{old_id} '
                         f'style="{style};width:{w}px;height:{h}px;object-fit:contain">')
                html = patch(html, [(node.start, node.end, image)])
        elif kind == 'duplicate':
            nonce = op.get('nonce', '')
            if not re.fullmatch(r'[a-z0-9]{8,40}', nonce):
                raise ValueError('Некорректный идентификатор')
            html = patch(html, [(node.end, node.end, freshen(html[node.start:node.end], nonce))])
        elif kind in ('add_text', 'add_image', 'add_slide', 'duplicate_slide', 'delete_slide', 'move_slide'):
            target = nodes.get(op.get('slide'))
            if kind != 'add_slide' and (not target or not slide(target)):
                raise ValueError('Слайд не найден')
            ident = op.get('newId', '')
            if kind in ('add_text', 'add_image', 'add_slide') and not re.fullmatch(r'new-[a-z0-9]{8,40}', ident):
                raise ValueError('Некорректный идентификатор')
            if kind == 'add_text':
                content = f'<p data-studio-id="{ident}" style="position:absolute;left:120px;top:180px;font-size:32px;color:#17233f">Новый текст</p>'
                html = patch(html, [(target.end_start, target.end_start, content)])
            elif kind == 'add_image':
                path = op.get('path', '')
                if not re.fullmatch(r'assets/[a-f0-9]{32}\.(png|jpg|webp|gif|svg)', path):
                    raise ValueError('Недопустимое изображение')
                content = f'<img data-studio-id="{ident}" src="{path}" alt="Изображение" style="position:absolute;left:120px;top:180px;width:320px;height:auto">'
                html = patch(html, [(target.end_start, target.end_start, content)])
            elif kind == 'add_slide':
                deck = next((n for n in parsed.nodes if n.attrs.get('id') == 'deck'), None)
                if not deck:
                    raise ValueError('Контейнер слайдов не найден')
                content = f'<section class="slide" data-studio-id="{ident}" data-title="Новый слайд" data-step-count="1" hidden><header class="slide-header"><h2>Новый слайд</h2></header></section>'
                html = patch(html, [(deck.end_start, deck.end_start, content)])
                html = annotate(html)
            elif kind == 'duplicate_slide':
                nonce = op.get('nonce', '')
                if not re.fullmatch(r'[a-z0-9]{8,40}', nonce):
                    raise ValueError('Некорректный идентификатор')
                html = patch(html, [(target.end, target.end, freshen(html[target.start:target.end], nonce))])
            elif kind == 'delete_slide':
                if len(slides) <= 1:
                    raise ValueError('Нельзя удалить последний слайд')
                html = patch(html, [(target.start, target.end, '')])
            else:
                index = int(op.get('index', 0))
                if not 0 <= index < len(slides):
                    raise ValueError('Некорректная позиция')
                dest = slides[index]
                if target is not dest:
                    fragment = html[target.start:target.end]
                    pos = dest.start if slides.index(target) > index else dest.end
                    html = patch(html, [(target.start, target.end, ''), (pos, pos, fragment)])
        else:
            raise ValueError('Неизвестное изменение')
    return renumber(html)


def renumber(html):
    parsed = Source(html)
    slides = [n for n in parsed.nodes if slide(n)]
    changes = []
    for i, current in enumerate(slides, 1):
        for n in parsed.nodes:
            classes = (n.attrs.get('class') or '').split()
            if not n.inside(lambda p: p is current) or n.end_start < n.opening_end:
                continue
            if 'slide-number' in classes:
                changes.append((n.opening_end, n.end_start, f'{i:02d}'))
            elif 'kicker' in classes:
                text = html[n.opening_end:n.end_start]
                match = re.fullmatch(r'(Лекция \d+\.\d+\s*·\s*)\d{2}', text)
                if match and i > 1:
                    changes.append((n.opening_end, n.end_start, match.group(1) + f'{i-1:02d}'))
    return patch(html, changes)


def embed_svg_images(html, folder):
    """Inline local SVG image references for browsers opening an offline export."""
    parsed = Source(html)
    changes = []
    types = {'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg',
             'webp': 'image/webp', 'gif': 'image/gif', 'svg': 'image/svg+xml'}
    root = folder.resolve()
    for node in parsed.nodes:
        if node.tag != 'image' or not node.inside(lambda p: p.tag == 'svg'):
            continue
        for key in ('href', 'xlink:href'):
            value = node.attrs.get(key) or ''
            match = re.fullmatch(r'assets/[a-zA-Z0-9_-]+\.(png|jpe?g|webp|gif|svg)', value, re.I)
            if not match:
                continue
            file = (root / value).resolve()
            if not file.is_relative_to(root) or not file.is_file():
                raise ValueError('Изображение SVG не найдено для экспорта')
            data = base64.b64encode(file.read_bytes()).decode('ascii')
            uri = f'data:{types[match.group(1).lower()]};base64,{data}'
            raw = html[node.start:node.opening_end]
            changes.append((node.start, node.opening_end, attr_tag(raw, key, uri)))
            break
    return patch(html, changes)


def preview_html(html, bridge, channel, editing, base):
    config = f'<script>window.__studioConfig={__import__("json").dumps({"channel": channel, "editing": editing})};</script>'
    base_tag = f'<base href="{escape(base, quote=True)}">'
    # In a sandboxed srcdoc, a relative fragment resolves against <base>, which
    # points at the media directory. Keep history changes in the document itself.
    history_fix = '''<script>
    (() => {
      const replace = history.replaceState.bind(history);
      const push = history.pushState.bind(history);
      const local = method => function(state, title, url) {
        if (typeof url === 'string' && url.startsWith('#')) {
          try { return method(state, title, location.href.split('#')[0] + url); }
          catch { return; }
        }
        return method(state, title, url);
      };
      history.replaceState = local(replace);
      history.pushState = local(push);
      document.addEventListener('click', event => {
        const link = event.target.closest?.('a[href^="#"]');
        if (!link || link.getAttribute('href') === '#') return;
        event.preventDefault();
        location.hash = link.getAttribute('href');
      }, true);
    })();
    </script>'''
    head = re.search(r'<head\b[^>]*>', html, re.I)
    if head:
        html = html[:head.end()] + base_tag + history_fix + html[head.end():]
    else:
        html = base_tag + history_fix + html
    extra = f'{config}<script>{bridge}</script>'
    # Install the bridge before the closing body, after the deck's own scripts.
    pos = html.lower().rfind('</body>')
    return html[:pos] + extra + html[pos:] if pos >= 0 else html + extra
