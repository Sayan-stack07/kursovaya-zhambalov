import re
import sqlite3

import httpx
import pytest
from fastapi.testclient import TestClient

from tsp.app import create_app
from tsp.signing import SIGNED_BODY_METHODS, request_signature


class SessionAuth(httpx.Auth):
    requires_request_body = True

    def __init__(self, payload):
        self.token = payload["token"]
        self.user_id = payload.get("userId", payload.get("id"))

    def auth_flow(self, request):
        body = request.content if request.method in SIGNED_BODY_METHODS else b""
        signature = request_signature(
            request.method,
            request.url.path,
            request.url.query,
            body,
            self.token,
        )
        request.headers["Authorization"] = signature.hex()
        request.headers["X-User-Id"] = str(self.user_id)
        yield request


@pytest.fixture
def project(tmp_path):
    database = tmp_path / "tsp.sqlite3"
    with TestClient(create_app(database, auth_limit=10_000)) as client:
        yield client, database


def register(client, username="alice", password="password123"):
    response = client.post(
        "/api/v1/auth/register", json={"username": username, "password": password}
    )
    assert response.status_code == 201, response.text
    return response.json()


def login(client, username="alice", password="password123"):
    response = client.post(
        "/api/v1/auth/login", json={"username": username, "password": password}
    )
    assert response.status_code == 200, response.text
    payload = response.json()
    client.auth = SessionAuth(payload)
    return payload


def register_and_login(client, username="alice", password="password123"):
    register(client, username, password)
    return login(client, username, password)


def add_vertices(client, names):
    ids = []
    for name in names:
        response = client.post("/api/v1/vertices", json={"name": name})
        assert response.status_code == 201, response.text
        ids.append(response.json()["id"])
    return ids


def fill_matrix(client, ids, costs):
    items = [
        {"from_id": ids[i], "to_id": ids[j], "distance": costs[i][j]}
        for i in range(len(ids))
        for j in range(len(ids))
        if i != j
    ]
    response = client.put(
        "/api/v1/distances", json={"items": items, "symmetric": False}
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_registration_login_and_password_storage(project):
    client, database = project
    payload = register(client)
    assert payload["id"] > 0
    assert re.fullmatch(r"[0-9A-F]{64}", payload["token"])

    with sqlite3.connect(database) as connection:
        password_hash, token = connection.execute(
            "SELECT password_hash, session_token FROM users WHERE id = ?",
            (payload["id"],),
        ).fetchone()
    assert password_hash.startswith("$argon2id$")
    assert "password123" not in password_hash
    assert token == payload["token"]

    duplicate = client.post(
        "/api/v1/auth/register",
        json={"username": "alice", "password": "password123"},
    )
    assert duplicate.status_code == 409
    for username in ("x", "имя", "с пробелом"):
        assert client.post(
            "/api/v1/auth/register",
            json={"username": username, "password": "password123"},
        ).status_code == 422
    assert client.post(
        "/api/v1/auth/register",
        json={"username": "bob", "password": "short"},
    ).status_code == 422

    client.auth = None
    response = login(client)
    assert response["userId"] == payload["id"]
    assert re.fullmatch(r"[0-9A-F]{64}", response["token"])

    for username, password in (("alice", "wrong-password"), ("unknown", "password123")):
        rejected = client.post(
            "/api/v1/auth/login", json={"username": username, "password": password}
        )
        assert rejected.status_code == 401
        assert rejected.json()["detail"] == "Неверное имя пользователя или пароль"


def test_rate_limit_counts_attempts(tmp_path):
    database = tmp_path / "tsp.sqlite3"
    with TestClient(create_app(database, auth_limit=3, auth_window=60)) as client:
        for _ in range(3):
            assert client.post(
                "/api/v1/auth/login",
                json={"username": "alice", "password": "wrong-password"},
            ).status_code == 401
        blocked = client.post(
            "/api/v1/auth/login",
            json={"username": "alice", "password": "wrong-password"},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1


def test_password_change_revokes_tokens(project):
    client, _ = project
    register_and_login(client)
    assert client.patch(
        "/api/v1/users/me/password",
        json={"current_password": "wrong", "new_password": "newpassword123"},
    ).status_code == 400
    assert client.patch(
        "/api/v1/users/me/password",
        json={"current_password": "password123", "new_password": "short"},
    ).status_code == 422
    assert client.patch(
        "/api/v1/users/me/password",
        json={"current_password": "password123", "new_password": "новыйПароль123"},
    ).status_code == 204


    assert client.get("/api/v1/vertices").status_code == 401
    assert client.post(
        "/api/v1/auth/login",
        json={"username": "alice", "password": "password123"},
    ).status_code == 401
    login(client, password="новыйПароль123")


def test_session_rotation_and_logout(project):
    client, _ = project
    register_and_login(client)
    first = client.auth

    second = login(client)
    client.auth = first
    assert client.get("/api/v1/vertices").status_code == 401
    client.auth = SessionAuth(second)
    assert client.get("/api/v1/vertices").status_code == 200

    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/vertices").status_code == 401
    assert client.post("/api/v1/auth/logout").status_code == 401


def test_signature_is_required_and_verified(project):
    client, _ = project
    payload = register_and_login(client)
    user_id = payload["userId"]
    path = "/api/v1/vertices"
    request = client.build_request("GET", path)
    signed = next(client.auth.auth_flow(request))

    for headers in (
        {},
        {"Authorization": signed.headers["Authorization"]},
        {"X-User-Id": str(user_id)},
        {"X-User-Id": str(user_id), "Authorization": "not-hex"},
        {"X-User-Id": str(user_id), "Authorization": "0" * 64},
        {"X-User-Id": "9999999999999999999", "Authorization": signed.headers["Authorization"]},
        {"X-User-Id": str(user_id + 1), "Authorization": signed.headers["Authorization"]},
    ):
        assert client.get(path, headers=headers, auth=None).status_code == 401

    assert client.get(path, headers=signed.headers, auth=None).status_code == 200

    assert client.get(
        f"{path}?page_size=1", headers=signed.headers, auth=None
    ).status_code == 401


    signed_body = next(client.auth.auth_flow(client.build_request(
        "POST", path, json={"name": "A"},
    )))
    headers = {
        "X-User-Id": signed_body.headers["X-User-Id"],
        "Authorization": signed_body.headers["Authorization"],
    }
    assert client.post(path, headers=headers, auth=None, json={"name": "B"}).status_code == 401
    assert client.send(signed_body, auth=None).status_code == 201


def test_vertex_crud_and_isolation(project):
    client, _ = project
    register_and_login(client)
    ids = add_vertices(client, ["Москва", "Томск", "Омск"])
    assert ids[0] > 0

    listed = client.get("/api/v1/vertices", params={"search": "Том"}).json()
    assert listed["total"] == 1
    assert listed["items"][0]["name"] == "Томск"
    assert client.get("/api/v1/vertices", params={"page": 0}).status_code == 422
    assert client.get("/api/v1/vertices", params={"sort": "bad"}).status_code == 422

    assert client.get(f"/api/v1/vertices/{ids[0]}").json()["name"] == "Москва"
    assert client.get("/api/v1/vertices/999999").status_code == 404
    assert client.post(
        "/api/v1/vertices", json={"name": "Москва"}
    ).status_code == 409
    assert client.post("/api/v1/vertices", json={"name": "   "}).status_code == 422

    updated = client.patch(
        f"/api/v1/vertices/{ids[0]}", json={"name": "Москва-Сити"}
    )
    assert updated.status_code == 200
    assert updated.json()["name"] == "Москва-Сити"
    assert updated.json()["version"] == 2

    assert client.delete(f"/api/v1/vertices/{ids[2]}").status_code == 204
    assert client.get(f"/api/v1/vertices/{ids[2]}").status_code == 404


    other = TestClient(create_app(project[1], auth_limit=10_000))
    with other:
        register_and_login(other, "bob")
        assert other.get("/api/v1/vertices").json()["total"] == 0
        assert other.get(f"/api/v1/vertices/{ids[0]}").status_code == 404
        assert other.patch(
            f"/api/v1/vertices/{ids[0]}", json={"name": "Чужая"}
        ).status_code == 404
        assert other.delete(f"/api/v1/vertices/{ids[0]}").status_code == 404


def test_vertex_optimistic_locking(project):
    client, _ = project
    register_and_login(client)
    vertex = client.post("/api/v1/vertices", json={"name": "A"}).json()
    assert vertex["version"] == 1

    assert client.patch(
        f"/api/v1/vertices/{vertex['id']}",
        json={"name": "B", "version": 1},
    ).status_code == 200
    stale = client.patch(
        f"/api/v1/vertices/{vertex['id']}",
        json={"name": "C", "version": 1},
    )
    assert stale.status_code == 409
    assert client.get(f"/api/v1/vertices/{vertex['id']}").json()["name"] == "B"
    assert client.patch(
        f"/api/v1/vertices/{vertex['id']}", json={}
    ).status_code == 422


def test_distance_matrix_and_solution(project):
    client, _ = project
    register_and_login(client)
    ids = add_vertices(client, ["A", "B", "C", "D"])
    costs = [
        [0, 20, 30, 10],
        [15, 0, 16, 4],
        [3, 5, 0, 2],
        [19, 6, 18, 0],
    ]
    assert fill_matrix(client, ids, costs)["saved"] == 12

    matrix = client.get("/api/v1/distances").json()
    assert matrix["pairs_total"] == 12
    assert matrix["pairs_filled"] == 12
    assert matrix["pairs_missing"] == 0
    assert matrix["matrix"][0][1] == 20
    assert matrix["matrix"][0][0] is None

    solution = client.post("/api/v1/solutions")
    assert solution.status_code == 201, solution.text
    data = solution.json()
    assert data["length"] == 35
    assert [item["name"] for item in data["route"]] == ["A", "D", "B", "C", "A"]
    assert data["nodes_explored"] >= 1

    detail = client.get(f"/api/v1/solutions/{data['id']}").json()
    assert detail["steps"]
    assert detail["steps"][0]["kind"] == "reduce"
    assert len(detail["matrix"]) == 4

    report = client.get(f"/api/v1/solutions/{data['id']}/report")
    assert report.status_code == 200
    assert report.headers["content-type"].startswith("text/markdown")
    assert "## Шаги алгоритма" in report.text
    assert "Маршрут: A → D → B → C → A" in report.text
    assert "| A | — | 20 | 30 | 10 |" in report.text

    image = client.get(f"/api/v1/solutions/{data['id']}/image")
    assert image.status_code == 200
    assert image.headers["content-type"] == "image/png"
    assert image.content.startswith(b"\x89PNG\r\n\x1a\n")

    listed = client.get("/api/v1/solutions").json()
    assert listed["total"] == 1
    assert listed["items"][0]["id"] == data["id"]

    assert client.delete(f"/api/v1/solutions/{data['id']}").status_code == 204
    assert client.get(f"/api/v1/solutions/{data['id']}").status_code == 404


def test_distance_validation(project):
    client, _ = project
    register_and_login(client)
    ids = add_vertices(client, ["A", "B"])
    assert client.put(
        "/api/v1/distances",
        json={"items": [{"from_id": ids[0], "to_id": ids[0], "distance": 5}]},
    ).status_code == 422
    assert client.put(
        "/api/v1/distances",
        json={"items": [{"from_id": ids[0], "to_id": 999999, "distance": 5}]},
    ).status_code == 404
    assert client.put(
        "/api/v1/distances",
        json={"items": [{"from_id": ids[0], "to_id": ids[1], "distance": -1}]},
    ).status_code == 422
    assert client.put("/api/v1/distances", json={"items": []}).status_code == 422

    assert client.put(
        "/api/v1/distances",
        json={"items": [{"from_id": ids[0], "to_id": ids[1], "distance": 7}],
              "symmetric": True},
    ).json()["saved"] == 1
    matrix = client.get("/api/v1/distances").json()
    assert matrix["matrix"] == [[None, 7], [7, None]]

    assert client.delete(f"/api/v1/distances/{ids[0]}/{ids[1]}").status_code == 204
    assert client.delete(f"/api/v1/distances/{ids[0]}/{ids[1]}").status_code == 404
    assert client.get("/api/v1/distances").json()["matrix"] == [[None, None], [7, None]]
    assert client.delete(
        f"/api/v1/distances/{ids[0]}/{ids[1]}", params={"symmetric": "true"}
    ).status_code == 204
    assert client.get("/api/v1/distances").json()["matrix"] == [[None, None], [None, None]]
    assert client.delete("/api/v1/distances").json()["deleted"] == 0


def test_deleting_vertex_removes_its_distances(project):
    client, _ = project
    register_and_login(client)
    ids = add_vertices(client, ["A", "B", "C"])
    fill_matrix(client, ids, [[0, 1, 2], [1, 0, 3], [2, 3, 0]])
    assert client.get("/api/v1/distances").json()["pairs_filled"] == 6
    assert client.delete(f"/api/v1/vertices/{ids[0]}").status_code == 204
    matrix = client.get("/api/v1/distances").json()
    assert matrix["pairs_filled"] == 2
    assert matrix["matrix"] == [[None, 3], [3, None]]


def test_solution_requires_complete_matrix(project):
    client, _ = project
    register_and_login(client)
    assert client.post("/api/v1/solutions").status_code == 422
    ids = add_vertices(client, ["A", "B", "C"])
    client.put(
        "/api/v1/distances",
        json={"items": [{"from_id": ids[0], "to_id": ids[1], "distance": 1}]},
    )
    missing = client.post("/api/v1/solutions")
    assert missing.status_code == 409
    assert "маршрут" in missing.json()["detail"].lower()


def test_solutions_are_isolated(project):
    client, database = project
    register_and_login(client)
    ids = add_vertices(client, ["A", "B", "C"])
    fill_matrix(client, ids, [[0, 1, 2], [2, 0, 1], [1, 2, 0]])
    solution = client.post("/api/v1/solutions").json()
    assert solution["length"] == 3

    with TestClient(create_app(database, auth_limit=10_000)) as other:
        register_and_login(other, "bob")
        assert other.get("/api/v1/solutions").json()["total"] == 0
        assert other.get(f"/api/v1/solutions/{solution['id']}").status_code == 404
        assert other.get(
            f"/api/v1/solutions/{solution['id']}/report"
        ).status_code == 404
        assert other.get(
            f"/api/v1/solutions/{solution['id']}/image"
        ).status_code == 404
        assert other.delete(f"/api/v1/solutions/{solution['id']}").status_code == 404


def test_history_filters_and_deletion(project):
    client, _ = project
    register_and_login(client)
    history = client.get("/api/v1/history").json()
    assert history["total"] == 2
    assert {item["action"] for item in history["items"]} == {"register", "login"}

    filtered = client.get(
        "/api/v1/history", params={"action": "login", "page_size": 1}
    ).json()
    assert filtered["total"] == 1
    assert filtered["items"][0]["action"] == "login"
    assert filtered["items"][0]["client_ip"] is not None

    assert client.get("/api/v1/history", params={"page": 0}).status_code == 422
    assert client.delete(
        "/api/v1/history", params={"before": "2026-01-01T00:00:00"}
    ).status_code == 422
    assert client.delete(
        "/api/v1/history", params={"before": "2000-01-01T00:00:00+00:00"}
    ).json()["deleted"] == 0
    assert client.delete("/api/v1/history").json()["deleted"] >= 4
    remaining = client.get("/api/v1/history").json()
    assert remaining["total"] == 1
    assert remaining["items"][0]["action"] == "delete_history"


def test_history_is_per_user(project):
    client, database = project
    register_and_login(client)
    add_vertices(client, ["A"])
    with TestClient(create_app(database, auth_limit=10_000)) as other:
        register_and_login(other, "bob")
        add_vertices(other, ["B"])
        assert other.delete("/api/v1/history").json()["deleted"] == 3
        assert other.get("/api/v1/history").json()["total"] == 1

        assert client.get("/api/v1/history").json()["total"] == 3


def test_restart_preserves_data(project):
    client, database = project
    payload = register_and_login(client)
    ids = add_vertices(client, ["A", "B", "C"])
    fill_matrix(client, ids, [[0, 1, 2], [2, 0, 1], [1, 2, 0]])
    solution = client.post("/api/v1/solutions").json()
    image = client.get(f"/api/v1/solutions/{solution['id']}/image").content

    with TestClient(create_app(database, auth_limit=10_000)) as restarted:
        restarted.auth = SessionAuth(payload)
        assert restarted.get("/api/v1/vertices").json()["total"] == 3
        assert restarted.get("/api/v1/history").json()["total"] >= 3
        assert restarted.get(f"/api/v1/solutions/{solution['id']}").json()["length"] == 3
        assert restarted.get(f"/api/v1/solutions/{solution['id']}/image").content == image


def test_protected_endpoints_require_authorization(project):
    client, _ = project
    requests = [
        ("GET", "/api/v1/vertices", None),
        ("POST", "/api/v1/vertices", {"name": "A"}),
        ("GET", "/api/v1/vertices/1", None),
        ("PATCH", "/api/v1/vertices/1", {"name": "B"}),
        ("DELETE", "/api/v1/vertices/1", None),
        ("GET", "/api/v1/distances", None),
        ("PUT", "/api/v1/distances", {"items": []}),
        ("DELETE", "/api/v1/distances/1/2", None),
        ("DELETE", "/api/v1/distances", None),
        ("POST", "/api/v1/solutions", None),
        ("GET", "/api/v1/solutions", None),
        ("GET", "/api/v1/solutions/1", None),
        ("GET", "/api/v1/solutions/1/report", None),
        ("GET", "/api/v1/solutions/1/image", None),
        ("DELETE", "/api/v1/solutions/1", None),
        ("GET", "/api/v1/history", None),
        ("DELETE", "/api/v1/history", None),
        ("POST", "/api/v1/auth/logout", None),
        ("PATCH", "/api/v1/users/me/password", {"current_password": "a", "new_password": "b"}),
    ]
    for method, url, body in requests:
        response = client.request(method, url, json=body, auth=None)
        assert response.status_code == 401, (method, url, response.text)


def test_error_response_hides_internals(tmp_path, monkeypatch):
    database = tmp_path / "tsp.sqlite3"
    with TestClient(create_app(database, auth_limit=10_000)) as client:
        register_and_login(client)
        ids = add_vertices(client, ["A", "B", "C"])
        fill_matrix(client, ids, [[0, 1, 2], [2, 0, 1], [1, 2, 0]])
        solution = client.post("/api/v1/solutions").json()

    def boom(_):
        raise RuntimeError("секретный путь C:/temp/tsp.sqlite3")

    monkeypatch.setattr("tsp.app.build_report", boom)
    with TestClient(
        create_app(database, auth_limit=10_000), raise_server_exceptions=False
    ) as broken:
        login(broken)
        response = broken.get(f"/api/v1/solutions/{solution['id']}/report")
    assert response.status_code == 500
    assert response.json()["detail"] == "Внутренняя ошибка сервера"
    assert "Traceback" not in response.text
    assert "tsp.sqlite3" not in response.text

    with TestClient(create_app(database, auth_limit=10_000)) as client:
        login(client)
        assert client.post(
            "/api/v1/vertices", content="{не json}".encode(),
            headers={"content-type": "application/json"},
        ).status_code == 422
