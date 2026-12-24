"""Identify exact text blocks and safely merge reviewed changes into documents."""
from difflib import SequenceMatcher
from html import escape, unescape
from html.parser import HTMLParser
import hashlib
import re


def checksum(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def split_text(text, limit=1600):
    start = 0
    while start < len(text):
        while start < len(text) and text[start].isspace():
            start += 1
        if start == len(text):
            return
        end = min(start + limit, len(text))
        if end < len(text):
            cut = max(text.rfind(' ', start + limit // 2, end), text.rfind('\n', start + limit // 2, end))
            if cut > start:
                end = cut
        while end > start and text[end - 1].isspace():
            end -= 1
        yield start, end
        start = end


def identify(blocks, kind, lecture):
    counts = {}
    for block in blocks:
        section = block['section']
        ordinal = counts.get(section, 0)
        counts[section] = ordinal + 1
        block['ordinal'] = ordinal
        block['id'] = checksum(f'{kind}|{lecture}|{section}|{ordinal}')[:24]
    for i, block in enumerate(blocks):
        same = lambda n: 0 <= n < len(blocks) and blocks[n]['section'] == block['section']
        block['before'] = checksum(blocks[i-1]['text']) if same(i-1) else None
        block['after'] = checksum(blocks[i+1]['text']) if same(i+1) else None
    return blocks


def map_blocks(lecture):
    blocks = []
    for section in lecture['sections']:
        text = section['markdown']
        for paragraph in re.finditer(r'\S[\s\S]*?(?=\r?\n[ \t]*\r?\n|\Z)', text):
            for a, b in split_text(paragraph.group()):
                start, end = paragraph.start() + a, paragraph.start() + b
                blocks.append({'section': section['title'], 'text': text[start:end], 'start': start, 'end': end})
    return identify(blocks, 'map', lecture['id'])


class HTMLBlocks(HTMLParser):
    def __init__(self, source):
        super().__init__(convert_charrefs=False)
        self.source = source
        self.lines = [0] + [m.end() for m in re.finditer('\n', source)]
        self.blocks, self.current = [], None
        self.section, self.heading, self.heading_text = 'Начало', None, []
        self.heading_counts = {}
        self.tags = []

    def pos(self):
        line, col = self.getpos()
        return self.lines[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if tag in ('h1', 'h2', 'h3', 'h4'):
            self.heading, self.heading_text = tag, []
        if tag in ('p', 'li', 'td', 'th') and self.current is None:
            self.current = {'tag': tag, 'text': '', 'spans': []}
        if tag == 'br' and self.current:
            self.add(' ', self.pos(), self.pos() + len(self.get_starttag_text()))

    def handle_endtag(self, tag):
        if self.heading == tag:
            title = ''.join(self.heading_text).strip() or 'Раздел'
            n = self.heading_counts.get(title, 0)
            self.heading_counts[title] = n + 1
            self.section, self.heading = f'{title} [{n + 1}]', None
        if self.current and tag == self.current['tag']:
            if self.current['text'].strip():
                self.blocks.append(self.current)
            self.current = None

    def add(self, text, start, end):
        if self.heading:
            self.heading_text.append(text)
        if self.current:
            self.current['text'] += text
            if end - start == len(text):
                self.current['spans'].extend((start+i, start+i+1) for i in range(len(text)))
            else:
                self.current['spans'].extend([(start, end)] * len(text))

    def handle_data(self, data):
        self.add(data, self.pos(), self.pos() + len(data))

    def handle_entityref(self, name):
        raw = '&' + name + ';'
        self.add(unescape(raw), self.pos(), self.pos() + len(raw))

    def handle_charref(self, name):
        raw = '&#' + name + ';'
        self.add(unescape(raw), self.pos(), self.pos() + len(raw))


def theory_blocks(html, lecture):
    parser = HTMLBlocks(html)
    # Attach the section at the time each block closes.
    original = parser.handle_endtag
    def end(tag):
        current = parser.current
        if current and tag == current['tag']:
            current['section'] = parser.section
        original(tag)
    parser.handle_endtag = end
    parser.feed(html)
    blocks = []
    for block in parser.blocks:
        for a, b in split_text(block['text']):
            blocks.append({'section': block['section'], 'text': block['text'][a:b],
                           'spans': block['spans'][a:b]})
    return identify(blocks, 'theory', lecture)


def theory_links(html):
    """Read link destinations even when their visible labels contain no URL."""
    class Links(HTMLParser):
        def __init__(self):
            super().__init__(convert_charrefs=True)
            self.urls = []

        def handle_starttag(self, tag, attrs):
            if tag == 'a':
                href = dict(attrs).get('href', '')
                if href.startswith(('https://', 'http://')):
                    self.urls.append(href)

    parser = Links()
    parser.feed(html)
    return list(dict.fromkeys(parser.urls))


def changes(original, changed):
    return [(a, b, changed[c:d]) for op, a, b, c, d in
            SequenceMatcher(None, original, changed, autojunk=False).get_opcodes() if op != 'equal']


def overlaps(a, b):
    x, y, _ = a
    u, v, _ = b
    if x == y or u == v:
        return x <= u <= y if u == v else u <= x <= v
    return max(x, u) < min(y, v)


def merge(original, current, proposed):
    """Three-way merge only when edits to the exact block do not overlap."""
    if current == proposed:
        return 'already', current
    manual, agent = changes(original, current), changes(original, proposed)
    if not agent:
        return 'already', current
    agent = [a for a in agent if a not in manual]
    if not agent:
        return 'already', current
    if any(overlaps(a, b) for a in manual for b in agent):
        return 'conflict', None
    result = original
    for a, b, text in sorted(manual + agent, key=lambda x: (x[0], x[1]), reverse=True):
        result = result[:a] + text + result[b:]
    return ('merge' if manual else 'safe'), result


def locate(part, blocks):
    in_section = [b for b in blocks if b['section'] == part['section']]
    exact = [b for b in in_section if b['text'] == part['block']]
    if len(exact) == 1:
        return exact[0]
    if exact:
        return None
    # A changed paragraph is identified only by its exact neighbouring blocks.
    neighbours = [b for b in in_section if b['before'] == part['before'] and b['after'] == part['after']]
    if len(neighbours) == 1:
        return neighbours[0]
    # One unchanged neighbour or an unchanged section boundary can anchor a paragraph
    # when a different neighbouring paragraph was edited after the preview.
    neighbours = [b for b in in_section if b['before'] == part['before'] or b['after'] == part['after']]
    return neighbours[0] if len(neighbours) == 1 else None


def proposed_block(part, replacement=None):
    start, end = part['start'], part['end']
    return part['block'][:start] + (part['replacement'] if replacement is None else replacement) + part['block'][end:]


def html_changes(original, changed):
    """Keep URLs whole so that link destinations can be updated together."""
    def tokens(text):
        values, offsets, pos = [], [0], 0
        for match in re.finditer(r'https?://[^\s<>"\]\)]+', text):
            end = match.start() + len(match.group().rstrip('.,;:'))
            for char in text[pos:match.start()]:
                values.append(char)
                offsets.append(offsets[-1] + 1)
            values.append(text[match.start():end])
            offsets.append(end)
            pos = end
        for char in text[pos:]:
            values.append(char)
            offsets.append(offsets[-1] + 1)
        return values, offsets
    a, left = tokens(original)
    b, right = tokens(changed)
    return [(left[i], left[j], changed[right[k]:right[l]])
            for op, i, j, k, l in SequenceMatcher(None, a, b, autojunk=False).get_opcodes() if op != 'equal']


def patch_html(html, block, new_text, linkify=lambda x: escape(x)):
    """Edit text runs in place, retaining unchanged HTML and formatting."""
    edits = []
    spans = block['spans']
    for a, b, text in html_changes(block['text'], new_text):
        pos = spans[a][0] if a < len(spans) else spans[-1][1]
        anchors = list(re.finditer(r'<a\b[^>]*>|</a\s*>', html[:pos], re.I))
        anchor = anchors[-1] if anchors and not anchors[-1].group().lower().startswith('</') else None
        render = escape if anchor else linkify
        if anchor and a < b:
            href = re.search(r'''\bhref\s*=\s*(["'])(.*?)\1''', anchor.group(), re.I)
            if (href and unescape(href.group(2)) == block['text'][a:b]
                    and re.fullmatch(r'https://\S+', text)):
                start = anchor.start() + href.start(2)
                end = anchor.start() + href.end(2)
                edits.append((start, end, escape(text, quote=True)))
        if a == b:
            edits.append((pos, pos, render(text)))
            continue
        groups = []
        for start, end in spans[a:b]:
            if groups and start <= groups[-1][1]:
                groups[-1] = (groups[-1][0], max(end, groups[-1][1]))
            else:
                groups.append((start, end))
        for i, (start, end) in enumerate(groups):
            edits.append((start, end, render(text) if i == 0 else ''))
    for start, end, text in sorted(edits, reverse=True):
        html = html[:start] + text + html[end:]
    return html
