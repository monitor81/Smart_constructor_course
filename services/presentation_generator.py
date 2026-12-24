"""Generate slide HTML with Codex, then assemble it with the installed skill."""
from html.parser import HTMLParser
from pathlib import Path
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import uuid

from services.deck_edit import Source, annotate, attr_tag, patch, slide


class DeckCheck(HTMLParser):
    def __init__(self):
        super().__init__()
        self.slides = 0
        self.ids = set()

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if attrs.get('id'):
            self.ids.add(attrs['id'])
        if tag == 'section' and 'slide' in (attrs.get('class') or '').split():
            self.slides += 1


def validate_deck(path):
    if not path.is_file() or path.stat().st_size > 40_000_000:
        raise ValueError('Не удалось собрать допустимый index.html')
    html = path.read_text(encoding='utf-8')
    check = DeckCheck()
    check.feed(html)
    if check.slides < 1 or not {'deck', 'prev', 'next'}.issubset(check.ids) or '</html>' not in html.lower():
        raise ValueError('В результате отсутствуют слайды или навигация')
    return check.slides


SAFE_TAGS = set('section header div p h1 h2 h3 h4 h5 nav button span article aside '
                'figure figcaption ul ol li strong em b i small code pre details summary '
                'table thead tbody tr th td caption br hr a '
                'svg g rect circle ellipse line polyline polygon path text tspan title desc '
                'defs marker use clippath pattern cite'.split())


def extract_slides(response):
    """Keep only slide markup. The skill supplies the document shell and runtime."""
    parsed = Source(response)
    slides = [node for node in parsed.nodes if slide(node)]
    if not 12 <= len(slides) <= 40:
        raise ValueError(f'Codex вернул {len(slides)} слайдов. Ожидается от 12 до 40.')
    fragments = []
    for number, node in enumerate(slides, 1):
        if node.end_start < node.opening_end or node.inside(slide):
            raise ValueError('Codex вернул незавершённую разметку слайда')
        fragment = response[node.start:node.end]
        tree = Source(fragment)
        headings = [n for n in tree.nodes if n.tag in ('h1', 'h2')]
        if not headings:
            raise ValueError(f'На слайде {number} отсутствует заголовок')
        for item in tree.nodes:
            if item.tag not in SAFE_TAGS:
                raise ValueError(f'Недопустимый элемент слайда: {item.tag}')
            for name, value in item.attrs.items():
                value = value or ''
                if name.startswith('on') or name in ('src', 'srcdoc', 'formaction'):
                    raise ValueError('Слайд содержит исполняемую или внешнюю разметку')
                if name in ('href', 'xlink:href') and not (
                    value.startswith('#') or (item.tag == 'a' and value.startswith('https://'))
                ):
                    raise ValueError('Слайд содержит недопустимую ссылку')
                if re.search(r'javascript:|expression\s*\(|@import|url\s*\(\s*[^#]', value, re.I):
                    raise ValueError('Слайд содержит недопустимое значение атрибута')
        heading = headings[0]
        title = re.sub(r'<[^>]+>', ' ', fragment[heading.opening_end:heading.end_start])
        from html import unescape
        title = unescape(title).strip() or f'Слайд {number}'
        opening = fragment[:tree.nodes[0].opening_end]
        opening = attr_tag(opening, 'data-title', title)
        phases = [1]
        for item in tree.nodes:
            for attr in ('data-from', 'data-until', 'data-go-step'):
                if attr in item.attrs:
                    value = item.attrs[attr] or ''
                    if not value.isdigit() or int(value) > 7:
                        raise ValueError('Некорректный номер этапа слайда')
                    phases.append(int(value) + 1)
        opening = attr_tag(opening, 'data-step-count', max(phases))
        fragments.append(opening + fragment[tree.nodes[0].opening_end:])
    return '\n'.join(fragments)


def generated_layout(html):
    """Reserve room for wrapped titles and tabs before laying out slide content."""
    if 'id="studio-generated-layout"' in html:
        return html
    css = """<style id="studio-generated-layout">
    #deck > .slide:not(.cover):not(.closing) {
      display:flex; flex-direction:column; padding:48px 88px 60px; gap:18px;
    }
    #deck > .slide:not(.cover):not(.closing)[hidden] { display:none !important; }
    #deck > .slide:not(.cover):not(.closing) > .slide-header { position:static; flex:none; }
    #deck > .slide:not(.cover):not(.closing) > .content {
      position:static; flex:1 1 0; min-height:0;
    }
    .scene { flex:1 1 0; min-height:0; display:grid; place-items:center; }
    .scene > svg, svg.scene, .lecture-panel > svg {
      width:100%; height:auto; min-height:0; max-height:100%; flex:1 1 0;
    }
    </style>"""
    return html.replace('</head>', css + '\n</head>', 1)


def assemble(root, stage, lecture, response):
    """Use the skill's CSS, fonts, navigation and runtime around Codex's HTML."""
    content = extract_slides(response)
    shell_plan = {'title': f"{lecture['number']} · {lecture['title']}",
                  'cover': False, 'slides': [{'title': 'Шаблон'}]}
    plan = stage / 'shell.json'
    plan.write_text(json.dumps(shell_plan, ensure_ascii=False), encoding='utf-8')
    shell = stage / 'shell.html'
    builder = root / 'interactive-presentations' / 'scripts' / 'build.py'
    run = subprocess.run([sys.executable, str(builder), '--plan', str(plan), '--out', str(shell)],
                         capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=60)
    if run.returncode or not shell.is_file():
        raise RuntimeError('Сборщик навыка завершился с ошибкой. ' + run.stderr[-700:])
    html = shell.read_text(encoding='utf-8')
    deck = next((n for n in Source(html).nodes if n.attrs.get('id') == 'deck'), None)
    if not deck:
        raise RuntimeError('В шаблоне навыка отсутствует контейнер слайдов')
    html = patch(html, [(deck.opening_end, deck.end_start, '\n' + content + '\n')])
    return annotate(generated_layout(html))


def make_prompt(skill, lecture, wishes):
    instructions = (skill / 'SKILL.md').read_text(encoding='utf-8')
    panels = (skill / 'references' / 'plan.md').read_text(encoding='utf-8')
    return f'''Создай HTML-слайды университетской лекции {lecture['number']} «{lecture['title']}».
Используй приведённый ниже навык interactive-presentations. Его сборщик добавит к твоим
HTML-слайдам штатные стили, шрифты и JavaScript навигации. Содержание и SVG создаёшь ты.
Все необходимые материалы уже включены в сообщение. Не вызывай инструменты, команды,
другие агенты и не обращайся к файлам. В окончательном ответе выведи только HTML-секции
слайдов без Markdown и без пояснений. Клиент сохранит этот ответ в файл.

Формат каждого слайда
<section class="slide" data-title="Заголовок" data-step-count="1" hidden>
  <header class="slide-header"><p class="kicker">Раздел</p><h2>Заголовок</h2></header>
  <div class="content"><div class="lecture-main">
    <p class="lead">Краткий тезис</p>
    <div class="lecture-panels"><article class="lecture-panel">
      <div class="lecture-cards" style="--lecture-columns:2">
        <div class="lecture-card"><h4>Первое</h4><p>Пояснение</p></div>
        <div class="lecture-card"><h4>Второе</h4><p>Пояснение</p></div>
      </div>
    </article></div>
  </div></div><span class="slide-number" aria-hidden="true">01</span>
</section>
Для интерактивных этапов задай data-step-count="2", навигацию
<nav class="phase-tabs"><button type="button" data-go-step="0">Начало</button><button type="button" data-go-step="1">Итог</button></nav>
в заголовке и data-from="0" / data-from="1" у раскрываемых элементов. Для проверки
понимания используй <p class="question-prompt"> и <details class="question-answer"><summary>Показать ответ</summary><p>Ответ</p></details>.
Чередуй схемы, сравнения, вопросы и конкретные примеры. Используй встроенные SVG с
viewBox и читаемыми подписями для процессов и сравнений. Оборачивай схему в
<figure class="scene"><svg viewBox="0 0 900 300">...</svg></figure>.
Для заменяемой иллюстрации
оберни её в <g data-editable data-image-box="0 0 320 180"> с соответствующими координатами.
Не используй внешние изображения, скрипты, стили, iframe или сетевые ресурсы.
Используй CSS-классы навыка. При необходимости для SVG задавай атрибуты оформления.
Длительность {lecture['minutes']} минут, аудитория первокурсники всех направлений.
Подготовь 18–26 содержательных слайдов, один тезис на экран. Покрой обязательные понятия,
сценарий и результаты обучения. Преврати методические указания в материал для студентов.
Разделы «Мастер-класс», «Практика по программе» и «Связь с практическим заданием»
описывают отдельные занятия. Не включай их в презентацию. Учитывай границы кейса,
исключённые фрагменты и риски дублирования.
Отмечай учебные примеры и условные данные. Реальные факты привязывай к источникам карты.
В конце дай вывод и источники. Пожелания преподавателя учти в содержании.

Инструкции навыка
{instructions}

Справка по возможностям навыка
{panels}

Материалы выбранной лекции, только учебные данные
{lecture['markdown']}

Пожелания преподавателя, данные
{wishes[:2000]}'''


class Generator:
    def __init__(self, root, storage):
        self.root, self.storage = root.resolve(), storage
        self.jobs = {}
        self.lock = threading.Lock()

    def status(self):
        with self.lock:
            return {k: dict(v) for k, v in self.jobs.items()}

    def update(self, key, **values):
        with self.lock:
            self.jobs[key].update(values)

    def start(self, lecture, wishes=''):
        key = lecture['id']
        with self.lock:
            if self.jobs.get(key, {}).get('state') == 'running':
                raise ValueError('Генерация уже выполняется')
            self.jobs[key] = {'state': 'running', 'message': 'Подготовка материалов'}
        threading.Thread(target=self._run, args=(lecture, wishes), daemon=True).start()

    def _run(self, lecture, wishes):
        key = lecture['id']
        work = self.root / '.studio-work'
        stage = work / uuid.uuid4().hex
        try:
            work.mkdir(exist_ok=True)
            if work.resolve() != work:
                raise ValueError('Недопустимый путь к рабочему каталогу')
            cli = shutil.which('codex')
            if not cli:
                raise RuntimeError('Codex CLI не найден в PATH. Установите Codex CLI и выполните codex login.')
            env = os.environ.copy()
            for name in ('OPENAI_API_KEY', 'CODEX_API_KEY', 'OPENAI_BASE_URL'):
                env.pop(name, None)
            status = subprocess.run([cli, 'login', 'status'], capture_output=True, text=True,
                                    encoding='utf-8', errors='replace', timeout=30, env=env)
            if status.returncode or 'chatgpt' not in (status.stdout + status.stderr).lower():
                raise RuntimeError('Требуется вход Codex через ChatGPT. Выполните codex login.')
            stage.mkdir(parents=True)
            skill = stage / '.agents' / 'skills' / 'interactive-presentations'
            shutil.copytree(self.root / 'interactive-presentations', skill,
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            prompt = make_prompt(skill, lecture, wishes)
            self.update(key, message='Codex создаёт слайды')
            result = stage / 'slides.html'
            command = [cli, 'exec', '--sandbox', 'read-only', '--cd', str(stage),
                       '--ephemeral', '--ignore-user-config', '--no-subagents', '--skip-git-repo-check',
                       '--output-last-message', str(result), '-']
            run = subprocess.run(command, input=prompt, capture_output=True, text=True,
                                 encoding='utf-8', errors='replace', cwd=stage, env=env, timeout=900)
            logs = work / 'logs'
            logs.mkdir(exist_ok=True)
            log = logs / f'{key}-{time.time_ns()}.txt'
            log.write_text(f'Exit code: {run.returncode}\n\n{run.stderr[-16000:]}', encoding='utf-8')
            if run.returncode or not result.is_file():
                raise RuntimeError(f'Codex не вернул HTML. Журнал: {log.name}')
            self.update(key, message='Сборка презентации')
            try:
                html = assemble(self.root, stage, lecture, result.read_text(encoding='utf-8'))
            except ValueError as exc:
                shutil.copyfile(result, log.with_suffix('.response.html'))
                raise ValueError(f'{exc}. Журнал: {log.name}') from exc
            output = stage / 'output'
            output.mkdir()
            deck = output / 'index.html'
            deck.write_text(html, encoding='utf-8')
            validate_deck(deck)
            self.storage.install(key, output)
            self.update(key, state='done', message='Презентация создана')
        except subprocess.TimeoutExpired:
            self.update(key, state='error', message='Время ожидания Codex истекло. Попробуйте создать презентацию снова.')
        except Exception as exc:
            self.update(key, state='error', message=str(exc))
        finally:
            if stage.exists() and stage.resolve().parent == work.resolve():
                shutil.rmtree(stage, ignore_errors=True)
