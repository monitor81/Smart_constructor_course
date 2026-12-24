#!/usr/bin/env python3
"""Build a self-contained interactive HTML presentation from a JSON plan."""
from argparse import ArgumentParser
import base64
from html import escape
import json
from pathlib import Path
import re
import sys
import tempfile

from panels import render_panel


ASSETS = Path(__file__).resolve().parents[1] / "assets"
ICONS = {"file", "checklist", "clock", "search", "image", "cloud", "rain", "code", "chat", "chunks", "database"}


def text(value):
    if not isinstance(value, str):
        raise ValueError(f"Expected a string, got {type(value).__name__}.")
    return escape(value)


def integer(value, key):
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{key} must be a nonnegative integer.")
    return value


def phase_attrs(item, class_name):
    start = integer(item.get("from", 0), "from")
    attrs = [f'class="{text(class_name)}"', f'data-from="{start}"']
    if "until" in item:
        end = integer(item["until"], "until")
        if end < start:
            raise ValueError("until comes before from.")
        attrs.append(f'data-until="{end}"')
    if "delay" in item:
        delay = integer(item["delay"], "delay")
        attrs.append(f'style="--reveal-delay:{delay}ms"')
    if "hold_ms" in item:
        attrs.append(f'data-hold-ms="{integer(item["hold_ms"], "hold_ms")}"')
    if start:
        attrs[0] = f'class="{text(class_name)} phase-off"'
        attrs.append('aria-hidden="true"')
    return " " + " ".join(attrs)


def validate_phases(value, count):
    if isinstance(value, list):
        for entry in value:
            validate_phases(entry, count)
    elif isinstance(value, dict):
        for key, entry in value.items():
            if key in {"from", "until", "focus"} and integer(entry, key) >= count:
                raise ValueError(f"{key}={entry}: the slide has only {count} stages.")
            if isinstance(entry, (dict, list)):
                validate_phases(entry, count)


def icon(name):
    if name not in ICONS and name not in {"back", "next", "replay", "full"}:
        raise ValueError(f"Unknown icon: {name}")
    return (
        '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">'
        f'<use href="#icon-{name}"/></svg>'
    )


def flow_html(nodes):
    if not nodes:
        return ""
    if len(nodes) > 5:
        raise ValueError("Split flows with more than five visible slots into two slides.")
    cards = []
    for index, node in enumerate(nodes):
        arrow = '<span class="flow-arrow" aria-hidden="true"></span>' if index else ""
        symbol = icon(node["icon"]) if node.get("icon") else ""
        description = f'<p>{text(node["text"])}</p>' if node.get("text") else ""
        tone = node.get("tone", "plain")
        if tone not in {"plain", "warm", "blue"}:
            raise ValueError(f"Unknown flow tone: {tone}")
        attrs = phase_attrs(node, f"flow-node tone-{tone}")
        cards.append(f"<div{attrs}>{arrow}{symbol}<div><h3>{text(node['title'])}</h3>{description}</div></div>")
    return '<div class="lecture-flow" role="group" aria-label="Схема">' + "".join(cards) + "</div>"


def stack_html(sidebar, layers):
    names = [entry["id"] for entry in layers]
    active = sidebar["active"]
    if active not in names:
        raise ValueError(f"Active layer {active!r} is missing from layers.")
    shown = layers[:names.index(active) + 1]
    if len(shown) > 10:
        raise ValueError("The reference pyramid fits up to ten rows, including the base.")
    rows = []
    bottom_y = 183 + (len(shown) - 1) * 18
    for index, entry in enumerate(shown):
        y = bottom_y - index * 36
        current = entry["id"] == active
        face, side, top, stroke, badge = (
            ("#1e50a0", "#153b78", "#5880bc", "#1e50a0", "#f94b00")
            if current else ("#f8fbff", "#c4d5eb", "#eaf2fe", "#8da6c9", "#e4edf9")
        )
        selected = " active" if current else ""
        rows.append(
            f'<g><path d="M349 {y}l20 -10v36l-20 10z" fill="{side}" stroke="{stroke}"/>'
            f'<path d="M17 {y}l20 -10h332l-20 10z" fill="{top}" stroke="{stroke}"/>'
            f'<rect x="17" y="{y}" width="332" height="36" fill="{face}" stroke="{stroke}"/>'
            f'<circle cx="42" cy="{y+18}" r="11" fill="{badge}"/>'
            f'<text class="tier-index{selected}" x="42" y="{y+22.5}">{text(entry.get("badge", entry["id"]))}</text>'
            f'<text class="tier-title{selected}" x="64" y="{y+23.5}">{text(entry["title"])}</text></g>'
        )
    label = text(sidebar.get("label", "Модель и обвязка"))
    active_title = text(shown[-1]["title"])
    return (
        f'<aside class="tower-stage"><p class="label">{label}</p>'
        f'<svg viewBox="0 0 386 401" xmlns="http://www.w3.org/2000/svg" aria-label="{label}. Текущий слой: {active_title}" role="img">'
        + "".join(rows) + "</svg></aside>"
    )


def preview_html(sidebar):
    states = []
    for item in sidebar["items"]:
        heading = f'<h3>{text(item["filename"])}</h3>' if item.get("filename") else ""
        format_name = f'<strong>{text(item["format"])}.</strong> ' if item.get("format") else ""
        caption = f'<p class="preview-caption">{text(item["caption"])}</p>' if item.get("caption") else ""
        states.append(
            f'<article{phase_attrs(item, "file-state")}>'
            f'<p class="preview-definition">{format_name}{text(item["description"])}</p>'
            f'{heading}<pre><code>{text(item["text"])}</code></pre>{caption}</article>'
        )
    return (
        '<aside class="panel-sidebar"><p class="label">'
        + text(sidebar.get("label", "Пример файла")) + '</p><div class="preview-stack">'
        + "".join(states) + "</div></aside>"
    )


def content_slide(spec, number, layers, asset_dir):
    title = text(spec["title"])
    tabs = spec.get("steps") or []
    if not isinstance(tabs, list):
        raise ValueError("steps must be a list of labels.")
    count = max(1, len(tabs))
    validate_phases(spec, count)
    ident = f"slide-{number}"
    classes = "content"
    right_html = ""
    if spec.get("sidebar"):
        classes += " with-sidebar"
        sidebar = spec["sidebar"]
        if sidebar["type"] == "layers":
            right_html = stack_html(sidebar, layers)
        elif sidebar["type"] == "preview":
            right_html = preview_html(sidebar)
        else:
            raise ValueError(f"Unknown sidebar type: {sidebar['type']}")
    tab_bar = ""
    if tabs:
        buttons = [
            f'<button type="button" data-go-step="{i}">{text(label)}</button>'
            for i, label in enumerate(tabs)
        ]
        tab_bar = '<nav class="phase-tabs" aria-label="Этапы слайда">' + "".join(buttons) + "</nav>"
    kicker = f'<p class="kicker">{text(spec["kicker"])}</p>' if spec.get("kicker") else ""
    lead = f'<p class="lead">{text(spec["lead"])}</p>' if spec.get("lead") else ""
    body = "".join(
        render_panel(panel, phase_attrs, uid=f"{ident}-panel-{i}", asset_dir=asset_dir)
        for i, panel in enumerate(spec.get("panels", []), 1)
    )
    panels = f'<div class="lecture-panels">{body}</div>' if body else ""
    notes = "".join(
        f'<p{phase_attrs(note, "lecture-note")}>{text(note["text"])}</p>'
        for note in spec.get("notes", [])
    )
    notes_html = f'<div class="lecture-notes">{notes}</div>' if notes else ""
    intro_ms = integer(spec["intro_ms"], "intro_ms") if "intro_ms" in spec else None
    intro = f' data-intro-delay="{intro_ms}"' if intro_ms is not None else ""
    return f'''<section class="slide" data-title="{title}" data-step-count="{count}" aria-labelledby="{ident}-title"{intro} hidden>
  <header class="slide-header">{kicker}<h2 id="{ident}-title">{title}</h2>{tab_bar}</header>
  <div class="{classes}">
    <div class="lecture-main">{lead}{flow_html(spec.get("flow", []))}{panels}{notes_html}</div>
    {right_html}
  </div>
  <span class="slide-number" aria-hidden="true">{number:02d}</span>
</section>
'''


def title_slide(plan, closing_number=None):
    closing = closing_number is not None
    options = plan.get("closing", {}) if closing else plan.get("cover", {})
    lines = options.get("lines") or ([plan["title"]])
    if not isinstance(lines, list):
        raise ValueError("cover.lines and closing.lines must be arrays.")
    ident = "closing-title" if closing else "cover-title"
    klass = "closing" if closing else "cover"
    tag = "h2" if closing else "h1"
    footer = f'<span class="slide-number" aria-hidden="true">{closing_number:02d}</span>' if closing else ""
    name = plan.get("presenter")
    speaker = f'<p class="cover-name">{text(name)}</p>' if name else ""
    kind = text(options.get("kind", ""))
    label = f'<p class="cover-kind">{kind}</p>' if kind else ""
    hidden = " hidden" if closing else ""
    return (
        f'<section class="slide {klass}" aria-labelledby="{ident}" data-step-count="1"{hidden}>'
        f'<{tag} id="{ident}">' + "<br>".join(map(text, lines))
        + f'</{tag}>{speaker}{label}{footer}</section>\n'
    )


def encode_asset(name):
    return base64.b64encode((ASSETS / name).read_bytes()).decode("ascii")


def document_html(plan, asset_dir):
    slides = plan["slides"]
    if not isinstance(slides, list) or not slides:
        raise ValueError("slides must contain at least one content slide.")
    title = text(plan["title"])
    has_cover = plan.get("cover", {}) is not False
    has_closing = bool(plan.get("closing"))
    count = len(slides) + has_cover + has_closing
    layers = plan.get("layers", [])
    ids = [row["id"] for row in layers]
    if any(not isinstance(key, str) for key in ids) or len(set(ids)) != len(ids):
        raise ValueError("Layer IDs must be unique strings.")
    content = title_slide(plan) if has_cover else ""
    content += "".join(
        content_slide(spec, number, layers, asset_dir)
        for number, spec in enumerate(slides, 1 + has_cover)
    )
    if has_closing:
        content += title_slide(plan, count)
    assets = f'@font-face{{font-family:Inter;src:url("data:font/ttf;base64,{encode_asset("Inter.ttf")}") format("truetype");font-weight:100 900;font-display:swap}}'
    css = (ASSETS / "deck.css").read_text(encoding="utf-8")
    runtime = (ASSETS / "runtime.js").read_text(encoding="utf-8")
    icons = (ASSETS / "icons.svg").read_text(encoding="utf-8")
    license = (ASSETS / "Inter-OFL.txt").read_text(encoding="utf-8")
    next_icon, prev_icon, restart_icon, full_icon = (icon(n) for n in ("next", "back", "replay", "full"))
    return f'''<!doctype html>
<html lang="ru">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<!-- Embedded Inter is distributed under the following license.
{license}
-->
<style>
{css}
{assets}
</style>
</head>
<body>
{icons}
<div id="viewport"><main id="deck" aria-label="{title}">
{content}
</main></div>
<nav class="toolbar" aria-label="Управление показом">
  <progress id="progress" value="1" max="{count}" aria-label="Ход показа"></progress>
  <button type="button" id="prev" aria-label="Предыдущий шаг" title="Предыдущий шаг (←)">{prev_icon}</button>
  <div class="counter"><span id="position">1 / {count}</span><span id="step-position" hidden></span></div>
  <button type="button" id="next" aria-label="Следующий шаг" title="Следующий шаг (→)">{next_icon}</button>
  <button type="button" id="restart" aria-label="Повторить слайд" title="Повторить слайд (R)">{restart_icon}</button>
  <button type="button" id="play" hidden aria-pressed="false" aria-label="Автопоказ схемы" title="Воспроизвести схему">
    <svg class="icon play-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m8 5 12 7-12 7z"/></svg>
    <svg class="icon pause-icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5v14m6-14v14"/></svg>
    <span class="control-text">Автопоказ схемы</span>
  </button>
  <button type="button" id="fullscreen" aria-label="На весь экран" title="На весь экран (F)">{full_icon}</button>
</nav>
<div id="announce" class="visually-hidden deck-live" aria-live="polite"></div>
<script>
{runtime}
</script>
</body>
</html>
'''


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--plan", type=Path, required=True, help="UTF-8 JSON presentation plan")
    parser.add_argument("--out", type=Path, required=True, help="Destination .html file")
    parser.add_argument("--force", action="store_true", help="Replace an existing output file")
    args = parser.parse_args()
    if args.out.suffix.lower() != ".html":
        parser.error("--out must end in .html.")
    if args.out.resolve() == args.plan.resolve():
        parser.error("Use a separate output file.")
    try:
        plan = json.loads(args.plan.read_text(encoding="utf-8"))
        html = document_html(plan, args.plan.resolve().parent)
        if args.force:
            with tempfile.NamedTemporaryFile(
                dir=args.out.parent, mode="w", encoding="utf-8", delete=False
            ) as file:
                temp = Path(file.name)
                file.write(html)
            try:
                temp.replace(args.out)
            finally:
                temp.unlink(missing_ok=True)
        else:
            with args.out.open("x", encoding="utf-8") as file:
                file.write(html)
    except (OSError, ValueError, KeyError, TypeError) as error:
        print(f"Cannot build presentation: {error}", file=sys.stderr)
        return 1
    print(args.out.resolve())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
