import itertools
import random

import pytest

from tsp.solver import (
    MAX_VERTICES,
    MatrixError,
    RouteNotFound,
    SearchLimitExceeded,
    solve,
)


def brute_force(costs):
    size = len(costs)
    best_length = None
    best_route = None
    for tail in itertools.permutations(range(1, size)):
        route = [0, *tail, 0]
        total = 0.0
        for start, end in zip(route, route[1:]):
            value = costs[start][end]
            if value is None:
                break
            total += value
        else:
            if best_length is None or total < best_length:
                best_length = total
                best_route = route
    return best_length, best_route


def test_classic_example():
    costs = [
        [None, 20, 30, 10, 11],
        [15, None, 16, 4, 2],
        [3, 5, None, 2, 4],
        [19, 6, 18, None, 3],
        [16, 4, 7, 16, None],
    ]
    result = solve(costs, ["A", "B", "C", "D", "E"])
    assert result["length"] == 28
    assert result["route"][0] == result["route"][-1]
    assert sorted(result["route"][:-1]) == [0, 1, 2, 3, 4]
    assert brute_force(costs)[0] == result["length"]


def test_two_vertices():
    result = solve([[None, 5], [7, None]])
    assert result["route"] == [0, 1, 0]
    assert result["length"] == 12


def test_asymmetric_matrix():
    costs = [
        [None, 5, None, 7],
        [3, None, 4, None],
        [6, 2, None, 5],
        [None, 8, 3, None],
    ]
    result = solve(costs)
    length, route = brute_force(costs)
    assert result["length"] == length
    assert result["route"] == route


def test_forbidden_edges_are_skipped():
    costs = [
        [None, 1, 10, 10],
        [10, None, 1, 10],
        [10, 10, None, 1],
        [1, 10, 10, None],
    ]
    result = solve(costs)
    assert result["length"] == 4
    assert result["route"] == [0, 1, 2, 3, 0]


def test_matches_brute_force_on_random_matrices():
    generator = random.Random(2026)
    for size in (3, 4, 5, 6):
        for _ in range(40):
            costs = [
                [None if i == j else generator.randint(1, 60) for j in range(size)]
                for i in range(size)
            ]
            result = solve(costs)
            expected_length, _ = brute_force(costs)
            assert result["length"] == expected_length, costs
            assert len(result["route"]) == size + 1
            assert sorted(result["route"][:-1]) == list(range(size))


def test_steps_describe_reduction_and_branching():
    costs = [
        [None, 20, 30, 10],
        [15, None, 16, 4],
        [3, 5, None, 2],
        [19, 6, 18, None],
    ]
    result = solve(costs)
    kinds = {step["kind"] for step in result["steps"]}
    assert {"reduce", "branch", "include", "exclude", "complete"} <= kinds
    first = result["steps"][0]
    assert first["kind"] == "reduce"
    assert first["bound"] == 35
    assert len(first["matrix"]) == 4
    assert [step["number"] for step in result["steps"]] == list(
        range(1, len(result["steps"]) + 1)
    )


def test_no_route():
    with pytest.raises(RouteNotFound):
        solve([[None, None, None], [None, None, None], [None, None, None]])


def test_incomplete_graph_without_hamiltonian_cycle():
    costs = [
        [None, 1, None],
        [None, None, 1],
        [None, None, None],
    ]
    with pytest.raises(RouteNotFound):
        solve(costs)


@pytest.mark.parametrize(
    "costs, message",
    [
        ([], "пуста"),
        ([[None]], "двух вершин"),
        ([[None, 1], [2]], "квадратной"),
        ([[None, -1], [2, None]], "отрицательным"),
        ([[None, "далеко"], [2, None]], "числом"),
        ([[None, True], [2, None]], "числом"),
    ],
)
def test_invalid_matrices(costs, message):
    with pytest.raises(MatrixError, match=message):
        solve(costs)


def test_too_many_vertices():
    size = MAX_VERTICES + 1
    costs = [[None if i == j else 1 for j in range(size)] for i in range(size)]
    with pytest.raises(MatrixError, match="вершин"):
        solve(costs)


def test_search_limit():
    size = 8
    generator = random.Random(1)
    costs = [
        [None if i == j else generator.randint(1, 100) for j in range(size)]
        for i in range(size)
    ]
    with pytest.raises(SearchLimitExceeded):
        solve(costs, max_nodes=1)


def test_labels_mismatch():
    with pytest.raises(MatrixError, match="подписей"):
        solve([[None, 1], [1, None]], ["A"])
