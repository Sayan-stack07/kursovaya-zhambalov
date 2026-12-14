from __future__ import annotations


def _cell(value):
    return "—" if value is None else f"{value:g}"


def _matrix_table(labels, matrix):
    header = "| | " + " | ".join(labels) + " |"
    divider = "|---|" + "---|" * len(labels)
    rows = [header, divider]
    for index, row in enumerate(matrix):
        cells = " | ".join(_cell(value) for value in row)
        rows.append(f"| {labels[index]} | {cells} |")
    return "\n".join(rows)


def _constants(values, labels):
    parts = [
        f"{labels[index]} — {value:g}"
        for index, value in enumerate(values)
        if value is not None
    ]
    return ", ".join(parts) if parts else "нет"


def build_report(solution):
    vertices = solution["vertices"]
    labels = [vertex["name"] for vertex in vertices]
    by_id = {vertex["id"]: vertex["name"] for vertex in vertices}
    route_names = [
        by_id.get(vertex_id, str(vertex_id)) for vertex_id in solution["route_ids"]
    ]

    lines = [
        "# Отчёт о решении задачи коммивояжёра",
        "",
        "Метод решения: ветви и границы (алгоритм Литтла).",
        "",
        f"- Решение № {solution['id']}",
        f"- Дата и время (UTC): {solution['created_at']}",
        f"- Число вершин: {len(vertices)}",
        f"- Просмотрено ветвей: {solution['nodes_explored']}",
        f"- Длина маршрута: {solution['length']:g}",
        f"- Маршрут: {' → '.join(route_names)}",
        "",
        "## Матрица расстояний",
        "",
    ]

    size = len(vertices)
    index_by_id = {vertex["id"]: index for index, vertex in enumerate(vertices)}
    matrix = [[None] * size for _ in range(size)]
    for edge in solution.get("edges", []):
        start, end, distance = edge["from_id"], edge["to_id"], edge["distance"]
        if start in index_by_id and end in index_by_id:
            matrix[index_by_id[start]][index_by_id[end]] = distance
    lines.append(_matrix_table(labels, matrix))
    lines.append("")

    lines.append("## Шаги алгоритма")
    lines.append("")

    for step in solution["steps"]:
        lines.append(f"### Шаг {step['number']}. {step['title']}")
        lines.append("")
        lines.append(step["detail"])
        lines.append("")
        if step.get("bound") is not None:
            lines.append(f"Нижняя оценка ветви: **{step['bound']:g}**.")
            lines.append("")
        if step.get("edge") is not None:
            start, end = step["edge"]
            lines.append(f"Ребро: {labels[start]} → {labels[end]}.")
            lines.append("")
        if step.get("penalty") is not None:
            lines.append(f"Штраф ребра: **{step['penalty']:g}**.")
            lines.append("")
        if step.get("row_reduction") is not None:
            lines.append(
                "Константы приведения строк: "
                + _constants(step["row_reduction"], labels)
                + "."
            )
            lines.append("")
        if step.get("column_reduction") is not None:
            lines.append(
                "Константы приведения столбцов: "
                + _constants(step["column_reduction"], labels)
                + "."
            )
            lines.append("")
        if step.get("matrix") is not None:
            lines.append("Матрица после приведения:")
            lines.append("")
            lines.append(_matrix_table(labels, step["matrix"]))
            lines.append("")

    lines.append("## Итог")
    lines.append("")
    lines.append(
        f"Оптимальный маршрут {' → '.join(route_names)} имеет длину "
        f"{solution['length']:g}. Все ветви с оценкой не меньше этого значения "
        "отсечены, поэтому найденный маршрут оптимален."
    )
    lines.append("")
    return "\n".join(lines)
