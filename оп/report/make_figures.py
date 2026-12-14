import math
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pymupdf
from matplotlib.font_manager import FontProperties
from matplotlib.patches import Circle, FancyArrowPatch, FancyBboxPatch, Polygon
from PIL import Image

ROOT = Path(__file__).resolve().parent
FIG = ROOT / "figures"
FIG.mkdir(exist_ok=True)

FONT = FontProperties(fname=r"C:\Windows\Fonts\times.ttf")
FONT_B = FontProperties(fname=r"C:\Windows\Fonts\timesbd.ttf")
plt.rcParams["axes.unicode_minus"] = False

EDGE = "#1f3864"
ACCENT = "#c0392b"


def canvas(w, h):
    fig = plt.figure(figsize=(w, h), dpi=200)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, 1)
    ax.set_ylim(0, 1)
    ax.axis("off")
    return fig, ax


def box(ax, x, y, w, h, text, fc="#ffffff", ec=EDGE, size=11, bold=False, lw=1.2):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.004,rounding_size=0.010",
        linewidth=lw, edgecolor=ec, facecolor=fc, zorder=2,
    )
    ax.add_patch(patch)
    ax.text(
        x + w / 2, y + h / 2, text,
        ha="center", va="center", fontsize=size,
        fontproperties=FONT_B if bold else FONT, color="#111111", zorder=3,
        linespacing=1.35,
    )


def terminator(ax, x, y, w, h, text, size=11):
    patch = FancyBboxPatch(
        (x, y), w, h,
        boxstyle="round,pad=0.004,rounding_size=0.016",
        linewidth=1.2, edgecolor=EDGE, facecolor="#eef3f9", zorder=2,
    )
    ax.add_patch(patch)
    ax.text(x + w / 2, y + h / 2, text, ha="center", va="center",
            fontsize=size, fontproperties=FONT, zorder=3)


def head(ax, start, end):
    ax.add_patch(FancyArrowPatch(
        start, end, arrowstyle="-|>", mutation_scale=13,
        linewidth=1.1, color="#44546a", shrinkA=0, shrinkB=0, zorder=1,
    ))


def path(ax, points, label=None, label_at=None):
    for first, second in zip(points, points[1:]):
        ax.plot([first[0], second[0]], [first[1], second[1]],
                color="#44546a", linewidth=1.1, zorder=1)
    head(ax, points[-2], points[-1])
    if label:
        x, y = label_at or points[0]
        ax.text(x, y, label, ha="center", va="center", fontsize=9,
                fontproperties=FONT, color="#333333", zorder=5,
                bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.2})


def save(fig, name):
    fig.savefig(FIG / name, dpi=200, facecolor="white")
    plt.close(fig)
    print("saved", name)


def graph_example():
    width = 7.6
    height = 5.2
    fig = plt.figure(figsize=(6.3, 4.31), dpi=200)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, width)
    ax.set_ylim(0, height)
    ax.set_aspect("equal")
    ax.axis("off")

    points = {
        "A": (1.55, 3.55), "B": (3.75, 4.60), "C": (5.95, 3.45),
        "D": (5.20, 1.25), "E": (2.25, 1.25),
    }
    edges = [
        ("A", "B", "10"), ("B", "C", "12"), ("C", "D", "9"),
        ("D", "E", "11"), ("E", "A", "14"), ("A", "C", "15"),
        ("B", "D", "18"), ("C", "E", "20"), ("A", "D", "22"),
    ]
    route = [("A", "B"), ("B", "C"), ("C", "D"), ("D", "E"), ("E", "A")]
    radius = 0.34
    for a, b, weight in edges:
        (x1, y1), (x2, y2) = points[a], points[b]
        dx, dy = x2 - x1, y2 - y1
        length = math.hypot(dx, dy)
        x1, y1 = x1 + dx / length * radius, y1 + dy / length * radius
        x2, y2 = x2 - dx / length * radius, y2 - dy / length * radius
        on_route = (a, b) in route
        if on_route:
            ax.add_patch(FancyArrowPatch(
                (x1, y1), (x2, y2), arrowstyle="-|>", mutation_scale=18,
                linewidth=2.0, color=ACCENT, shrinkA=0, shrinkB=0, zorder=2,
            ))
        else:
            ax.plot([x1, x2], [y1, y2], color="#9aa7b4", linewidth=0.9, zorder=1)
        ax.text(
            (x1 + x2) / 2, (y1 + y2) / 2, weight,
            ha="center", va="center", fontsize=10, fontproperties=FONT,
            color=ACCENT if on_route else "#555555", zorder=3,
            bbox={"facecolor": "white", "edgecolor": "none", "pad": 1.4, "alpha": 0.92},
        )
    for name, (x, y) in points.items():
        ax.add_patch(Circle((x, y), radius, facecolor="white", edgecolor=EDGE,
                            linewidth=1.6, zorder=4))
        ax.text(x, y, name, ha="center", va="center", fontsize=12,
                fontproperties=FONT_B, zorder=5)
    save(fig, "fig1_1_graph.png")


def architecture():
    fig, ax = canvas(6.4, 3.75)
    box(ax, 0.375, 0.790, 0.265, 0.195,
        "Swagger UI\n/docs\n\nсправочная документация", size=8.8)
    box(ax, 0.015, 0.390, 0.235, 0.290,
        "Терминальный клиент\ncli.py\n\nменю, ввод,\nподпись запросов", size=9.3)
    box(ax, 0.375, 0.390, 0.265, 0.350,
        "Веб-сервер\nFastAPI, app.py\n\nмаршруты REST API,\nпроверка подписи,\nдоступ к базе данных",
        fc="#eef3f9", size=9.8)
    box(ax, 0.750, 0.710, 0.240, 0.210,
        "Отчёт и рисунок\nreport.py, plotting.py\n\nMarkdown и PNG", size=8.8)
    box(ax, 0.750, 0.390, 0.240, 0.210,
        "Решатель\nsolver.py\n\nметод ветвей и границ", size=8.8)
    box(ax, 0.750, 0.070, 0.240, 0.210,
        "База данных SQLite\ndata/tsp.sqlite3\n\nпользователи,\nвершины, расстояния", size=8.2)

    path(ax, [(0.250, 0.570), (0.375, 0.570)], "HTTP/JSON", (0.3125, 0.610))
    path(ax, [(0.375, 0.465), (0.250, 0.465)], "ответ", (0.3125, 0.425))
    path(ax, [(0.5075, 0.790), (0.5075, 0.740)], "запросы", (0.552, 0.765))
    path(ax, [(0.640, 0.690), (0.750, 0.775)], "отчёт", (0.695, 0.733))
    path(ax, [(0.640, 0.520), (0.750, 0.500)], "матрица", (0.695, 0.545))
    path(ax, [(0.870, 0.600), (0.870, 0.710)], "решение", (0.915, 0.655))
    path(ax, [(0.640, 0.435), (0.750, 0.170)], "SQL", (0.695, 0.300))
    save(fig, "fig2_1_architecture.png")


def er_diagram():
    fig, ax = canvas(6.3, 3.3)
    box(ax, 0.02, 0.60, 0.28, 0.32,
        "users\n\nPK  id\n      username  UNIQUE\n      password_hash\n      session_token\n      created_at",
        size=8.6)
    box(ax, 0.36, 0.60, 0.28, 0.32,
        "vertices\n\nPK  id\nFK  owner_id\n      name, x, y\n      version\n      created_at, updated_at",
        size=8.6)
    box(ax, 0.70, 0.60, 0.28, 0.32,
        "solutions\n\nPK  id\nFK  owner_id\n      length\n      nodes_explored\n      route, vertices, edges",
        size=8.6)
    box(ax, 0.36, 0.08, 0.28, 0.30,
        "distances\n\nPK  from_id, to_id\nFK  owner_id\n      distance\n      updated_at", size=8.6)
    box(ax, 0.02, 0.08, 0.28, 0.30,
        "action_history\n\nPK  id\nFK  user_id\n      action, object_type\n      result, created_at",
        size=8.6)

    path(ax, [(0.30, 0.76), (0.36, 0.76)])
    ax.text(0.312, 0.785, "1", fontsize=8, fontproperties=FONT, ha="center")
    ax.text(0.348, 0.785, "N", fontsize=8, fontproperties=FONT, ha="center")
    path(ax, [(0.64, 0.76), (0.70, 0.76)])
    ax.text(0.652, 0.785, "1", fontsize=8, fontproperties=FONT, ha="center")
    ax.text(0.688, 0.785, "N", fontsize=8, fontproperties=FONT, ha="center")
    path(ax, [(0.50, 0.60), (0.50, 0.38)])
    ax.text(0.513, 0.575, "1", fontsize=8, fontproperties=FONT)
    ax.text(0.513, 0.395, "N", fontsize=8, fontproperties=FONT)
    path(ax, [(0.16, 0.60), (0.16, 0.38)])
    ax.text(0.173, 0.575, "1", fontsize=8, fontproperties=FONT)
    ax.text(0.173, 0.395, "N", fontsize=8, fontproperties=FONT)
    save(fig, "fig2_2_er.png")


def decision(ax, cx, cy, w, h, text, size=9.5):
    points = [
        (cx, cy + h / 2), (cx + w / 2, cy),
        (cx, cy - h / 2), (cx - w / 2, cy),
    ]
    ax.add_patch(Polygon(
        points, closed=True, linewidth=1.2, edgecolor=EDGE,
        facecolor="#f4f7fb", zorder=2,
    ))
    ax.text(
        cx, cy, text, ha="center", va="center", fontsize=size,
        fontproperties=FONT, color="#111111", zorder=3, linespacing=1.3,
    )


def io_box(ax, cx, cy, w, h, text, size=9.5):
    skew = 0.035
    points = [
        (cx - w / 2 + skew, cy + h / 2), (cx + w / 2, cy + h / 2),
        (cx + w / 2 - skew, cy - h / 2), (cx - w / 2, cy - h / 2),
    ]
    ax.add_patch(Polygon(
        points, closed=True, linewidth=1.2, edgecolor=EDGE,
        facecolor="#ffffff", zorder=2,
    ))
    ax.text(
        cx, cy, text, ha="center", va="center", fontsize=size,
        fontproperties=FONT, color="#111111", zorder=3, linespacing=1.3,
    )


def connector(ax, cx, cy, label="1", r=0.016):
    ax.add_patch(Circle(
        (cx, cy), r, facecolor="#ffffff", edgecolor=EDGE,
        linewidth=1.1, zorder=4,
    ))
    ax.text(
        cx, cy, label, ha="center", va="center", fontsize=8.5,
        fontproperties=FONT, color="#111111", zorder=5,
    )


def process(ax, cx, cy, w, h, text, fc="#ffffff", size=9.5):
    points = [
        (cx - w / 2, cy + h / 2), (cx + w / 2, cy + h / 2),
        (cx + w / 2, cy - h / 2), (cx - w / 2, cy - h / 2),
    ]
    ax.add_patch(Polygon(
        points, closed=True, linewidth=1.2, edgecolor=EDGE,
        facecolor=fc, zorder=2,
    ))
    ax.text(
        cx, cy, text, ha="center", va="center", fontsize=size,
        fontproperties=FONT, color="#111111", zorder=3, linespacing=1.3,
    )


def flowchart():
    fig, ax = canvas(6.3, 7.2)
    cx, w = 0.45, 0.38
    scx, sw = 0.82, 0.30

    terminator(ax, cx - w / 2, 0.955 - 0.026, w, 0.052, "Начало", size=10)
    io_box(ax, cx, 0.885, w, 0.058,
           "Ввод и проверка матрицы\nрасстояний (2…12 вершин)")
    process(ax, cx, 0.805, w, 0.052,
            "Приведение матрицы,\nнижняя оценка d0")
    process(ax, cx, 0.740, w, 0.046,
            "L := ∞;  R := []")
    process(ax, cx, 0.675, w, 0.046,
            "Корневая ветвь\nв очереди")

    connector(ax, cx, 0.630)
    decision(ax, cx, 0.560, w, 0.090, "Очередь пуста?")
    process(ax, cx, 0.480, w, 0.052,
            "Извлечь ветвь\nс минимальной оценкой d")
    decision(ax, cx, 0.395, w, 0.090, "d ≥ L?")
    decision(ax, cx, 0.295, w, 0.090, "Получен полный\nмаршрут?")
    process(ax, cx, 0.200, w, 0.052,
            "Выбрать нулевой элемент\nс максимальным штрафом")
    process(ax, cx, 0.130, w, 0.058,
            "Ветвление: включить\nи исключить ребро,\nоценить потомков")
    process(ax, cx, 0.065, w, 0.052,
            "Поместить перспективных\nпотомков в очередь")
    connector(ax, cx, 0.018)

    process(ax, scx, 0.395, sw, 0.052,
            "Отсечь ветвь", fc="#fbeceb", size=9)
    connector(ax, scx, 0.340)
    process(ax, scx, 0.295, sw, 0.052,
            "L := d;  R := маршрут", fc="#eaf3ea", size=9)
    connector(ax, scx, 0.240)

    io_box(ax, 0.13, 0.505, 0.22, 0.058, "Вывод маршрута R\nи длины L", size=9)
    terminator(ax, 0.03, 0.390, 0.20, 0.050, "Конец", size=10)

    path(ax, [(cx, 0.929), (cx, 0.914)])
    path(ax, [(cx, 0.856), (cx, 0.831)])
    path(ax, [(cx, 0.779), (cx, 0.763)])
    path(ax, [(cx, 0.717), (cx, 0.698)])
    path(ax, [(cx, 0.652), (cx, 0.646)])
    path(ax, [(cx, 0.614), (cx, 0.605)])
    path(ax, [(cx, 0.515), (cx, 0.506)])
    path(ax, [(cx, 0.454), (cx, 0.440)])
    path(ax, [(cx, 0.350), (cx, 0.340)])
    path(ax, [(cx, 0.250), (cx, 0.226)])
    path(ax, [(cx, 0.174), (cx, 0.159)])
    path(ax, [(cx, 0.101), (cx, 0.086)])
    path(ax, [(cx, 0.039), (cx, 0.034)])

    path(ax, [(cx + w / 2, 0.395), (scx - sw / 2, 0.395)],
         "да", (0.645, 0.417))
    path(ax, [(scx, 0.369), (scx, 0.356)])
    path(ax, [(cx + w / 2, 0.295), (scx - sw / 2, 0.295)],
         "да", (0.645, 0.317))
    path(ax, [(scx, 0.269), (scx, 0.256)])

    path(ax, [(cx - w / 2, 0.560), (0.13, 0.560), (0.13, 0.534)],
         "да", (0.225, 0.578))
    path(ax, [(0.13, 0.476), (0.13, 0.440)])

    ax.text(0.485, 0.512, "нет", fontsize=9, fontproperties=FONT,
            ha="left", va="center", color="#333333")
    ax.text(0.485, 0.360, "нет", fontsize=9, fontproperties=FONT,
            ha="left", va="center", color="#333333")
    ax.text(0.485, 0.260, "нет", fontsize=9, fontproperties=FONT,
            ha="left", va="center", color="#333333")

    save(fig, "fig2_3_flow.png")

def route_figure():
    import sys
    sys.path.insert(0, str(ROOT.parent))
    from tsp import plotting, solver

    vertices = [
        {"id": 1, "name": "Москва", "x": 0.64, "y": 0.58},
        {"id": 2, "name": "Тверь", "x": 0.53, "y": 0.78},
        {"id": 3, "name": "Новгород", "x": 0.30, "y": 0.86},
        {"id": 4, "name": "Псков", "x": 0.16, "y": 0.62},
        {"id": 5, "name": "Смоленск", "x": 0.30, "y": 0.30},
        {"id": 6, "name": "Калуга", "x": 0.56, "y": 0.14},
    ]
    matrix = [
        [0, 180, 540, 730, 400, 190],
        [180, 0, 360, 520, 380, 310],
        [540, 360, 0, 210, 640, 720],
        [730, 520, 210, 0, 470, 680],
        [400, 380, 640, 470, 0, 330],
        [190, 310, 720, 680, 330, 0],
    ]
    names = [v["name"] for v in vertices]
    result = solver.solve(matrix, names)
    route_ids = [vertices[index]["id"] for index in result["route"]]
    edges = [
        (vertices[i]["id"], vertices[j]["id"], matrix[i][j])
        for i in range(len(vertices))
        for j in range(len(vertices))
        if i != j and matrix[i][j] is not None
    ]
    png = plotting.render_route(vertices, route_ids, result["length"], edges)
    (FIG / "fig3_2_route.png").write_bytes(png)
    print("saved fig3_2_route.png", route_ids, result["length"])


def mindmap():
    fig, ax = canvas(6.3, 4.4)
    groups = [
        ("A. Учётная запись", "10 кейсов"),
        ("B. Вершины графа", "10 кейсов"),
        ("C. Матрица расстояний", "9 кейсов"),
        ("D. Решение задачи", "10 кейсов"),
        ("E. История действий", "7 кейсов"),
        ("F. Защита и доступ", "7 кейсов"),
        ("G. Хранение и сбои", "4 кейса"),
        ("H. Клиентский интерфейс", "4 кейса"),
    ]
    left = groups[:4]
    right = groups[4:]
    box(ax, 0.385, 0.40, 0.23, 0.20,
        "Задача\nкоммивояжёра\n61 тест-кейс", fc="#eef3f9", size=9.5, bold=True)
    ys = [0.84, 0.62, 0.40, 0.18]
    for (title, count), y in zip(left, ys):
        box(ax, 0.02, y - 0.075, 0.28, 0.15, title + "\n" + count, size=8.6)
        path(ax, [(0.30, y), (0.385, 0.50)], label=None)
    for (title, count), y in zip(right, ys):
        box(ax, 0.70, y - 0.075, 0.28, 0.15, title + "\n" + count, size=8.6)
        path(ax, [(0.70, y), (0.615, 0.50)], label=None)
    save(fig, "fig4_1_mindmap.png")



def trim(path, pad=24):
    image = Image.open(path).convert("RGB")
    pixels = image.load()
    width, height = image.size
    left, top, right, bottom = width, height, 0, 0
    step = 2
    for y in range(0, height, step):
        for x in range(0, width, step):
            r, g, b = pixels[x, y]
            if r < 245 or g < 245 or b < 245:
                left = min(left, x)
                right = max(right, x)
                top = min(top, y)
                bottom = max(bottom, y)
    box = (max(0, left - pad), max(0, top - pad),
           min(width, right + pad), min(height, bottom + pad))
    image.crop(box).save(path)
    print("trimmed", path.name, image.size, "->", box)


def from_pdf(pdf, page, name, zoom=2.0):
    doc = pymupdf.open(pdf)
    pix = doc[page].get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
    (FIG / name).write_bytes(pix.tobytes("png"))
    print("saved", name, pix.width, pix.height)


if __name__ == "__main__":
    graph_example()
    architecture()
    er_diagram()
    flowchart()
    route_figure()
    mindmap()
    for name in (
        "fig1_1_graph.png", "fig2_1_architecture.png", "fig2_2_er.png",
        "fig2_3_flow.png", "fig3_2_route.png",
    ):
        trim(FIG / name, pad=10)

