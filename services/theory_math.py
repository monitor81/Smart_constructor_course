"""Preserve TeX delimiters and escapes while parsing generated Markdown."""
import re


def escaped(text, pos):
    count = 0
    while pos > 0 and text[pos - 1] == '\\':
        pos -= 1
        count += 1
    return count % 2 == 1


def math_end(text, start, limit):
    if escaped(text, start):
        return None
    if text.startswith('$$', start):
        opening, closing = '$$', '$$'
    elif text[start] == '$':
        opening, closing = '$', '$'
        if start + 1 >= limit or text[start + 1].isspace():
            return None
        # A price such as $20 should not consume a later formula.
        price = re.match(r'\d+(?:[.,]\d+)?(?=\s|[.,;:!?)]|$)', text[start + 1:limit])
        if price and not re.match(r'\s*[+*/=<>^_-]', text[start + 1 + price.end():limit]):
            return None
    elif text.startswith('\\(', start):
        opening, closing = '\\(', '\\)'
    elif text.startswith('\\[', start):
        opening, closing = '\\[', '\\]'
    else:
        return None
    pos = start + len(opening)
    while pos < limit:
        end = text.find(closing, pos, limit)
        if end < 0:
            return None
        body = text[start + len(opening):end]
        if opening == '$' and ('\n' in body or '\r' in body):
            return None
        if (not escaped(text, end) and body.strip()
                and (opening != '$' or (not body[-1].isspace()
                     and (end + 1 >= limit or not text[end + 1].isdigit())
                     and not text.startswith('$$', end)))):
            return end + len(closing)
        pos = end + len(closing)
    return None


def install_math_rules(markdown):
    def inline(state, silent):
        pos, source = state.pos, state.src
        if source[pos] not in '$\\':
            return False
        if source.startswith('\\$', pos):
            end = pos + 2
        else:
            end = math_end(source, pos, state.posMax)
            if end is None and source.startswith(('\\(', '\\['), pos):
                end = pos + 2
        if end is None:
            return False
        if not silent:
            token = state.push('text', '', 0)
            token.content = source[pos:end]
        state.pos = end
        return True

    def block(state, start_line, end_line, silent):
        start = state.bMarks[start_line] + state.tShift[start_line]
        line_end = state.eMarks[start_line]
        opening = next((x for x in ('$$', '\\[') if state.src.startswith(x, start)), None)
        if not opening:
            return False
        limit = state.eMarks[end_line - 1]
        end = math_end(state.src, start, limit)
        if end is None:
            return False
        last_line = start_line
        while last_line + 1 < end_line and state.eMarks[last_line] < end:
            last_line += 1
        if state.src[end:state.eMarks[last_line]].strip():
            return False
        if silent:
            return True
        from html import escape
        token = state.push('html_block', '', 0)
        token.content = '<p>' + escape(state.src[start:end]) + '</p>\n'
        token.map = [start_line, last_line + 1]
        state.line = last_line + 1
        return True

    markdown.inline.ruler.before('escape', 'studio_math', inline)
    markdown.block.ruler.before('fence', 'studio_math_block', block,
                                {'alt': ['paragraph', 'reference', 'blockquote', 'list']})
