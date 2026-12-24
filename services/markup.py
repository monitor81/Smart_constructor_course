"""Render the course map's Markdown safely for the inline course view."""
from html import escape
import re


def inline(text):
    value = escape(text)
    value = re.sub(r'\[([^\]]+)\]\((https?://[^\s)]+)\)', r'<a href="\2" target="_blank" rel="noopener noreferrer">\1</a>', value)
    value = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', value)
    value = re.sub(r'`([^`]+)`', r'<code>\1</code>', value)
    return value


def render(markdown):
    out, paragraph, items = [], [], []
    list_type = None

    def flush_paragraph():
        if paragraph:
            out.append('<p>' + inline(' '.join(paragraph)) + '</p>')
            paragraph.clear()

    def flush_list():
        nonlocal list_type
        if items:
            out.append(f'<{list_type}>' + ''.join('<li>' + inline(x) + '</li>' for x in items) + f'</{list_type}>')
            items.clear()
        list_type = None

    for line in markdown.splitlines():
        stripped = line.strip()
        bullet = re.match(r'^([-–*]|\d+\.)\s+(.+)$', stripped)
        heading = re.match(r'^#{1,6}\s+(.+)$', stripped)
        if not stripped:
            flush_paragraph()
            flush_list()
        elif heading:
            flush_paragraph()
            flush_list()
            out.append('<h4>' + inline(heading.group(1)) + '</h4>')
        elif bullet:
            flush_paragraph()
            typ = 'ol' if bullet.group(1)[0].isdigit() else 'ul'
            if list_type and typ != list_type:
                flush_list()
            list_type = typ
            items.append(bullet.group(2))
        elif items:
            items[-1] += ' ' + stripped
        else:
            paragraph.append(stripped)
    flush_paragraph()
    flush_list()
    return ''.join(out)
