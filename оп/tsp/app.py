from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import sqlite3
import time
from collections import deque
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from threading import Lock

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import plotting, solver
from .report import build_report
from .signing import request_signature

SIGNATURE_PATTERN = re.compile(r"[0-9a-f]{32}")
VERTEX_NAME_MAX = 64

CLIENT_IP: ContextVar[str | None] = ContextVar("client_ip", default=None)


def utc_now():
    return datetime.now(timezone.utc).isoformat()


def utc_before(value):
    if value.tzinfo is None or value.utcoffset() is None:
        raise HTTPException(422, "Укажите часовой пояс для даты и времени")
    return value.astimezone(timezone.utc).isoformat()


class RateLimiter:

    def __init__(self, limit=10, window=60.0):
        self.limit = limit
        self.window = window
        self._hits: dict[str, deque[float]] = {}
        self._lock = Lock()

    def retry_after(self, key):
        now = time.monotonic()
        with self._lock:
            bucket = deque(
                moment
                for moment in self._hits.get(key, ())
                if now - moment < self.window
            )
            if len(bucket) >= self.limit:
                self._hits[key] = bucket
                return max(1, int(self.window - (now - bucket[0])) + 1)
            bucket.append(now)
            self._hits[key] = bucket
            if len(self._hits) > 10_000:
                self._hits = {
                    name: values
                    for name, values in self._hits.items()
                    if values and now - values[-1] < self.window
                }
        return 0


class Credentials(BaseModel):
    username: str
    password: str


class PasswordChange(BaseModel):
    old_password: str
    new_password: str


class VertexCreate(BaseModel):
    name: str
    x: float | None = None
    y: float | None = None


class VertexPatch(BaseModel):
    name: str | None = None
    x: float | None = None
    y: float | None = None
    version: int | None = None


class DistanceItem(BaseModel):
    from_id: int
    to_id: int
    distance: float = Field(ge=0)


class DistanceBulk(BaseModel):
    items: list[DistanceItem]
    symmetric: bool = True


def check_password_format(password):
    if len(password) < 4:
        raise HTTPException(400, "Пароль должен быть не короче 4 символов")


def hash_password(password):
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def verify_password(password, stored_hash):
    return hmac.compare_digest(hash_password(password), stored_hash)


def check_vertex_name(name):
    if name is None:
        raise HTTPException(422, "Укажите название вершины")
    cleaned = name.strip()
    if not cleaned:
        raise HTTPException(422, "Название вершины не может быть пустым")
    if len(cleaned) > VERTEX_NAME_MAX:
        raise HTTPException(
            422, f"Название вершины не должно быть длиннее {VERTEX_NAME_MAX} символов"
        )
    if any(character < " " for character in cleaned):
        raise HTTPException(422, "Название вершины содержит недопустимые символы")
    return cleaned


def create_app(database_path=None, *, auth_limit=10, auth_window=60.0):
    base = Path(__file__).resolve().parent.parent / "data"
    database_path = Path(database_path or os.getenv("TSP_DB", base / "tsp.sqlite3"))
    database_path.parent.mkdir(parents=True, exist_ok=True)

    def connect():
        connection = sqlite3.connect(
            database_path, check_same_thread=False, isolation_level=None, timeout=10.0
        )
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 5000")
        connection.execute("PRAGMA journal_mode = WAL")
        return connection

    @contextmanager
    def transaction(connection):
        connection.execute("BEGIN IMMEDIATE")
        try:
            yield connection
        except BaseException:
            connection.rollback()
            raise
        connection.commit()

    with connect() as connection:
        connection.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                username TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                created_at TEXT NOT NULL,
                is_active INTEGER NOT NULL DEFAULT 1,
                api_key TEXT
            );
            CREATE TABLE IF NOT EXISTS vertices (
                id INTEGER PRIMARY KEY,
                owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                name TEXT NOT NULL,
                x REAL,
                y REAL,
                version INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            CREATE UNIQUE INDEX IF NOT EXISTS vertex_owner_name
                ON vertices(owner_id, name);
            CREATE TABLE IF NOT EXISTS distances (
                from_id INTEGER NOT NULL REFERENCES vertices(id) ON DELETE CASCADE,
                to_id INTEGER NOT NULL REFERENCES vertices(id) ON DELETE CASCADE,
                owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                distance REAL NOT NULL CHECK (distance >= 0),
                updated_at TEXT NOT NULL,
                PRIMARY KEY (from_id, to_id)
            );
            CREATE TABLE IF NOT EXISTS solutions (
                id INTEGER PRIMARY KEY,
                owner_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                length REAL NOT NULL,
                nodes_explored INTEGER NOT NULL,
                route TEXT NOT NULL,
                vertices TEXT NOT NULL,
                edges TEXT NOT NULL,
                steps TEXT NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS action_history (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                action TEXT NOT NULL,
                object_type TEXT NOT NULL,
                object_id INTEGER,
                result TEXT NOT NULL,
                created_at TEXT NOT NULL,
                client_ip TEXT
            );
            CREATE INDEX IF NOT EXISTS history_user_date
                ON action_history(user_id, created_at);
            CREATE INDEX IF NOT EXISTS solution_owner_date
                ON solutions(owner_id, created_at);
            """)
        columns = {row["name"] for row in connection.execute("PRAGMA table_info(users)")}
        if "api_key" not in columns:
            connection.execute("ALTER TABLE users ADD COLUMN api_key TEXT")

    app = FastAPI(
        title="Задача коммивояжёра — метод ветвей и границ",
        version="1.0.0",
        description=(
            "REST API для ведения графа, матрицы расстояний и решения задачи "
            "коммивояжёра методом ветвей и границ."
        ),
    )
    limiter = RateLimiter(limit=auth_limit, window=auth_window)

    def get_db():
        connection = connect()
        try:
            yield connection
        finally:
            connection.close()

    nonce_lock = Lock()
    used_nonces: dict[tuple[int, str], float] = {}

    async def require_session(
        request: Request,
        authorization: str = Header(default=""),
        x_timestamp: str = Header(default="", alias="X-Timestamp"),
        x_nonce: str = Header(default="", alias="X-Nonce"),
        connection: sqlite3.Connection = Depends(get_db),
    ) -> sqlite3.Row:
        if (
            not authorization.startswith("Bearer ")
            or not x_timestamp
            or not x_nonce
        ):
            raise HTTPException(401, "Нет подписи, времени или nonce")
        signature = authorization[7:]
        if not SIGNATURE_PATTERN.fullmatch(signature):
            raise HTTPException(401, "Некорректная подпись")
        try:
            timestamp = int(x_timestamp) / 1000
        except (ValueError, OverflowError):
            raise HTTPException(401, "Некорректное время") from None
        now = time.time()
        if abs(now - timestamp) > 300 or len(x_nonce) > 128:
            raise HTTPException(401, "Запрос просрочен или некорректен")
        try:
            body = (await request.body()).decode("utf-8")
        except UnicodeDecodeError:
            raise HTTPException(400, "Тело запроса должно быть в UTF-8") from None
        users = connection.execute(
            """SELECT id, username, api_key FROM users
               WHERE is_active = 1 AND api_key IS NOT NULL"""
        ).fetchall()
        for user in users:
            expected = request_signature(
                request.method,
                request.scope["path"],
                request.scope["query_string"],
                body,
                x_timestamp,
                x_nonce,
                user["api_key"],
            )
            if hmac.compare_digest(expected, signature):
                with nonce_lock:
                    for key, expires in list(used_nonces.items()):
                        if expires < now:
                            del used_nonces[key]
                    key = (user["id"], x_nonce)
                    if key in used_nonces:
                        raise HTTPException(401, "Повторный запрос")
                    used_nonces[key] = timestamp + 300
                return user
        raise HTTPException(401, "Подпись недействительна")

    async def require_user(user: sqlite3.Row = Depends(require_session)) -> int:
        return user["id"]

    def log_action(
        connection, user_id, action, object_type, object_id=None, result="success"
    ):
        connection.execute(
            """INSERT INTO action_history
               (user_id, action, object_type, object_id, result, created_at, client_ip)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                user_id,
                action,
                object_type,
                object_id,
                result,
                utc_now(),
                CLIENT_IP.get(),
            ),
        )

    def client_key(request: Request):
        return request.client.host if request.client else "unknown"

    def limit_auth(request: Request, scope: str):
        key = f"{scope}:{client_key(request)}"
        retry = limiter.retry_after(key)
        if retry:
            raise HTTPException(
                429,
                "Слишком много попыток. Повторите запрос позже.",
                headers={"Retry-After": str(retry)},
            )

    def vertex_payload(row):
        return {
            "id": row["id"],
            "name": row["name"],
            "x": row["x"],
            "y": row["y"],
            "version": row["version"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def load_vertex(connection, user_id, vertex_id):
        return connection.execute(
            "SELECT * FROM vertices WHERE id = ? AND owner_id = ?",
            (vertex_id, user_id),
        ).fetchone()

    def solution_summary(row):
        vertices = json.loads(row["vertices"])
        route_ids = json.loads(row["route"])
        names = {vertex["id"]: vertex["name"] for vertex in vertices}
        return {
            "id": row["id"],
            "length": row["length"],
            "nodes_explored": row["nodes_explored"],
            "created_at": row["created_at"],
            "vertices_count": len(vertices),
            "route_ids": route_ids,
            "route": [
                {"id": vertex_id, "name": names.get(vertex_id, str(vertex_id))}
                for vertex_id in route_ids
            ],
        }

    def load_solution(connection, user_id, solution_id):
        row = connection.execute(
            "SELECT * FROM solutions WHERE id = ? AND owner_id = ?",
            (solution_id, user_id),
        ).fetchone()
        if row is None:
            with transaction(connection):
                log_action(
                    connection,
                    user_id,
                    "view_solution",
                    "solution",
                    solution_id,
                    "rejected",
                )
            raise HTTPException(404, "Решение не найдено")
        return row

    def solution_detail(row):
        data = solution_summary(row)
        vertices = json.loads(row["vertices"])
        edges = json.loads(row["edges"])
        index = {vertex["id"]: position for position, vertex in enumerate(vertices)}
        matrix = [[None] * len(vertices) for _ in vertices]
        for start, end, distance in edges:
            matrix[index[start]][index[end]] = distance
        data.update(
            {
                "vertices": vertices,
                "edges": [
                    {"from_id": start, "to_id": end, "distance": distance}
                    for start, end, distance in edges
                ],
                "matrix": matrix,
                "steps": json.loads(row["steps"]),
            }
        )
        return data

    @app.middleware("http")
    async def remember_client(request: Request, call_next):
        CLIENT_IP.set(request.client.host if request.client else None)
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        return response

    @app.exception_handler(Exception)
    async def unhandled_error(request: Request, error: Exception):
        return JSONResponse(
            status_code=500, content={"detail": "Внутренняя ошибка сервера"}
        )



    @app.post("/api/auth/register", status_code=201)
    def register(
        credentials: Credentials,
        request: Request,
        connection: sqlite3.Connection = Depends(get_db),
    ):
        limit_auth(request, "register")
        if not credentials.username.strip():
            raise HTTPException(400, "Логин не должен быть пустым")
        check_password_format(credentials.password)
        password_hash = hash_password(credentials.password)
        try:
            with transaction(connection):
                user_id = connection.execute(
                    """INSERT INTO users (username, password_hash, created_at, api_key)
                       VALUES (?, ?, ?, NULL)""",
                    (credentials.username, password_hash, utc_now()),
                ).lastrowid
                log_action(connection, user_id, "register", "user", user_id)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Пользователь уже существует") from None
        return {
            "id": user_id,
            "username": credentials.username,
            "message": "Регистрация прошла успешно",
        }

    @app.post("/api/auth/login")
    def login(
        credentials: Credentials,
        request: Request,
        connection: sqlite3.Connection = Depends(get_db),
    ):
        limit_auth(request, "login")
        user = connection.execute(
            "SELECT id, password_hash FROM users WHERE username = ? AND is_active = 1",
            (credentials.username,),
        ).fetchone()
        if user is None or not verify_password(
            credentials.password, user["password_hash"]
        ):
            if user is not None:
                with transaction(connection):
                    log_action(
                        connection, user["id"], "login", "user", result="rejected"
                    )
            raise HTTPException(401, "Неверный логин или пароль")

        api_key = secrets.token_hex(32)
        with transaction(connection):
            updated = connection.execute(
                """UPDATE users SET api_key = ?
                   WHERE id = ? AND password_hash = ? AND is_active = 1""",
                (api_key, user["id"], user["password_hash"]),
            )
            if updated.rowcount != 1:
                raise HTTPException(401, "Неверный логин или пароль")
            log_action(connection, user["id"], "login", "user")
        return {
            "message": "Успешная авторизация",
            "api_key": api_key,
            "signature_algorithm": "MD5",
        }

    @app.patch("/api/auth/password")
    def change_password(
        change: PasswordChange,
        session: sqlite3.Row = Depends(require_session),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        user_id = session["id"]
        user = connection.execute(
            "SELECT password_hash FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        if user is None:
            raise HTTPException(401, "Требуется авторизация")
        old_hash = user["password_hash"]
        if not verify_password(change.old_password, old_hash):
            with transaction(connection):
                log_action(
                    connection, user_id, "change_password", "user", result="rejected"
                )
            raise HTTPException(400, "Старый пароль неверный")
        if len(change.new_password) < 4:
            raise HTTPException(400, "Новый пароль должен быть не короче 4 символов")
        if change.old_password == change.new_password:
            raise HTTPException(400, "Новый пароль совпадает со старым")
        password_hash = hash_password(change.new_password)
        with transaction(connection):
            updated = connection.execute(
                """UPDATE users SET password_hash = ?, api_key = NULL
                   WHERE id = ? AND password_hash = ? AND api_key = ? AND is_active = 1""",
                (password_hash, user_id, old_hash, session["api_key"]),
            )
            if updated.rowcount != 1:
                raise HTTPException(401, "Требуется авторизация")
            log_action(connection, user_id, "change_password", "user", user_id)
        return {"message": "Пароль изменён, авторизуйтесь заново"}



    @app.get("/api/v1/vertices")
    def list_vertices(
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
        search: str | None = None,
        sort: str = Query("name", pattern="^(name|created_at|id)$"),
        order: str = Query("asc", pattern="^(asc|desc)$"),
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ):
        filters = ["owner_id = ?"]
        params: list = [user_id]
        if search:
            filters.append("name LIKE ?")
            params.append(f"%{search}%")
        where = " AND ".join(filters)
        total = connection.execute(
            f"SELECT COUNT(*) FROM vertices WHERE {where}", params
        ).fetchone()[0]
        rows = connection.execute(
            f"""SELECT * FROM vertices WHERE {where}
                ORDER BY {sort} {order.upper()}, id ASC
                LIMIT ? OFFSET ?""",
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
        with transaction(connection):
            log_action(connection, user_id, "list_vertices", "vertex")
        return {
            "items": [vertex_payload(row) for row in rows],
            "total": total,
            "page": page,
        }

    @app.post("/api/v1/vertices", status_code=201)
    def create_vertex(
        payload: VertexCreate,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        name = check_vertex_name(payload.name)
        now = utc_now()
        try:
            with transaction(connection):
                vertex_id = connection.execute(
                    """INSERT INTO vertices (owner_id, name, x, y, created_at, updated_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (user_id, name, payload.x, payload.y, now, now),
                ).lastrowid
                log_action(connection, user_id, "create_vertex", "vertex", vertex_id)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Вершина с таким названием уже есть") from None
        row = load_vertex(connection, user_id, vertex_id)
        return vertex_payload(row)

    @app.get("/api/v1/vertices/{vertex_id}")
    def get_vertex(
        vertex_id: int,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        row = load_vertex(connection, user_id, vertex_id)
        if row is None:
            with transaction(connection):
                log_action(
                    connection, user_id, "view_vertex", "vertex", vertex_id, "rejected"
                )
            raise HTTPException(404, "Вершина не найдена")
        with transaction(connection):
            log_action(connection, user_id, "view_vertex", "vertex", vertex_id)
        return vertex_payload(row)

    @app.patch("/api/v1/vertices/{vertex_id}")
    def update_vertex(
        vertex_id: int,
        payload: VertexPatch,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        row = load_vertex(connection, user_id, vertex_id)
        if row is None:
            raise HTTPException(404, "Вершина не найдена")
        changes = payload.model_fields_set
        if not changes - {"version"}:
            raise HTTPException(422, "Не указаны поля для изменения")
        if payload.version is not None and payload.version != row["version"]:
            raise HTTPException(
                409, "Вершина изменена другим запросом, обновите данные"
            )

        name = row["name"] if "name" not in changes else check_vertex_name(payload.name)
        x = row["x"] if "x" not in changes else payload.x
        y = row["y"] if "y" not in changes else payload.y
        try:
            with transaction(connection):
                updated = connection.execute(
                    """UPDATE vertices
                       SET name = ?, x = ?, y = ?, version = version + 1, updated_at = ?
                       WHERE id = ? AND owner_id = ? AND version = ?""",
                    (name, x, y, utc_now(), vertex_id, user_id, row["version"]),
                )
                if updated.rowcount != 1:
                    raise HTTPException(
                        409, "Вершина изменена другим запросом, обновите данные"
                    )
                log_action(connection, user_id, "update_vertex", "vertex", vertex_id)
        except sqlite3.IntegrityError:
            raise HTTPException(409, "Вершина с таким названием уже есть") from None
        return vertex_payload(load_vertex(connection, user_id, vertex_id))

    @app.delete("/api/v1/vertices/{vertex_id}", status_code=204)
    def delete_vertex(
        vertex_id: int,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        with transaction(connection):
            deleted = connection.execute(
                "DELETE FROM vertices WHERE id = ? AND owner_id = ?",
                (vertex_id, user_id),
            )
            if deleted.rowcount != 1:
                log_action(
                    connection,
                    user_id,
                    "delete_vertex",
                    "vertex",
                    vertex_id,
                    "rejected",
                )
                raise HTTPException(404, "Вершина не найдена")
            log_action(connection, user_id, "delete_vertex", "vertex", vertex_id)
        return Response(status_code=204)



    @app.get("/api/v1/distances")
    def get_distances(
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        vertices = connection.execute(
            "SELECT id, name FROM vertices WHERE owner_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()
        index = {row["id"]: position for position, row in enumerate(vertices)}
        size = len(vertices)
        matrix = [[None] * size for _ in range(size)]
        rows = connection.execute(
            "SELECT from_id, to_id, distance FROM distances WHERE owner_id = ?",
            (user_id,),
        ).fetchall()
        for row in rows:
            matrix[index[row["from_id"]]][index[row["to_id"]]] = row["distance"]
        pairs_total = size * (size - 1)
        filled = sum(1 for row in rows)
        with transaction(connection):
            log_action(connection, user_id, "list_distances", "distance")
        return {
            "vertices": [dict(row) for row in vertices],
            "matrix": matrix,
            "pairs_total": pairs_total,
            "pairs_filled": filled,
            "pairs_missing": max(0, pairs_total - filled),
        }

    @app.put("/api/v1/distances")
    def set_distances(
        payload: DistanceBulk,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        if not payload.items:
            raise HTTPException(422, "Список расстояний пуст")
        owned = {
            row["id"]
            for row in connection.execute(
                "SELECT id FROM vertices WHERE owner_id = ?", (user_id,)
            ).fetchall()
        }
        prepared = []
        for item in payload.items:
            if item.from_id == item.to_id:
                raise HTTPException(422, "Расстояние вершины до самой себя не задаётся")
            if item.from_id not in owned or item.to_id not in owned:
                raise HTTPException(404, "Вершина не найдена")
            prepared.append((item.from_id, item.to_id, item.distance))
        now = utc_now()
        with transaction(connection):
            for start, end, distance in prepared:
                connection.execute(
                    """INSERT INTO distances (from_id, to_id, owner_id, distance, updated_at)
                       VALUES (?, ?, ?, ?, ?)
                       ON CONFLICT(from_id, to_id) DO UPDATE SET
                           distance = excluded.distance,
                           updated_at = excluded.updated_at""",
                    (start, end, user_id, distance, now),
                )
                if payload.symmetric:
                    connection.execute(
                        """INSERT INTO distances (from_id, to_id, owner_id, distance, updated_at)
                           VALUES (?, ?, ?, ?, ?)
                           ON CONFLICT(from_id, to_id) DO UPDATE SET
                               distance = excluded.distance,
                               updated_at = excluded.updated_at""",
                        (end, start, user_id, distance, now),
                    )
            log_action(connection, user_id, "set_distance", "distance")
        return {"saved": len(prepared)}

    @app.delete("/api/v1/distances/{from_id}/{to_id}", status_code=204)
    def delete_distance(
        from_id: int,
        to_id: int,
        symmetric: bool = Query(False),
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        with transaction(connection):
            deleted = connection.execute(
                "DELETE FROM distances WHERE from_id = ? AND to_id = ? AND owner_id = ?",
                (from_id, to_id, user_id),
            ).rowcount
            if symmetric:
                deleted += connection.execute(
                    "DELETE FROM distances WHERE from_id = ? AND to_id = ? AND owner_id = ?",
                    (to_id, from_id, user_id),
                ).rowcount
            if deleted == 0:
                raise HTTPException(404, "Расстояние не найдено")
            log_action(connection, user_id, "delete_distance", "distance")
        return Response(status_code=204)

    @app.delete("/api/v1/distances")
    def clear_distances(
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        with transaction(connection):
            deleted = connection.execute(
                "DELETE FROM distances WHERE owner_id = ?", (user_id,)
            ).rowcount
            log_action(connection, user_id, "clear_distances", "distance")
        return {"deleted": deleted}



    @app.post("/api/v1/solutions", status_code=201)
    def solve_task(
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        vertices = connection.execute(
            "SELECT id, name, x, y FROM vertices WHERE owner_id = ? ORDER BY id ASC",
            (user_id,),
        ).fetchall()
        if len(vertices) < 2:
            raise HTTPException(422, "Для решения нужно не меньше двух вершин")
        if len(vertices) > solver.MAX_VERTICES:
            raise HTTPException(
                422,
                f"Поддерживается не больше {solver.MAX_VERTICES} вершин в одном графе",
            )
        index = {row["id"]: position for position, row in enumerate(vertices)}
        size = len(vertices)
        matrix = [[None] * size for _ in range(size)]
        distances = connection.execute(
            "SELECT from_id, to_id, distance FROM distances WHERE owner_id = ?",
            (user_id,),
        ).fetchall()
        for row in distances:
            matrix[index[row["from_id"]]][index[row["to_id"]]] = row["distance"]

        try:
            result = solver.solve(matrix, [row["name"] for row in vertices])
        except solver.MatrixError as error:
            raise HTTPException(422, str(error)) from None
        except solver.RouteNotFound as error:
            raise HTTPException(409, str(error)) from None
        except solver.SearchLimitExceeded as error:
            raise HTTPException(409, str(error)) from None

        route_ids = [vertices[position]["id"] for position in result["route"]]
        snapshot = [
            {"id": row["id"], "name": row["name"], "x": row["x"], "y": row["y"]}
            for row in vertices
        ]
        edges = [(row["from_id"], row["to_id"], row["distance"]) for row in distances]
        created_at = utc_now()
        with transaction(connection):
            solution_id = connection.execute(
                """INSERT INTO solutions
                   (owner_id, length, nodes_explored, route, vertices, edges, steps, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    user_id,
                    result["length"],
                    result["nodes_explored"],
                    json.dumps(route_ids),
                    json.dumps(snapshot, ensure_ascii=False),
                    json.dumps(edges),
                    json.dumps(result["steps"], ensure_ascii=False),
                    created_at,
                ),
            ).lastrowid
            log_action(connection, user_id, "solve", "solution", solution_id)

        row = connection.execute(
            "SELECT * FROM solutions WHERE id = ?", (solution_id,)
        ).fetchone()
        return solution_summary(row)

    @app.get("/api/v1/solutions")
    def list_solutions(
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ):
        total = connection.execute(
            "SELECT COUNT(*) FROM solutions WHERE owner_id = ?", (user_id,)
        ).fetchone()[0]
        rows = connection.execute(
            """SELECT * FROM solutions WHERE owner_id = ?
               ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?""",
            (user_id, page_size, (page - 1) * page_size),
        ).fetchall()
        with transaction(connection):
            log_action(connection, user_id, "list_solutions", "solution")
        return {
            "items": [solution_summary(row) for row in rows],
            "total": total,
            "page": page,
        }

    @app.get("/api/v1/solutions/{solution_id}")
    def get_solution(
        solution_id: int,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        row = load_solution(connection, user_id, solution_id)
        with transaction(connection):
            log_action(connection, user_id, "view_solution", "solution", solution_id)
        return solution_detail(row)

    @app.get("/api/v1/solutions/{solution_id}/report")
    def get_report(
        solution_id: int,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        row = load_solution(connection, user_id, solution_id)
        text = build_report(solution_detail(row))
        with transaction(connection):
            log_action(connection, user_id, "view_report", "solution", solution_id)
        return Response(content=text, media_type="text/markdown; charset=utf-8")

    @app.get("/api/v1/solutions/{solution_id}/image")
    def get_image(
        solution_id: int,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        row = load_solution(connection, user_id, solution_id)
        detail = solution_detail(row)
        image = plotting.render_route(
            detail["vertices"],
            detail["route_ids"],
            detail["length"],
            [
                (edge["from_id"], edge["to_id"], edge["distance"])
                for edge in detail["edges"]
            ],
        )
        with transaction(connection):
            log_action(connection, user_id, "view_image", "solution", solution_id)
        return Response(content=image, media_type="image/png")

    @app.delete("/api/v1/solutions/{solution_id}", status_code=204)
    def delete_solution(
        solution_id: int,
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
    ):
        with transaction(connection):
            deleted = connection.execute(
                "DELETE FROM solutions WHERE id = ? AND owner_id = ?",
                (solution_id, user_id),
            )
            if deleted.rowcount != 1:
                raise HTTPException(404, "Решение не найдено")
            log_action(connection, user_id, "delete_solution", "solution", solution_id)
        return Response(status_code=204)



    @app.get("/api/v1/history")
    def list_history(
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
        action: str | None = None,
        result: str | None = None,
        before: datetime | None = None,
        page: int = Query(1, ge=1),
        page_size: int = Query(20, ge=1, le=100),
    ):
        filters = ["user_id = ?"]
        params: list = [user_id]
        if action is not None:
            filters.append("action = ?")
            params.append(action)
        if result is not None:
            filters.append("result = ?")
            params.append(result)
        if before is not None:
            filters.append("created_at < ?")
            params.append(utc_before(before))
        where = " AND ".join(filters)
        total = connection.execute(
            f"SELECT COUNT(*) FROM action_history WHERE {where}", params
        ).fetchone()[0]
        rows = connection.execute(
            f"""SELECT id, action, object_type, object_id, result, created_at, client_ip
                FROM action_history WHERE {where}
                ORDER BY created_at DESC, id DESC LIMIT ? OFFSET ?""",
            (*params, page_size, (page - 1) * page_size),
        ).fetchall()
        with transaction(connection):
            log_action(connection, user_id, "view_history", "history")
        return {"items": [dict(row) for row in rows], "total": total, "page": page}

    @app.delete("/api/v1/history")
    def delete_history(
        user_id: int = Depends(require_user),
        connection: sqlite3.Connection = Depends(get_db),
        before: datetime | None = None,
    ):
        query = "DELETE FROM action_history WHERE user_id = ?"
        params: list = [user_id]
        if before is not None:
            query += " AND created_at < ?"
            params.append(utc_before(before))
        with transaction(connection):
            count = connection.execute(query, params).rowcount

            log_action(connection, user_id, "delete_history", "history")
        return {"deleted": count}

    return app


app = create_app()
