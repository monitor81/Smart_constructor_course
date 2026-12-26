"""Local checks on generated Markdown. Never edit the course map or saved HTML."""
import re


DEFAULT_PROMPT = """Напиши на русском языке самостоятельную главу учебника для первокурсников разных направлений. Студент должен понять её без видео, слайдов и преподавателя.

До написания мысленно сопоставь каждое обязательное понятие с глубиной из карты и результатами обучения. Для «подробно» начни с понятной проблемы, дай точное определение, объясни назначение и механизм по шагам. Разбери конкретный пример от исходных данных до результата, укажи границу применимости или типичную ошибку, где это полезно. Для «применить» покажи ход решения и способ его проверить. При первом знакомстве или напоминании хватит краткого пояснения. Назови каждое обязательное понятие в основном тексте словами карты. Не выводи перечень проверок и методические пометки.

Веди студента от знакомой ситуации к новому термину. Связывай разделы вопросами по существу. Возвращайся к одному примеру на разных этапах, сопоставляй два способа решения и объясняй, почему результат меняется. Если используешь формулу, поясни обозначения и пройди числовой пример. Пиши связными абзацами под содержательными заголовками. Таблицы и списки используй для сравнения и обобщения, сопровождай их объяснениями.

Сценарий и хронометраж определяют только последовательность тем. Длительность видео не ограничивает объём письменных объяснений. Не переноси таймкоды, номера кадров, команды ведущему, метки глубины и описание аудитории в шапке. Сохрани значимые для примеров и фактов время и длительность. Соблюдай границы кейса и риски дублирования. Не копируй инструкции мастер-класса или практикума.

Явно подписывай вымышленные ответы «Учебный пример». Не выдумывай исследования, ссылки и результаты экспериментов. Заверши краткими выводами и списком использованных источников из карты с адресами. Перед отправкой проверь полноту каждого объяснения и завершённость текста. Верни только главу в Markdown."""

SCENARIO = 'Кейсы и сценарий раскрытия'
INTERVAL = r'(?:\d{1,2}:\d{2}(?::\d{2})?\s*[-–—]\s*\d{1,2}:\d{2}(?::\d{2})?|\d+\s*[-–—]\s*\d+\s*мин(?:ут[ыа]?)?\.?)'
PREFIX = r'(?m)^([ \t]*(?:#{1,6}[ \t]+)?(?:[-*][ \t]+)?)'
STAMP = re.compile(PREFIX + r'(?:\*\*)?\[?(' + INTERVAL + r')\]?(?:\*\*)?[.:)]?[ \t]*', re.I)
FRAME = re.compile(PREFIX + r'(?:кадр|слайд)\s*№?\s*\d+[ \t]*(?:[.:)–—-]|$)[ \t]*', re.I)
CUE = re.compile(PREFIX + r'\[?(?:показать слайд(?:\s*№?\s*\d+)?|поставить паузу)\]?[.:!]?(?=\s|$)[ \t]*', re.I)


def concepts(markdown):
    return [name for line in markdown.splitlines()
            if (name := re.sub(r'^\s*(?:[-*•–—]|\d+[.)])\s+', '', line).strip(' *\t.'))
            and name.lower() != 'не указано']


def clean_script(text, scenario=None):
    # Strip only production labels at block starts. Keep factual times in prose.
    stamps = {re.sub(r'\D', '', m[2]) for m in STAMP.finditer(scenario or '')}

    def replace(m):
        if scenario is None or '#' in m[1] or re.sub(r'\D', '', m[2]) in stamps:
            return m[1]
        return m[0]

    text = FRAME.sub(r'\1', text)
    text = CUE.sub(r'\1', FRAME.sub(r'\1', STAMP.sub(replace, text)))
    return re.sub(r'(?m)^#{1,6}[ \t]*$', '', text)


def terms(text):
    return re.findall(r'[а-яa-z0-9]+', text.lower().replace('ё', 'е'))


def missing_concepts(markdown, required):
    # A heading or bibliography alone is not evidence of coverage. Allow
    # inflection and nearby words in a different order within an explanation.
    body = re.split(r'(?im)^#+\s+(?:использованные )?источники\b', markdown)[0]
    words = terms(re.sub(r'(?m)^#+ .*$', '', body))
    missing = []
    for name in required:
        parts = terms(re.sub(r'\([^)]*\)', '', name))
        stems = {w[:6] for w in parts if len(w) > 2 or w in ('ии', 'ml', 'ai')}
        if not stems:
            stems = set(parts)
        if not stems:
            continue
        last = {}
        for i, word in enumerate(words):
            if word[:6] in stems:
                last[word[:6]] = i
            if len(last) == len(stems) and i - min(last.values()) <= 45:
                break
        else:
            missing.append(name)
    return missing


def problems(text, required, finish):
    issues = []
    if finish not in (None, '', 'stop', 'end_turn', 'completed'):
        issues.append('Ответ оборван по лимиту' if finish == 'length' else 'Модель не завершила ответ')
    if (text.count('```') % 2 or re.search(r'(?m)(?:^#+\s+[^\n]*|[,;:–—-])\s*\Z', text)
            or re.search(r'(?i)\b(?:и|или|потому что|например|для|при|из|чтобы|как|в|на)\s*\Z', text)
            or not text.strip()):
        issues.append('Проверьте окончание текста')
    missing = missing_concepts(text, required)
    if missing:
        issues.append('Не найдены в объяснениях — ' + ', '.join(missing))
    return issues
