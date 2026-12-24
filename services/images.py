"""Validate uploaded images and keep their original raster bytes."""
from io import BytesIO
import re
import xml.etree.ElementTree as ET
import uuid

from PIL import Image

Image.MAX_IMAGE_PIXELS = 40_000_000
FORMATS = {'PNG': 'png', 'JPEG': 'jpg', 'WEBP': 'webp', 'GIF': 'gif'}
SVG_TAGS = {'svg', 'g', 'path', 'rect', 'circle', 'ellipse', 'line', 'polyline', 'polygon', 'text', 'tspan', 'title', 'desc'}
SVG_ATTRS = {'viewBox', 'width', 'height', 'x', 'y', 'x1', 'x2', 'y1', 'y2', 'cx', 'cy', 'r', 'rx', 'ry',
             'd', 'points', 'fill', 'stroke', 'stroke-width', 'stroke-linecap', 'stroke-linejoin',
             'opacity', 'fill-opacity', 'stroke-opacity', 'transform', 'font-size', 'font-family', 'text-anchor'}


def validate(data):
    if not data or len(data) > 15 * 1024 * 1024:
        raise ValueError('Размер изображения должен быть до 15 МБ')
    if data.lstrip().startswith((b'<svg', b'<?xml')):
        if b'<!' in data or b'<?' in data.replace(b'<?xml', b'', 1):
            raise ValueError('Недопустимый SVG')
        try:
            root = ET.fromstring(data)
        except ET.ParseError as exc:
            raise ValueError('Некорректный SVG') from exc
        for el in root.iter():
            tag = el.tag.removeprefix('{http://www.w3.org/2000/svg}')
            if tag not in SVG_TAGS:
                raise ValueError('SVG содержит неподдерживаемые элементы')
            for key, value in el.attrib.items():
                if key not in SVG_ATTRS or re.search(r'url\s*\(|[<>]|(?:https?|data|javascript):', value, re.I):
                    raise ValueError('SVG содержит небезопасные атрибуты')
        if root.tag.removeprefix('{http://www.w3.org/2000/svg}') != 'svg':
            raise ValueError('Некорректный SVG')
        return 'svg', ET.tostring(root, encoding='utf-8')
    try:
        with Image.open(BytesIO(data)) as image:
            fmt = image.format
            if image.width * image.height > Image.MAX_IMAGE_PIXELS:
                raise ValueError('Изображение слишком велико')
            image.verify()
        if fmt not in FORMATS:
            raise ValueError('Поддерживаются PNG, JPEG, WEBP, GIF и SVG')
        return FORMATS[fmt], data
    except Exception as exc:
        raise ValueError('Файл не является поддерживаемым изображением') from exc


def store(storage, lecture_id, data):
    ext, safe = validate(data)
    name = uuid.uuid4().hex + '.' + ext
    storage.atomic_write(storage.child(storage.folder(lecture_id), 'assets', name), safe)
    return 'assets/' + name
