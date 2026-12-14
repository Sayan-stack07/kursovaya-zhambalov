from __future__ import annotations

import heapq
import itertools
import math
from dataclasses import dataclass, field

MAX_VERTICES = 12
DEFAULT_MAX_NODES = 50_000
EPSILON = 1e-9


class MatrixError(ValueError):
    pass


class RouteNotFound(Exception):
    pass


class SearchLimitExceeded(Exception):
    pass


@dataclass
class _Node:
    node_id: int
    matrix: list[list[float | None]]
    bound: float
    succ: dict[int, int] = field(default_factory=dict)
    row_used: set[int] = field(default_factory=set)
    col_used: set[int] = field(default_factory=set)


def _normalise(costs):
    if not isinstance(costs, (list, tuple)) or not costs:
        raise MatrixError("Матрица расстояний пуста")
    size = len(costs)
    if size < 2:
        raise MatrixError("Для решения нужно не меньше двух вершин")
    if size > MAX_VERTICES:
        raise MatrixError(f"Поддерживается не больше {MAX_VERTICES} вершин")

    matrix: list[list[float | None]] = []
    for i, row in enumerate(costs):
        if not isinstance(row, (list, tuple)) or len(row) != size:
            raise MatrixError("Матрица расстояний должна быть квадратной")
        prepared: list[float | None] = []
        for j, value in enumerate(row):
            if i == j:
                prepared.append(None)
                continue
            if value is None or value == "":
                prepared.append(None)
                continue
            if isinstance(value, bool):
                raise MatrixError("Расстояние должно быть числом")
            try:
                number = float(value)
            except (TypeError, ValueError):
                raise MatrixError("Расстояние должно быть числом") from None
            if math.isnan(number) or math.isinf(number):
                prepared.append(None)
                continue
            if number < 0:
                raise MatrixError("Расстояние не может быть отрицательным")
            prepared.append(number)
        matrix.append(prepared)
    return matrix


def _reduce(matrix, row_used, col_used):
    size = len(matrix)
    reduced = [row[:] for row in matrix]
    row_constants: list[float | None] = [None] * size
    for i in range(size):
        if i in row_used:
            continue
        values = [value for value in reduced[i] if value is not None]
        if not values:
            return None
        constant = min(values)
        row_constants[i] = constant
        if constant:
            reduced[i] = [
                None if value is None else _clean(value - constant)
                for value in reduced[i]
            ]

    col_constants: list[float | None] = [None] * size
    for j in range(size):
        if j in col_used:
            continue
        values = [reduced[i][j] for i in range(size) if reduced[i][j] is not None]
        if not values:
            return None
        constant = min(values)
        col_constants[j] = constant
        if constant:
            for i in range(size):
                if reduced[i][j] is not None:
                    reduced[i][j] = _clean(reduced[i][j] - constant)

    total = sum(value for value in row_constants if value) + sum(
        value for value in col_constants if value
    )
    return reduced, row_constants, col_constants, total


def _choose_edge(matrix):
    size = len(matrix)
    best = None
    for i in range(size):
        for j in range(size):
            value = matrix[i][j]
            if value is None or value > EPSILON:
                continue
            row = [
                matrix[i][k] for k in range(size) if k != j and matrix[i][k] is not None
            ]
            col = [
                matrix[k][j] for k in range(size) if k != i and matrix[k][j] is not None
            ]
            if not row or not col:
                penalty = math.inf
            else:
                penalty = min(row) + min(col)
            if best is None or penalty > best[0] + EPSILON:
                best = (penalty, i, j)
            elif abs(penalty - best[0]) <= EPSILON and (i, j) < (best[1], best[2]):
                best = (penalty, i, j)
    return best


def _cycle_length(succ, start):
    node = succ.get(start)
    if node is None:
        return None
    length = 1
    while node != start:
        node = succ.get(node)
        if node is None:
            return None
        length += 1
    return length


def _route_from(succ, size):
    route = [0]
    node = 0
    for _ in range(size):
        node = succ[node]
        route.append(node)
    return route


def _route_length(matrix, route):
    total = 0.0
    for start, end in zip(route, route[1:]):
        value = matrix[start][end]
        if value is None:
            return math.inf
        total += value
    return total


def _clean(value):
    return 0.0 if abs(value) <= EPSILON else value


def _round(value):
    if value is None or (isinstance(value, float) and math.isinf(value)):
        return None
    return round(value, 6)


def _dump(matrix):
    return [
        [None if value is None else _round(value) for value in row] for row in matrix
    ]


def _dump_vector(values):
    return [None if value is None else _round(value) for value in values]


def _number(value):
    if value is None or (isinstance(value, float) and math.isinf(value)):
        return "∞"
    text = f"{round(value, 6):g}"
    return text


def solve(costs, names=None, max_nodes=DEFAULT_MAX_NODES):
    matrix = _normalise(costs)
    size = len(matrix)
    labels = [str(value) for value in (names or range(size))]
    if len(labels) != size:
        raise MatrixError("Число подписей не совпадает с числом вершин")

    steps: list[dict] = []

    def record(kind, title, detail, **extra):
        step = {
            "number": len(steps) + 1,
            "kind": kind,
            "title": title,
            "detail": detail,
        }
        step.update(extra)
        steps.append(step)
        return step

    root = _reduce(matrix, set(), set())
    if root is None:
        raise RouteNotFound("В матрице нет допустимого маршрута")
    reduced, row_constants, col_constants, root_cost = root
    record(
        "reduce",
        "Редукция строк и столбцов",
        "Из каждой строки и каждого столбца вычтены минимальные элементы. "
        f"Начальная нижняя оценка — {_number(root_cost)}.",
        node=1,
        bound=_round(root_cost),
        matrix=_dump(reduced),
        row_reduction=_dump_vector(row_constants),
        column_reduction=_dump_vector(col_constants),
    )

    best_length = math.inf
    best_route = None
    explored = 1
    node_ids = itertools.count(2)
    order = itertools.count(1)
    heap = [(root_cost, 0, next(order), 1, _Node(1, reduced, root_cost))]

    while heap:
        bound, _, _, node_id, node = heapq.heappop(heap)
        if bound >= best_length - EPSILON:
            record(
                "prune",
                "Поиск завершён",
                f"Оценка ветви {_number(bound)} не меньше длины найденного "
                f"маршрута {_number(best_length)}, остальные ветви отсечены.",
                node=node_id,
                bound=_round(bound),
            )
            break
        if explored >= max_nodes:
            raise SearchLimitExceeded(
                "Перебор прерван: превышен предел числа ветвей. "
                "Уменьшите число вершин."
            )

        edge = _choose_edge(node.matrix)
        if edge is None:
            record(
                "infeasible",
                "Ветвь отсечена",
                "В приведённой матрице нет нулевых элементов — "
                "допустимый маршрут в этой ветви невозможен.",
                node=node_id,
            )
            continue

        penalty, i, j = edge
        record(
            "branch",
            "Выбор ребра для ветвления",
            f"Ребро {labels[i]} → {labels[j]} имеет наибольший штраф "
            f"{_number(penalty)}: его включение и исключение сильнее всего "
            "меняют оценку.",
            node=node_id,
            bound=_round(node.bound),
            edge=[i, j],
            penalty=_round(penalty),
            matrix=_dump(node.matrix),
        )


        succ = dict(node.succ)
        succ[i] = j
        cycle = _cycle_length(succ, i)
        if cycle is not None and cycle < size:
            record(
                "infeasible",
                "Ветвь с включением ребра отсечена",
                f"Ребро {labels[i]} → {labels[j]} замыкает частный цикл из "
                f"{cycle} вершин, а не полный маршрут.",
                node=node_id,
                edge=[i, j],
            )
        elif cycle == size:
            route = _route_from(succ, size)
            length = _route_length(matrix, route)
            if length < best_length - EPSILON:
                best_length = length
                best_route = route
                record(
                    "complete",
                    "Найден полный маршрут",
                    f"Маршрут замкнулся, его длина — {_number(length)}. "
                    "Этот рекорд используется для отсечения остальных ветвей.",
                    node=node_id,
                    route=route,
                    length=_round(length),
                )
            else:
                record(
                    "complete",
                    "Полный маршрут не улучшил рекорд",
                    f"Длина {_number(length)} не меньше текущего рекорда "
                    f"{_number(best_length)}.",
                    node=node_id,
                    route=route,
                    length=_round(length),
                )
        else:
            child_matrix = [row[:] for row in node.matrix]
            for k in range(size):
                child_matrix[i][k] = None
                child_matrix[k][j] = None

            if size > 2:
                child_matrix[j][i] = None
            row_used = node.row_used | {i}
            col_used = node.col_used | {j}
            child_id = next(node_ids)
            explored += 1
            result = _reduce(child_matrix, row_used, col_used)
            if result is None:
                record(
                    "infeasible",
                    "Ветвь с включением ребра отсечена",
                    "После включения ребра у какой-то вершины не осталось "
                    "допустимых рёбер.",
                    node=child_id,
                    parent=node_id,
                    edge=[i, j],
                )
            else:
                child_reduced, child_rows, child_cols, extra = result
                child_bound = node.bound + extra
                record(
                    "include",
                    f"Ветвь: включаем ребро {labels[i]} → {labels[j]}",
                    "Строка и столбец ребра исключены из матрицы, выполнена "
                    f"редукция. Оценка ветви — {_number(child_bound)}.",
                    node=child_id,
                    parent=node_id,
                    edge=[i, j],
                    bound=_round(child_bound),
                    matrix=_dump(child_reduced),
                    row_reduction=_dump_vector(child_rows),
                    column_reduction=_dump_vector(child_cols),
                )
                heapq.heappush(
                    heap,
                    (
                        child_bound,
                        -len(succ),
                        next(order),
                        child_id,
                        _Node(
                            child_id,
                            child_reduced,
                            child_bound,
                            succ,
                            row_used,
                            col_used,
                        ),
                    ),
                )


        child_matrix = [row[:] for row in node.matrix]
        child_matrix[i][j] = None
        child_id = next(node_ids)
        explored += 1
        result = _reduce(child_matrix, node.row_used, node.col_used)
        if result is None:
            record(
                "infeasible",
                "Ветвь с исключением ребра отсечена",
                f"Без ребра {labels[i]} → {labels[j]} у вершины {labels[i]} "
                "не осталось допустимых рёбер.",
                node=child_id,
                parent=node_id,
                edge=[i, j],
            )
        else:
            child_reduced, child_rows, child_cols, extra = result
            child_bound = node.bound + extra
            record(
                "exclude",
                f"Ветвь: исключаем ребро {labels[i]} → {labels[j]}",
                "Ребро запрещено, матрица приведена заново. "
                f"Оценка ветви — {_number(child_bound)}.",
                node=child_id,
                parent=node_id,
                edge=[i, j],
                bound=_round(child_bound),
                matrix=_dump(child_reduced),
                row_reduction=_dump_vector(child_rows),
                column_reduction=_dump_vector(child_cols),
            )
            heapq.heappush(
                heap,
                (
                    child_bound,
                    -len(node.succ),
                    next(order),
                    child_id,
                    _Node(
                        child_id,
                        child_reduced,
                        child_bound,
                        node.succ,
                        node.row_used,
                        node.col_used,
                    ),
                ),
            )

    if best_route is None:
        raise RouteNotFound("Допустимый маршрут не найден")

    return {
        "route": best_route,
        "length": _round(best_length),
        "nodes_explored": explored,
        "steps": steps,
        "labels": labels,
    }
