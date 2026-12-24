"""Render structured panel content for an interactive HTML presentation."""

import base64
from collections.abc import Callable, Mapping
from html import escape
from math import isfinite
from pathlib import Path
from typing import Any


PhaseAttributes = Callable[[Mapping[str, Any], str], str]

PANEL_TYPES = ("dialogue", "cards", "table", "code", "map", "branch", "question", "image")
DIALOGUE_SIDES = ("request", "answer", "source")
CARD_TONES = ("plain", "warm", "blue")
IMAGE_MIMES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
}


def _text(item: Mapping[str, Any], key: str, *, optional: bool = False) -> str:
    value = item.get(key, "") if optional else item.get(key)
    if not isinstance(value, str) or (not optional and not value.strip()):
        raise ValueError(f"{key} must be a{' non-empty' if not optional else ''} string")
    return escape(value)


def _list(item: Mapping[str, Any], key: str) -> list:
    value = item.get(key)
    if not isinstance(value, list):
        raise ValueError(f"{key} must be a list")
    return value


def _objects(item: Mapping[str, Any], key: str) -> list[Mapping[str, Any]]:
    values = _list(item, key)
    if not all(isinstance(value, Mapping) for value in values):
        raise ValueError(f"{key} must contain objects")
    return values


def _choice(value: Any, choices: tuple[str, ...], field: str) -> str:
    if value not in choices:
        raise ValueError(f"{field} must be one of {', '.join(choices)}")
    return value


def _dialogue(panel: Mapping[str, Any], phase_attrs: PhaseAttributes) -> str:
    output = ['<div class="lecture-dialogue">']
    for item in _objects(panel, "items"):
        side = _choice(item.get("side"), DIALOGUE_SIDES, "dialogue side")
        attrs = phase_attrs(item, f"lecture-dialogue-item lecture-dialogue-item--{side}")
        output.append(
            f'<article{attrs}><h4 class="lecture-dialogue-speaker">{_text(item, "speaker")}</h4>'
            f'<p>{_text(item, "text")}</p></article>'
        )
    output.append("</div>")
    return "\n".join(output)


def _card(item: Mapping[str, Any], phase_attrs: PhaseAttributes) -> str:
    tone = _choice(item.get("tone", "plain"), CARD_TONES, "card tone")
    attrs = phase_attrs(item, f"lecture-card lecture-card--{tone}")
    title = _text(item, "title")
    text = _text(item, "text", optional=True)
    description = f"<p>{text}</p>" if text else ""
    return f"<article{attrs}><h4>{title}</h4>{description}</article>"


def _cards(panel: Mapping[str, Any], phase_attrs: PhaseAttributes) -> str:
    items = _objects(panel, "items")
    columns = panel.get("columns", min(2, max(1, len(items))))
    if type(columns) is not int or not 1 <= columns <= 3:
        raise ValueError("cards columns must be an integer from 1 to 3")
    cards = "\n".join(_card(item, phase_attrs) for item in items)
    return f'<div class="lecture-cards" style="--lecture-columns:{columns}">\n{cards}\n</div>'


def _cell(value: Any) -> str:
    if isinstance(value, str):
        return escape(value)
    if type(value) is int or (type(value) is float and isfinite(value)):
        return str(value)
    raise ValueError("table cells must be strings or finite numbers")


def _table(panel: Mapping[str, Any], phase_attrs: PhaseAttributes) -> str:
    headers = _list(panel, "headers")
    if not headers or not all(isinstance(header, str) and header.strip() for header in headers):
        raise ValueError("table headers must contain non-empty strings")
    header_cells = "".join(f'<th scope="col">{escape(header)}</th>' for header in headers)
    output = [
        '<div class="lecture-table-scroll"><table class="lecture-table">',
        f"<thead><tr>{header_cells}</tr></thead><tbody>",
    ]
    for row in _objects(panel, "rows"):
        values = _list(row, "cells")
        if len(values) != len(headers):
            raise ValueError("each table row must have one cell per header")
        attrs = phase_attrs(row, "lecture-table-row")
        if "focus" in row:
            focus = row["focus"]
            if type(focus) is not int or focus < 0:
                raise ValueError("table row focus must be a non-negative phase index")
            attrs += f' data-focus-phase="{focus}"'
        cells = "".join(f"<td>{_cell(value)}</td>" for value in values)
        output.append(f"<tr{attrs}>{cells}</tr>")
    output.append("</tbody></table></div>")
    return "\n".join(output)


def _code(panel: Mapping[str, Any]) -> str:
    description = _text(panel, "description", optional=True)
    filename = _text(panel, "filename", optional=True)
    output = []
    if description:
        output.append(f'<p class="lecture-code-description">{description}</p>')
    if filename:
        output.append(f'<p class="lecture-code-filename">{filename}</p>')
    output.append(f'<pre class="lecture-code"><code>{_text(panel, "text")}</code></pre>')
    return "\n".join(output)


def _percent(point: Mapping[str, Any], axis: str) -> str:
    value = point.get(axis)
    if type(value) not in (int, float) or not 0 <= value <= 100 or not isfinite(value):
        raise ValueError(f"map {axis} must be a number from 0 to 100")
    return str(value)


def _plot_point(label: str, x: str, y: str, class_name: str, attrs: str = "") -> str:
    return (
        f'<span class="{class_name}"{attrs} style="--map-x:{x}%;--map-y:{y}%">'
        f'<span class="panel-map-label"{" data-map-point-label" if attrs else ""}>{label}</span></span>'
    )


def _map(panel: Mapping[str, Any], uid: str) -> str:
    anchor = panel.get("anchor")
    items = _objects(panel, "items")
    if not isinstance(anchor, Mapping) or not items:
        raise ValueError("map requires an anchor and at least one selectable point")
    if not isinstance(uid, str) or not uid or any(character.isspace() for character in uid):
        raise ValueError("map uid must be a non-empty ID without whitespace")
    group = escape(f"{uid}-choice")
    anchor_label = _text(anchor, "label")
    coordinates = [
        (_text(item, "label"), _percent(item, "x"), _percent(item, "y"),
         _text(item, "detail", optional=True))
        for item in items
    ]
    first_label, first_x, first_y, first_detail = coordinates[0]
    output = [
        '<div class="panel-map" data-panel-map>',
        f'<div class="panel-map-plot" role="img" aria-label="Карта. Опорная точка «{anchor_label}»">',
        _plot_point(anchor_label, _percent(anchor, "x"), _percent(anchor, "y"), "panel-map-anchor"),
        _plot_point(first_label, first_x, first_y, "panel-map-point", " data-map-point"),
        '</div><fieldset class="panel-map-options"><legend>Выберите точку</legend>',
    ]
    for index, (label, x, y, detail) in enumerate(coordinates):
        ident = escape(f"{uid}-option-{index}")
        checked = " checked" if index == 0 else ""
        output.append(
            f'<label class="panel-map-option" for="{ident}"><input type="radio" id="{ident}" '
            f'name="{group}" value="{index}" data-map-x="{x}" data-map-y="{y}" '
            f'data-map-label="{label}" data-map-detail="{detail}"{checked}><span>{label}</span></label>'
        )
    output.extend([
        "</fieldset>",
        f'<p class="panel-map-caption" data-map-caption aria-live="polite">{first_detail or first_label}</p>',
        "</div>",
    ])
    return "\n".join(output)


def _branch(panel: Mapping[str, Any], phase_attrs: PhaseAttributes) -> str:
    decision = panel.get("decision")
    if isinstance(decision, Mapping):
        label = _text(decision, "label")
    else:
        label = _text(panel, "decision")
    choices = _objects(panel, "items")
    if len(choices) != 2:
        raise ValueError("branch requires exactly two cards")
    cards = "\n".join(_card(item, phase_attrs) for item in choices)
    return (
        f'<div class="lecture-branch"><p class="lecture-branch-decision">{label}</p>\n'
        f'<div class="lecture-branch-options">\n{cards}\n</div></div>'
    )


def _question(panel: Mapping[str, Any]) -> str:
    prompt = _text(panel, "prompt")
    answer = _text(panel, "answer")
    label = _text(panel, "label", optional=True) or "Показать ответ"
    return (
        f'<p class="question-prompt">{prompt}</p>'
        f'<details class="question-answer"><summary>{label}</summary><p>{answer}</p></details>'
    )


def _image(panel: Mapping[str, Any], asset_dir: Path) -> str:
    source = panel.get("path")
    if not isinstance(source, str) or not source.strip() or Path(source).is_absolute():
        raise ValueError("image path must be relative to the presentation plan")
    path = (asset_dir / source).resolve()
    if not path.is_relative_to(asset_dir):
        raise ValueError("image file must be inside the presentation plan directory")
    mime = IMAGE_MIMES.get(path.suffix.lower())
    if not mime:
        raise ValueError("image must be PNG, JPEG, WebP or GIF")
    alt = _text(panel, "alt")
    caption = _text(panel, "caption", optional=True)
    label = f"<figcaption>{caption}</figcaption>" if caption else ""
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f'<figure class="image-panel"><img src="data:{mime};base64,{payload}" alt="{alt}">{label}</figure>'


def render_panel(panel: Mapping[str, Any], phase_attrs: PhaseAttributes, *, uid: str, asset_dir: Path) -> str:
    """Render a panel using the caller's trusted phase-attribute formatter."""
    if not isinstance(panel, Mapping):
        raise ValueError("panel must be an object")
    kind = _choice(panel.get("type"), PANEL_TYPES, "panel type")
    attrs = phase_attrs(panel, f"lecture-panel lecture-panel--{kind}")
    title = _text(panel, "title", optional=True)
    heading = f'<h3 class="lecture-panel-title">{title}</h3>\n' if title else ""
    if kind == "code":
        content = _code(panel)
    elif kind == "map":
        content = _map(panel, uid)
    elif kind == "question":
        content = _question(panel)
    elif kind == "image":
        content = _image(panel, asset_dir)
    else:
        renderer = {"dialogue": _dialogue, "cards": _cards, "table": _table, "branch": _branch}[kind]
        content = renderer(panel, phase_attrs)
    return f"<section{attrs}>\n{heading}{content}\n</section>"
