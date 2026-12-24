"""Build the single pilot using the supplied interactive-presentations skill.

The skill's HTML builder supplies the deck runtime and layout. Original SVG
scenes use its documented direct-HTML extension path.
"""
from html import escape
from pathlib import Path
import re
import sys
from itertools import count

ROOT = Path(__file__).resolve().parents[1]
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'interactive-presentations' / 'scripts'))
from build import document_html
from services.deck_edit import annotate

BLUE = '#2356a5'
INK = '#172b4d'
MUTED = '#526681'
PALE = '#edf3fc'
ORANGE = '#d84b19'
TEAL = '#087d77'


def t(x, y, value, size=22, color=INK, weight=500, anchor='start'):
    lines = value if isinstance(value, list) else [value]
    return (f'<text x="{x}" y="{y}" fill="{color}" font-size="{size}" font-weight="{weight}" '
            f'text-anchor="{anchor}">' + ''.join(
                f'<tspan x="{x}" dy="{0 if i == 0 else size * 1.24}">{escape(str(s))}</tspan>'
                for i, s in enumerate(lines)) + '</text>')


def rect(x, y, w, h, fill=PALE, stroke='none', radius=13):
    return f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke}"/>'


def line(x1, y1, x2, y2, color=BLUE, width=3, arrow=False):
    return (f'<path d="M{x1} {y1}L{x2} {y2}" stroke="{color}" stroke-width="{width}" fill="none"'
            + (' marker-end="url(#scene-arrow)"' if arrow else '') + '/>')


def circle(x, y, r, fill=BLUE, stroke='none'):
    return f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}" stroke="{stroke}"/>'


def box(x, y, w, h, heading, body, color=BLUE):
    return rect(x, y, w, h, '#f4f7fc', '#cdd9e9') + rect(x, y, 5, h, color, radius=2) + t(x+18,y+33,heading,22,color,700) + t(x+18,y+66,body,18,MUTED)


def network():
    result = ''
    layers = [[70,130,190,250],[55,110,165,220,275],[80,145,210,275],[130,220]]
    for i in range(len(layers)-1):
        for a in layers[i]:
            for b in layers[i+1]:
                result += line(100+i*160,a,260+i*160,b,'#c7d7ec',1.3)
    for i, layer in enumerate(layers):
        for j,y in enumerate(layer):
            result += circle(100+i*160,y,12,ORANGE if i==3 and j==0 else BLUE)
    return result + t(100,320,'Вход',17,MUTED,600,'middle') + t(340,320,'Скрытые слои',17,MUTED,600,'middle') + t(580,320,'Выход',17,MUTED,600,'middle')


def animal(wolf=False, snow=False):
    bg = '#e3eff9' if snow else '#e5eee0'
    fur = '#6e7885' if wolf else '#b28a64'
    s = rect(0,0,320,215,bg)
    if snow:
        for x,y in [(25,33),(83,56),(270,31),(238,74),(41,107),(288,130)]:
            s += circle(x,y,3,'#fff')
        s += '<path d="M0 166 Q80 137 160 167 T320 155 V215 H0Z" fill="#fff"/>'
    else:
        s += '<path d="M0 153 Q70 105 145 146 T320 133 V215 H0Z" fill="#a9c39b"/>'
    s += f'<path d="M80 164 L89 101 105 74 111 33 137 68 180 65 211 32 211 91 233 123 216 163 174 180 119 178Z" fill="{fur}" stroke="#455368" stroke-width="2"/>'
    s += '<path d="M112 105 Q137 91 153 112 L171 139 190 112 211 104 200 151 174 167 144 157Z" fill="#f3ede2"/>'
    s += circle(133,105,4,INK)+circle(191,104,4,INK)+'<path d="M157 135 Q171 126 183 135 L170 145Z" fill="#283444"/>'
    return s


def scene(kind, data):
    s = ''
    if kind == 'archive':
        s += rect(25,10,295,285,'#f3e5c9','#c9ad7d')
        s += t(48,47,'Метрическая книга',20,'#735738',700)
        for i in range(7):
            s += f'<path d="M48 {75+i*26} q35 -16 65 0 t65 -3 t92 2" fill="none" stroke="#8d7048" stroke-width="2" opacity=".8"/>'
        s += line(340,150,445,150,BLUE,3,True)
        s += box(465,65,260,170,'Распознавание',['Рукопись → текст','Учитывается почерк'])
        s += line(740,150,810,150,BLUE,3,True)
        s += box(830,65,260,170,'Поиск',['Фамилия, место, год','Переход к скану'],TEAL)
        s += t(25,318,'Курс поможет выбирать технологии ИИ и проверять их результаты.',20,MUTED)
    elif kind == 'timeline':
        years = [('1950','Тьюринг'),('1956','Дартмут'),('1980-е','Экспертные','системы'),('1997','Deep Blue'),('2012','AlexNet'),('2016','AlphaGo'),('2017','Transformer')]
        s += line(55,145,1045,145,'#b3c9e8',5,True)
        for i,entry in enumerate(years):
            x=70+i*155
            s += circle(x,145,11,ORANGE if i==6 else BLUE)
            s += t(x,108,entry[0],26,BLUE,750,'middle')
            s += t(x,189,list(entry[1:]),19,INK,600,'middle')
        s += t(45,285,'Возможности росли вместе с данными, вычислениями и алгоритмами.',22,MUTED)
    elif kind == 'sets':
        s += '<ellipse cx="310" cy="155" rx="285" ry="145" fill="#d9e7fa" stroke="#7ea5dc" stroke-width="2"/>'
        s += '<ellipse cx="344" cy="175" rx="208" ry="108" fill="#b9d1f2" stroke="#739bd5" stroke-width="2"/>'
        s += '<ellipse cx="374" cy="192" rx="133" ry="72" fill="#80ace6" stroke="#4d83c5" stroke-width="2"/>'
        s += t(70,80,'ИИ',23,BLUE,750)+t(165,143,'Машинное обучение',21,INK,650)+t(374,196,'Глубокое',20,INK,700,'middle')+t(374,220,'обучение',20,INK,700,'middle')
        s += box(640,36,440,92,'ИИ',['Область методов решения задач'])
        s += box(640,143,440,92,'Машинное обучение',['Закономерности извлекаются из данных'],TEAL)
        s += t(640,280,['Глубокие сети используют несколько','слоёв преобразований.'],20,MUTED)
    elif kind == 'metal':
        for i in range(3):
            x=22+i*360
            s += rect(x,15,330,170,'#c3cdd8','#9daab9')
            for k in range(12):
                s += line(x+8,26+k*13,x+320,26+k*13,'#abb8c5',1)
            if i:
                s += f'<path d="M{x+55} 98 l36 -15 25 12 30 -25 28 8 45 -22" fill="none" stroke="#6b4c42" stroke-width="{3+i}"/>'
            s += t(x+10,218,['Норма','Царапина','Трещина'][i],23,BLUE,700)
        s += t(25,282,'Разметка примеров → обучение классификатора → проверка нового снимка',22,MUTED,600)
    elif kind == 'network':
        s += network()+box(670,40,405,105,'Параметры',['Веса влияют на вклад сигнала'])
        s += box(670,163,405,115,'Слои',['Простые признаки → сочетания','→ представление объекта'],TEAL)
        s += t(670,315,'Глубокое обучение использует много слоёв.',17,MUTED)
    elif kind == 'numbers':
        s += t(22,28,'Пиксели',20,BLUE,700)
        values=[[.2,.3,.8,.9],[.1,.4,.7,.9],[.2,.3,.8,1],[.1,.2,.7,.9]]
        for row,vals in enumerate(values):
            for col,v in enumerate(vals):
                x,y=25+col*58,48+row*58
                shade=int(245-v*145)
                s += rect(x,y,54,54,f'rgb({shade},{shade+8},{min(255,shade+23)})',radius=3)
                s += t(x+27,y+34,str(v).replace('.',','),17,INK,600,'middle')
        s += line(270,157,365,157,BLUE,3,True)
        s += circle(470,155,73,'#dbe8fa','#91b2df')
        s += t(470,147,'Σ wᵢxᵢ + b',23,BLUE,700,'middle')+t(470,178,'активация',17,MUTED,500,'middle')
        s += line(550,157,645,157,BLUE,3,True)
        s += box(666,75,410,155,'Сигнал нейрона',['Входы умножаются на веса.','Активация меняет сумму.'],TEAL)
        s += t(25,312,'Числа условные. В реальной модели входов значительно больше.',17,MUTED)
    elif kind == 'train':
        for i,(h,b) in enumerate([('Пример',['Изображение','и метка']),('Прогноз',['Модель выдаёт','оценку']),('Ошибка',['Сравнение','с меткой']),('Обновление',['Изменение','параметров'])]):
            x=15+i*274
            s += box(x,65,245,145,h,b,TEAL if i==3 else BLUE)
            if i<3:s += line(x+248,137,x+270,137,BLUE,2,True)
        s += t(25,270,'Обучение меняет параметры. Инференс применяет готовую модель к новым данным.',21,MUTED)
        s += t(25,306,'С учителем — метки · Без учителя — структура данных · С подкреплением — награда',18,MUTED)
    elif kind == 'foundation':
        s += t(25,35,'Разнообразные данные',21,BLUE,700)
        for i,(label,col) in enumerate([('Текст','#dbe8fa'),('Изображения','#e0f0ea'),('Аудио','#ffeadc')]):
            y=52+i*69
            s += rect(25,y,238,53,col)+t(144,y+34,label,20,INK,650,'middle')
            s += line(270,y+26,380,137,BLUE,2,True)
        s += rect(395,65,278,145,'#dbe8fa','#a8c0e1')
        s += t(534,120,'Предобучение',23,BLUE,700,'middle')+t(534,155,'общие представления',17,MUTED,500,'middle')
        s += line(685,137,770,137,BLUE,3,True)
        s += box(787,40,300,100,'Адаптация',['Классификация'],TEAL)
        s += box(787,155,300,100,'Адаптация',['Генерация текста'],TEAL)
        s += t(25,308,'Фундаментальная модель служит основой для разных задач.',20,MUTED)
    elif kind == 'animals':
        wolf,snow=data
        s += '<g transform="translate(40 25)" data-editable data-image-box="0 0 320 215">'+animal(wolf,snow)+'</g>'
        s += t(40,270,'Волк' if wolf else 'Хаски',23,BLUE,700)
        s += t(430,72,'Что увидела модель?',27,INK,700)
        s += t(430,116,['Если волки в обучении чаще на снегу,','фон может стать ложной подсказкой.'],22,MUTED)
        s += box(430,180,625,94,'Проверка',['Меняем фон, сохраняя объект. Проверяем обе категории.'],TEAL)
        s += t(40,310,'Учебная иллюстрация · возможная ошибка классификатора',16,MUTED)
    elif kind == 'generate':
        s += box(15,35,490,105,'Распознать',['Изображение → метка «трамвай»'])
        s += box(15,158,490,105,'Создать',['Описание → новое изображение'],TEAL)
        s += '<g transform="translate(565 35)">'+rect(0,0,500,235,'#e4edf9')
        s += '<path d="M40 190h420M80 160h340v-83l-55-27H120L80 85Z" fill="#4879bc" stroke="#285389" stroke-width="3"/>'
        for x in [110,175,240,305]:
            s += rect(x,87,48,42,'#eaf3ff',radius=4)
        s += circle(135,164,18,INK)+circle(363,164,18,INK)+'</g>'
        s += t(565,306,'Учебная векторная иллюстрация',16,MUTED)
        s += t(15,308,'Также: музыка, видео, код',19,MUTED)
    elif kind == 'modal':
        s += rect(25,35,340,235,'#e0ecf9')
        s += '<path d="M40 240 130 110 210 200 275 120 350 240Z" fill="#6c94c1"/>'
        s += circle(280,82,24,'#eaa44f')
        s += t(48,70,'Изображение',22,BLUE,700)
        s += line(380,150,480,150,BLUE,3,True)+box(495,85,220,125,'Модель',['Общие признаки'])
        s += line(725,150,795,150,BLUE,3,True)+box(810,65,280,165,'Текст',['«Горы у озера…»','Описание сцены'],TEAL)
    elif kind == 'tokens':
        words=data
        for i,word in enumerate(words):
            x=25+i*245
            s += rect(x,35,220,65,'#dbe8fa' if i<len(words)-1 else '#ffe4d7')
            s += t(x+110,78,word,24,BLUE if i<len(words)-1 else ORANGE,700,'middle')
        s += t(25,160,'Следующий токен зависит от уже доступного контекста.',24,INK,650)
        s += t(25,205,'Учебные фрагменты и условные вероятности',18,MUTED)
        if words[0]=='Столица':
            labels=([('—',.62),('находится',.24),('стала',.14)] if len(words)==2 else
                    [('Москва',.76),('город',.15),('центр',.09)] if len(words)==3 else [('и',.45),('.',.31),(',',.24)])
        else:
            labels=([('взошла',.42),('сияла',.34),('плыли',.24)] if len(words)==2 else
                    [('луна',.48),('звезда',.32),('заря',.20)] if len(words)==3 else [('и',.45),('освещая',.31),('сквозь',.24)])
        for i,(label,p) in enumerate(labels):
            y=233+i*32
            s += t(25,y+18,label,17,MUTED)+rect(130,y,650*p,18,BLUE if i==0 else '#91b2df',radius=5)+t(145+650*p,y+17,f'{int(p*100)}%',16,MUTED)
    elif kind == 'study':
        s += t(25,31,'Доля вымышленных источников в выборке, %',22,INK,650)
        for i,(label,p) in enumerate([('GPT-3.5',55),('GPT-4',18)]):
            y=76+i*85
            s += t(25,y+32,label,21,INK,650)+rect(155,y,780,45,'#e9eef6',radius=5)
            s += rect(155,y,780*p/100,45,BLUE if i==0 else TEAL,radius=5)+t(170+780*p/100,y+31,str(p)+'%',23,INK,750)
        s += t(25,278,['84 обзора по 42 темам. 222 и 414 ссылки соответственно.','Результаты относятся к моделям и условиям исследования 2023 года.'],19,MUTED)
    elif kind == 'ecosystem':
        for i,(title,body) in enumerate([('Интерфейс',['Запрос пользователя']),('Модель',['Формирует ответ']),('Инструменты',['Поиск, расчёт, файлы'])]):
            x=15+i*365
            s += box(x,45,330,110,title,body,TEAL if i==2 else BLUE)
            if i<2:s += line(x+333,100,x+360,100,BLUE,2,True)
        s += t(20,205,'Чат-бот — диалоговый интерфейс. Приложение связывает модель с данными и действиями.',19,MUTED)
        s += t(20,245,'Россия · Сбер, Яндекс',21,BLUE,700)
        s += t(20,280,'Международные · OpenAI, Google, Anthropic, xAI, DeepSeek, Alibaba',20,INK,550)
    elif kind == 'agent':
        s += box(20,60,260,145,'Цель',['Собрать сведения','для проекта'])
        s += line(290,130,385,130,BLUE,3,True)+box(400,60,300,145,'План и действие',['Выбрать поиск','получить результаты'])
        s += line(710,130,795,130,BLUE,3,True)+box(810,60,280,145,'Проверка',['Оценить результат','и решить, что дальше'],TEAL)
        s += '<path d="M945 220 V260 H550 V217" fill="none" stroke="#6a91c6" stroke-width="3" marker-end="url(#scene-arrow)"/>'
        s += t(735,292,'Повтор при необходимости',17,MUTED,500,'middle')
    elif kind == 'tools':
        for i,(a,b) in enumerate([('Идеи','Генеративная модель'),('Источники','Поисковая система'),('Бюджет','Вычислительный инструмент'),('Решение','Человек')]):
            y=12+i*71
            s += rect(20,y,350,55,'#edf3fc')+t(39,y+35,a,23,BLUE,700)+line(390,y+27,460,y+27,BLUE,2,True)
            s += t(490,y+35,b,23,INK,600)
    elif kind == 'question':
        prompt,answer=data
        s += rect(20,18,1060,100,'#edf3fc')+t(44,76,prompt,24,INK,650)
        choices=QUIZZES.get(prompt, ['Предложить свой ответ','Обсудить объяснение'])
        for i,label in enumerate(choices):
            correct = 1 if prompt=='Модель заранее хранит весь будущий ответ?' else 0
            s += f'<g class="quiz-choice" role="button" tabindex="0" data-correct="{str(i==correct).lower()}">'
            s += rect(25,140+i*53,1050,43,'#f1f5fb',radius=7)+t(44,169+i*53,chr(1040+i)+'.  '+label,19,INK,550)+'</g>'
        s += t(25,319,'Выберите вариант и раскройте объяснение под схемой.',16,MUTED)
    elif kind == 'compare':
        for i,(h,b) in enumerate(data):
            s += box(20+i*540,35,510,190,h,b,TEAL if i else BLUE)
        if data[0][0]=='Правила':
            s += t(25,285,'Символическая экспертная система применяет правила к заданным фактам.',20,MUTED)
        else:
            s += t(25,285,'При обычном применении веса остаются фиксированными.',20,MUTED)
    elif kind == 'verify':
        s += box(20,15,1050,105,'Запись А',['Walters W. H., Wilder E. I. Fabrication and errors… Scientific Reports, 2023.'],BLUE)
        s += box(20,140,1050,105,'Запись Б',['Ivanov P. Neural Search Reliability. Journal of Synthetic Studies, 2022.'],ORANGE)
        s += t(25,290,'Проверьте DOI, журнал и авторов в независимом каталоге.',21,MUTED)
    return ('<div class="scene"><svg viewBox="0 0 1104 330" xmlns="http://www.w3.org/2000/svg" role="img">'
            '<defs><marker id="scene-arrow" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto">'
            '<path d="M0 0L8 4 0 8Z" fill="#2356a5"/></marker></defs>'+s+'</svg></div>')


SOURCES = {
    'Яндекс · Поиск по архивам': 'https://yandex.ru/archive/help',
    'IBM · Deep Blue': 'https://www.ibm.com/history/deep-blue',
    'Google DeepMind · AlphaGo': 'https://deepmind.google/research/alphago/',
    'Vaswani et al., 2017': 'https://arxiv.org/abs/1706.03762',
    'Walters & Wilder, 2023': 'https://doi.org/10.1038/s41598-023-41032-5',
    'Сбер · GigaChat': 'https://digital.sber.ru/ru/person/ai-in-sber',
    'Яндекс · Алиса': 'https://alice.yandex.ru/blog/2025/digest-may',
    'OpenAI': 'https://developers.openai.com/api/docs/models',
    'DeepSeek': 'https://www.deepseek.com/en/transparency/',
    'Google': 'https://ai.google/',
    'Anthropic': 'https://www.anthropic.com/',
    'xAI': 'https://x.ai/',
    'Alibaba': 'https://qwenlm.github.io/',
    'Тьюринг, 1950': 'https://doi.org/10.1093/mind/LIX.236.433',
    'Дартмутский семинар': 'https://web.cs.dartmouth.edu/news/2026/05/dartmouth-researchers-assess-agentic-ai',
    'AlexNet, 2012': 'https://papers.nips.cc/paper/2012/hash/c399862d3b9d6b76c8436e924a68c45b-Abstract.html',
}

QUIZZES = {
    'Как связать правило, классификацию и прогноз?': ['Порог толщины — правило, вид дефекта — класс, износ — прогноз.',
                                                      'Все три задачи решаются одинаковым способом.'],
    'Что проверить, если хаски на снегу распознан как волк?': ['Проверить разные сочетания животных и фонов.',
                                                               'Оценивать модель только на снежных пейзажах.'],
    'Модель заранее хранит весь будущий ответ?': ['Да, модель выбирает готовый текст целиком.',
                                                 'Нет, она последовательно выбирает токены.'],
    'Что поручить модели при подготовке проекта?': ['Идеи — модели, источники — поиску, бюджет — калькулятору.',
                                                   'Все решения, включая итоговое, принять автоматически.'],
}

# Title, visual, data, source labels, optional interactive stage labels.
SLIDES = [
 ('Как найти имя среди тысяч рукописных страниц?', 'archive', None, ['Яндекс · Поиск по архивам'], None),
 ('ИИ объединяет разные способы решения задач', 'sets', None, [], None),
 ('История ИИ меняла способы решения задач', 'timeline', None, ['Тьюринг, 1950','Дартмутский семинар','IBM · Deep Blue','AlexNet, 2012','Google DeepMind · AlphaGo','Vaswani et al., 2017'], None),
 ('Правила задаёт человек, примеры изучает модель', 'compare', [('Правила',['Если толщина ниже порога,','отметить отклонение.']),('Обучение',['Примеры с метками помогают','найти признаки дефекта.'])], [], None),
 ('Дефекты металла различаются по форме', 'metal', None, [], None),
 ('Проверьте выбор подхода', 'question', ('Как связать правило, классификацию и прогноз?','Порог толщины задаётся правилом. Вид дефекта определяет классификатор. Будущую величину износа можно прогнозировать.'), [], None),
 ('Изображение становится числовым входом', 'numbers', None, [], None),
 ('Слои сети преобразуют признаки', 'network', None, [], None),
 ('Обучение изменяет параметры модели', 'train', None, [], None),
 ('Инференс применяет изученные параметры', 'compare', [('Обучение',['Примеры, прогноз, ошибка,','обновление весов.']),('Применение',['Новый снимок → готовая модель','→ оценка класса.'])], [], None),
 ('Что модель выучила: животное или фон?', 'animals', (True,False), [], ['Волк','Хаски','Хаски на снегу']),
 ('Проверяйте модель на новых сочетаниях', 'question', ('Что проверить, если хаски на снегу распознан как волк?','Соберите разнообразные сочетания животных и фонов. Сравните ошибки по группам и проверьте обобщение на отложенных данных.'), [], None),
 ('Генеративная модель создаёт новый материал', 'generate', None, [], None),
 ('Фундаментальную модель можно адаптировать', 'foundation', None, [], None),
 ('Мультимодальная модель связывает виды данных', 'modal', None, [], None),
 ('Языковая модель выбирает следующий токен', 'tokens', ['Столица','России','—','Москва'], [], ['Контекст','Выбор','Продолжение']),
 ('Выбранный токен меняет продолжение', 'tokens', ['Над','городом','взошла','луна'], [], ['Контекст','Выбор','Продолжение']),
 ('Как формируется ответ?', 'question', ('Модель заранее хранит весь будущий ответ?','Она последовательно оценивает возможные токены с учётом контекста. Выбранный токен добавляется к последовательности.'), [], None),
 ('Правдоподобная ссылка требует проверки', 'verify', None, ['Walters & Wilder, 2023'], None),
 ('Исследование 2023 года выявило вымышленные ссылки', 'study', None, ['Walters & Wilder, 2023'], None),
 ('ИИ-сервис объединяет модель и инструменты', 'ecosystem', None, ['Сбер · GigaChat','Яндекс · Алиса','OpenAI','Google','Anthropic','xAI','DeepSeek','Alibaba'], None),
 ('Агент может выбирать последовательность действий', 'agent', None, [], None),
 ('Для проекта выбирайте инструмент под задачу', 'tools', None, [], None),
 ('Итоговая проверка выбора', 'question', ('Что поручить модели при подготовке проекта?','Модель помогает сформулировать идеи. Поиск находит требования. Калькулятор проверяет бюджет. Человек принимает итоговое решение.'), [], None),
]


def build():
    plan = {'title':'Как работает искусственный интеллект',
            'cover':{'lines':['Как работает','искусственный интеллект'], 'kind':'Курс · Основы использования ИИ · Лекция 1.1'},
            'closing':{'lines':['Почему одна модель даёт','ответы разного качества?'], 'kind':'Далее · 2.1 Промпт-инжиниринг и управление контекстом'},
            'slides':[]}
    for i,(title,kind,data,refs,steps) in enumerate(SLIDES):
        spec={'title':title,'kicker':f'Лекция 1.1 · {i+1:02d}', 'lead':f'VISUAL_{i}'}
        if steps:spec['steps']=steps
        plan['slides'].append(spec)
    html=document_html(plan, ROOT)
    for i,(_,kind,data,refs,steps) in enumerate(SLIDES):
        if steps and kind=='animals':
            visual=''.join(f'<div class="scene-layer" data-from="{j}" data-until="{j}">'+scene(kind,d)+
                           '</div>' for j,d in enumerate([(True,False),(False,False),(False,True)]))
        elif steps and kind=='tokens':
            visual=''.join(f'<div class="scene-layer" data-from="{j}" data-until="{j}">'+scene(kind,data[:min(len(data),j+2)])+
                           '</div>' for j in range(len(steps)))
        else:
            visual=scene(kind,data)
        art_number=count()
        visual=re.sub(r'<svg\b.*?</svg>',
                      lambda m: m.group().replace('scene-arrow',f'scene-arrow-{i}-{next(art_number)}'),
                      visual,flags=re.S)
        if steps:
            visual='<div class="scene-stack">'+visual+'</div>'
        refs_html=' · '.join(f'<a href="{escape(SOURCES[r],quote=True)}" target="_blank" rel="noopener">{escape(r)}</a>' for r in refs)
        if refs_html:visual+='<p class="scene-source">Источник: '+refs_html+'</p>'
        if kind=='question':
            visual+='<details class="pilot-answer"><summary>Показать объяснение</summary><p>'+escape(data[1])+'</p></details>'
        if kind=='verify':
            visual+='<details class="pilot-answer"><summary>Результат проверки</summary><p>А — реальная статья с DOI 10.1038/s41598-023-41032-5. Б — учебная вымышленная запись.</p></details>'
        html=html.replace(f'<p class="lead">VISUAL_{i}</p>',visual)
    css='''<style>
    .slide-header h2{font-size:37px;letter-spacing:-.025em}
    .content{inset:174px 88px 87px}
    .scene{width:100%;height:330px;flex:none}
    .scene svg{width:100%;height:100%;overflow:visible;font-family:Inter,Arial,sans-serif}
    .scene-source{font-size:14px;color:#526681;line-height:1.35;max-width:1080px}
    .scene-stack{position:relative;height:330px;flex:none}
    .scene-layer{position:absolute;inset:0}
    .scene-question{font:600 22px Inter,Arial,sans-serif;color:#2356a5;background:#f2f6fc;padding:14px 20px;border-radius:12px}
    .scene-question summary{cursor:pointer}.scene-question p{font-size:19px;color:#263957;margin-top:8px;font-weight:450}
    .pilot-answer{margin-top:-6px;padding:8px 14px;border-radius:8px;background:#edf3fc;color:#2356a5;font-size:17px}
    .pilot-answer summary{cursor:pointer;font-weight:650}.pilot-answer p{margin-top:5px;color:#263957}
    .cover-art{position:absolute;right:75px;top:40px;width:420px;height:230px}
    .cover-subtitle{position:absolute;left:88px;bottom:140px;font-size:23px;color:#526681}
    .quiz-choice{cursor:pointer;outline:none}.quiz-choice:hover rect,.quiz-choice:focus rect{stroke:#2356a5;stroke-width:2}
    .quiz-choice.correct rect{fill:#d7efe5;stroke:#087d77;stroke-width:2}
    .quiz-choice.incorrect rect{fill:#ffe6da;stroke:#d84b19;stroke-width:2}
    .cover h1,.closing h2{font-size:65px!important}
    </style>'''
    html=html.replace('</head>',css+'</head>')
    art='<svg class="cover-art" viewBox="0 0 420 230" aria-hidden="true">'
    for x in (45,140,235,330):
        for y in (35,105,175):
            if x<330:
                for yy in (35,105,175):art+=line(x,y,x+95,yy,'#a8c2e6',1.5)
    for x in (45,140,235,330):
        for y in (35,105,175):art+=circle(x,y,9,ORANGE if x==330 and y==105 else BLUE)
    art+='</svg>'
    html=html.replace('<section class="slide cover"', '<section class="slide cover"',1)
    cover_end=html.find('</section>')
    html=html[:cover_end]+art+'<p class="cover-subtitle">От первых алгоритмов до генеративных моделей</p>'+html[cover_end:]
    quiz_script='''<script>
    document.addEventListener('click',choose);
    document.addEventListener('keydown',e=>{if((e.key==='Enter'||e.key===' ')&&e.target.closest('.quiz-choice')){e.preventDefault();choose(e);}});
    function choose(e){const c=e.target.closest('.quiz-choice');if(!c)return;
      const section=c.closest('section');section.querySelectorAll('.quiz-choice').forEach(x=>x.classList.remove('correct','incorrect'));
      c.classList.add(c.dataset.correct==='true'?'correct':'incorrect');
      const answer=section.querySelector('.pilot-answer');if(answer){answer.open=true;answer.querySelector('summary').textContent=c.dataset.correct==='true'?'Верно · объяснение':'Попробуйте ещё раз · объяснение';}
    }
    </script>'''
    html=html.replace('</body>',quiz_script+'</body>')
    target=ROOT/'presentations'/'lecture_1_1'/'index.html'
    target.parent.mkdir(parents=True,exist_ok=True)
    if target.exists() and '--replace' not in sys.argv:
        raise SystemExit('Пилот уже существует. Удалите или сохраните его вручную перед сборкой.')
    target.write_text(annotate(html),encoding='utf-8')
    print(target)


if __name__=='__main__':
    build()
