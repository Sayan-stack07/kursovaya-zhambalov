from __future__ import annotations

import io
import math
import textwrap

import matplotlib

matplotlib.use("Agg")

from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Circle, FancyArrowPatch

ROUTE_COLOR = "#c0392b"
EDGE_COLOR = "#b8c2cc"
VERTEX_COLOR = "#1f4e79"
TEXT_COLOR = "#1c2833"


def _positions(vertices):
    if vertices and all(
        vertex.get("x") is not None and vertex.get("y") is not None
        for vertex in vertices
    ):
        xs = [float(vertex["x"]) for vertex in vertices]
        ys = [float(vertex["y"]) for vertex in vertices]
    else:
        count = max(len(vertices), 1)
        xs = [math.cos(2 * math.pi * index / count) for index in range(count)]
        ys = [math.sin(2 * math.pi * index / count) for index in range(count)]

    min_x, max_x = min(xs), max(xs)
    min_y, max_y = min(ys), max(ys)
    span_x = max_x - min_x or 1.0
    span_y = max_y - min_y or 1.0
    scale = max(span_x, span_y)
    return [
        (
            0.5 + (x - (min_x + max_x) / 2) / scale * 0.8,
            0.5 + (y - (min_y + max_y) / 2) / scale * 0.8,
        )
        for x, y in zip(xs, ys)
    ]


def _shorten(start, end, radius):
    (x1, y1), (x2, y2) = start, end
    length = math.hypot(x2 - x1, y2 - y1) or 1.0
    dx, dy = (x2 - x1) / length, (y2 - y1) / length
    return (x1 + dx * radius, y1 + dy * radius), (x2 - dx * radius, y2 - dy * radius)


def _label_point(start, end, t=0.5, distance=0.018):
    (x1, y1), (x2, y2) = start, end
    length = math.hypot(x2 - x1, y2 - y1) or 1.0
    dx, dy = (x2 - x1) / length, (y2 - y1) / length
    return (
        x1 + (x2 - x1) * t - dy * distance,
        y1 + (y2 - y1) * t + dx * distance,
    )


def _label_rect(x, y, width, height):
    return (x - width / 2, y - height / 2, x + width / 2, y + height / 2)


def _rects_overlap(first, second, pad=0.008):
    return not (
        first[2] + pad < second[0]
        or second[2] + pad < first[0]
        or first[3] + pad < second[1]
        or second[3] + pad < first[1]
    )


def _place_label(text, start, end, occupied, char_width=0.0085, height=0.022):
    width = max(char_width * len(text), 0.02)
    best = None
    for t in (0.5, 0.4, 0.6, 0.32, 0.68):
        for side in (1, -1):
            for distance in (0.022, 0.036):
                x, y = _label_point(start, end, t, side * distance)
                rect = _label_rect(x, y, width, height)
                score = sum(_rects_overlap(rect, other) for other in occupied)
                candidate = (score, abs(t - 0.5), t, side, distance, x, y, rect)
                if best is None or candidate[:5] < best[:5]:
                    best = candidate
    occupied.append(best[7])
    return best[5], best[6]


def render_route(vertices, route, length, edges=()):
    figure = Figure(figsize=(9, 7), dpi=120, facecolor="white")
    canvas = FigureCanvasAgg(figure)
    axes = figure.add_subplot(1, 1, 1)
    axes.set_axis_off()

    by_id = {vertex["id"]: vertex for vertex in vertices}
    positions = dict(zip([vertex["id"] for vertex in vertices], _positions(vertices)))
    if not positions:
        axes.text(0.5, 0.5, "Нет вершин", ha="center", va="center", fontsize=16)
        empty = io.BytesIO()
        canvas.print_png(empty)
        return empty.getvalue()

    edge_by_pair = {}
    for start, end, distance in edges:
        if start in positions and end in positions and start != end:
            edge_by_pair[(start, end)] = distance

    route_pairs = {frozenset(pair) for pair in zip(route, route[1:]) if len(pair) == 2}

    drawn = set()
    radius = 0.035
    occupied = []
    for vertex in vertices:
        x, y = positions[vertex["id"]]
        occupied.append(_label_rect(x, y, 2 * radius + 0.04, 2 * radius + 0.04))
        occupied.append(
            _label_rect(
                x,
                y - radius - 0.05,
                max(0.0095 * len(vertex["name"]), 0.02),
                0.04,
            )
        )

    for (start, end), distance in edge_by_pair.items():
        key = frozenset((start, end))
        if key in drawn:
            continue
        drawn.add(key)
        if key in route_pairs:
            continue

        reverse = edge_by_pair.get((end, start))
        if reverse is None or reverse == distance:
            label = f"{distance:g}"
        else:

            label = f"{distance:g}/{reverse:g}"
        (x1, y1), (x2, y2) = positions[start], positions[end]
        axes.plot([x1, x2], [y1, y2], color=EDGE_COLOR, linewidth=1.0, zorder=1)
        label_x, label_y = _place_label(
            label, positions[start], positions[end], occupied
        )
        axes.text(
            label_x,
            label_y,
            label,
            fontsize=7,
            color="#7f8c8d",
            ha="center",
            va="center",
            zorder=3.5,
            bbox={
                "boxstyle": "round,pad=0.12",
                "facecolor": "white",
                "edgecolor": "none",
                "alpha": 0.85,
            },
        )

    for start, end in zip(route, route[1:]):
        if start not in positions or end not in positions:
            continue
        head, tail = _shorten(positions[start], positions[end], radius)
        axes.add_patch(
            FancyArrowPatch(
                head,
                tail,
                arrowstyle="-|>",
                mutation_scale=16,
                linewidth=2.4,
                color=ROUTE_COLOR,
                shrinkA=0,
                shrinkB=0,
                zorder=3,
            )
        )
        distance = edge_by_pair.get((start, end))
        if distance is not None:
            label_x, label_y = _place_label(
                f"{distance:g}",
                positions[start],
                positions[end],
                occupied,
                char_width=0.0095,
                height=0.026,
            )
            axes.text(
                label_x,
                label_y,
                f"{distance:g}",
                fontsize=8,
                color=ROUTE_COLOR,
                ha="center",
                va="center",
                zorder=6,
                bbox={
                    "boxstyle": "round,pad=0.12",
                    "facecolor": "white",
                    "edgecolor": "none",
                    "alpha": 0.9,
                },
            )

    for vertex in vertices:
        x, y = positions[vertex["id"]]
        axes.add_patch(
            Circle(
                (x, y),
                radius,
                facecolor="white",
                edgecolor=VERTEX_COLOR,
                linewidth=2.0,
                zorder=4,
            )
        )
        axes.text(
            x,
            y - radius - 0.035,
            vertex["name"],
            fontsize=10,
            color=TEXT_COLOR,
            ha="center",
            va="top",
            zorder=5,
            bbox={
                "boxstyle": "round,pad=0.15",
                "facecolor": "white",
                "edgecolor": "none",
                "alpha": 0.85,
            },
        )

    names = [by_id[vertex_id]["name"] for vertex_id in route if vertex_id in by_id]
    route_text = "Оптимальный маршрут: " + " → ".join(names)
    lines = textwrap.wrap(route_text, width=62) or [route_text]
    axes.set_title(
        "\n".join([*lines, f"Длина: {length:g}"]),
        fontsize=12,
        color=TEXT_COLOR,
        pad=12,
    )
    axes.set_xlim(0, 1)
    axes.set_ylim(0, 1)
    axes.set_aspect("equal")

    buffer = io.BytesIO()
    canvas.print_png(buffer)
    return buffer.getvalue()
