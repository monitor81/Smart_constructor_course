"""Print the saved, sanitized theory document with a local Chromium browser."""
from html import escape
from pathlib import Path
import base64
import os
import re
import shutil
from urllib.parse import urlsplit
from playwright.sync_api import sync_playwright, Error as PlaywrightError

from services.theory_format import ASSET, ASSET_MIME

STATIC = Path(__file__).resolve().parents[1] / 'static'
PRINT_ORIGIN = 'http://theory-print.invalid'

PRINT_CSS = """
@page { size: A4; margin: 18mm 17mm 19mm; }
* { box-sizing: border-box; }
body { color:#202638; font: 11pt/1.48 'Segoe UI',Arial,sans-serif; }
header { border-bottom:1px solid #d5d9e6; padding-bottom:10pt; margin-bottom:16pt; }
h1 { font-size:21pt; line-height:1.2; margin:0; }
h2,h3,h4 { break-after:avoid; color:#303684; line-height:1.25; }
p,li { orphans:3; widows:3; overflow-wrap:anywhere; }
table { border-collapse:collapse; width:100%; table-layout:fixed; margin:10pt 0; }
thead { display:table-header-group; } tr { break-inside:avoid; }
th,td { border:1px solid #aeb8cc; padding:5pt; overflow-wrap:anywhere; vertical-align:top; }
th { background:#eef0fa; }
figure { margin:10pt 0; break-inside:avoid; }
figure.align-center { text-align:center; } figure.align-right { text-align:right; }
.image-row { display:flex; align-items:flex-start; gap:10pt; margin:10pt 0; break-inside:avoid; }
.image-row > figure { flex:1; min-width:0; margin:0; }
img { max-width:100%; max-height:235mm; object-fit:contain; height:auto; }
figcaption { font-size:9pt; color:#515a70; }
.math-print-display { display:block; break-inside:avoid; }
.katex-display { margin: .8em 0; }
pre { white-space:pre-wrap; overflow-wrap:anywhere; }
blockquote { border-left:3px solid #b9c1e0; padding-left:10pt; margin-left:0; }
a { color:#303684; overflow-wrap:anywhere; }
"""


def browser_path():
    candidates = [shutil.which(x) for x in ('msedge', 'chrome', 'chromium', 'chromium-browser', 'google-chrome')]
    for env in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA'):
        base = os.environ.get(env)
        if base:
            candidates.extend(str(Path(base) / p) for p in
                              ('Microsoft/Edge/Application/msedge.exe', 'Google/Chrome/Application/chrome.exe'))
    return next((p for p in candidates if p and Path(p).is_file()), None)


def printable(lecture, html, folder):
    def embed(match):
        ref = match.group(1)
        if not ASSET.fullmatch(ref):
            raise ValueError('Некорректная ссылка на изображение')
        path = folder / ref
        if not path.is_file():
            raise ValueError('Изображение отсутствует')
        mime = ASSET_MIME[path.suffix[1:]]
        data = base64.b64encode(path.read_bytes()).decode('ascii')
        return 'src="data:' + mime + ';base64,' + data + '"'
    content = re.sub(r'src="(assets/[^"]+)"', embed, html)
    title = escape(lecture['number'] + ' · ' + lecture['title'])
    return ('<!doctype html><html lang="ru"><head><meta charset="utf-8">'
            '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; img-src data:; '
            'script-src \'self\'; style-src \'self\' \'unsafe-inline\'; font-src \'self\' data:">'
            '<link rel="stylesheet" href="/katex/katex.min.css">'
            '<link rel="stylesheet" href="/css/theory-frames.css">'
            '<script defer src="/katex/katex.min.js"></script>'
            '<script defer src="/js/theory-layout.js"></script><script defer src="/js/theory-print.js"></script>'
            '<style>' + PRINT_CSS + '</style></head><body><header><h1>' + title +
            '</h1></header><main>' + content + '</main></body></html>')


def print_resource(route, html):
    """Serve the print page and its bundled assets without network access."""
    url = urlsplit(route.request.url)
    if url.scheme + '://' + url.netloc != PRINT_ORIGIN:
        return route.abort()
    if url.path == '/':
        return route.fulfill(body=html, content_type='text/html; charset=utf-8')
    files = {
        '/katex/katex.min.js': (STATIC / 'vendor/katex/katex.min.js', 'text/javascript'),
        '/katex/katex.min.css': (STATIC / 'vendor/katex/katex.min.css', 'text/css'),
        '/css/theory-frames.css': (STATIC / 'css/theory-frames.css', 'text/css'),
        '/js/theory-layout.js': (STATIC / 'js/theory-layout.js', 'text/javascript'),
        '/js/theory-print.js': (STATIC / 'js/theory-print.js', 'text/javascript'),
    }
    font = re.fullmatch(r'/katex/fonts/(KaTeX_[A-Za-z0-9-]+\.(woff2|woff|ttf))', url.path)
    if font:
        files[url.path] = (STATIC / 'vendor/katex/fonts' / font.group(1),
                           {'woff2': 'font/woff2', 'woff': 'font/woff', 'ttf': 'font/ttf'}[font.group(2)])
    if url.path not in files:
        return route.abort()
    path, mime = files[url.path]
    return route.fulfill(path=str(path), content_type=mime)


def export_pdf(lecture, document, folder, executable=None, warnings=None):
    browser = executable or browser_path()
    if not browser:
        raise ValueError('Для экспорта PDF установите Microsoft Edge или Google Chrome')
    html = printable(lecture, document['html'], folder)
    try:
        with sync_playwright() as playwright:
            instance = playwright.chromium.launch(executable_path=browser, headless=True,
                                                  args=['--disable-background-networking'])
            try:
                page = instance.new_page()
                page.route('**/*', lambda route: print_resource(route, html))
                page.emulate_media(media='print')
                page.goto(PRINT_ORIGIN + '/', wait_until='load', timeout=30000)
                found = page.evaluate("""async () => {
                    TheoryLayout.apply(document.querySelector('main'));
                    const warnings = renderTheoryMath();
                    document.body.getBoundingClientRect();
                    await document.fonts.ready;
                    return warnings;
                }""")
                if warnings is not None:
                    warnings.extend(found[:12])
                return page.pdf(format='A4', print_background=True, prefer_css_page_size=True)
            finally:
                instance.close()
    except PlaywrightError as exc:
        raise ValueError('Не удалось экспортировать PDF через Edge или Chrome') from exc
