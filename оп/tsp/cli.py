import argparse
import getpass
import json as jsonlib
import re
import time
import uuid
import warnings
from contextlib import closing, suppress
from dataclasses import dataclass
from datetime import date, datetime, time as day_time, timezone
from pathlib import Path

import httpx

from .signing import request_signature

DEFAULT_SERVER = "http://127.0.0.1:8000"
API = "/api/v1"
AUTH_API = "/api"
PAGE_SIZE = 20
NETWORK_ERROR = (
    "Не удалось связаться с сервером. Проверьте, что он запущен, и адрес в --server."
)
HISTORY_ACTIONS = {
    "register": "Регистрация",
    "login": "Вход",
    "change_password": "Смена пароля",
    "create_vertex": "Добавление вершины",
    "update_vertex": "Изменение вершины",
    "delete_vertex": "Удаление вершины",
    "list_vertices": "Список вершин",
    "view_vertex": "Просмотр вершины",
    "list_distances": "Просмотр матрицы",
    "set_distance": "Задание расстояния",
    "delete_distance": "Удаление расстояния",
    "clear_distances": "Очистка матрицы",
    "solve": "Решение задачи",
    "list_solutions": "Список решений",
    "view_solution": "Просмотр решения",
    "view_report": "Просмотр отчёта",
    "view_image": "Просмотр изображения",
    "delete_solution": "Удаление решения",
    "view_history": "Просмотр истории",
    "delete_history": "Очистка истории",
}
HISTORY_RESULTS = {"success": "Успешно", "rejected": "Отклонено"}


class MenuError(Exception):
    pass


@dataclass(frozen=True)
class Session:
    api_key: str


def read_line(prompt, reader=None):
    if reader is None:
        reader = input
    while True:
        try:
            line = reader(prompt)

            line.encode("utf-8")
            return line
        except UnicodeError:
            print("Не удалось прочитать строку в UTF-8. Введите её заново.")


def choose(options, prompt="Выберите номер > ", *, default=None):
    for number, label in options.items():
        print(f"{number}. {label}")
    while True:
        value = read_line(prompt).strip()
        if not value and default is not None:
            return default
        if value in options:
            return value
        print("Введите номер из меню.")


def choose_filter(labels, prompt):
    values = list(labels)
    options = {
        str(number): labels[value] for number, value in enumerate(values, start=1)
    }
    number = choose(options, prompt, default="")
    return values[int(number) - 1] if number else None


def read_date(prompt):
    while True:
        value = read_line(prompt).strip()
        if not value:
            return None
        try:
            day = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            if day.isoformat() == value:
                return day
        print("Введите дату в формате ГГГГ-ММ-ДД или нажмите Enter.")


def read_number(prompt, *, minimum=None):
    while True:
        value = read_line(prompt).strip().replace(",", ".")
        if not value:
            return None
        try:
            number = float(value)
        except ValueError:
            print("Введите число, например 12 или 12,5.")
            continue
        if minimum is not None and number < minimum:
            print(f"Значение должно быть не меньше {minimum:g}.")
            continue
        return number


def read_id(prompt):
    value = read_line(prompt).strip()
    if not value:
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 19:
        raise MenuError("Введите положительный числовой идентификатор.")
    number = int(value)
    if not 1 <= number <= 2**63 - 1:
        raise MenuError("Введите положительный числовой идентификатор.")
    return number


def read_password(prompt):

    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return read_line(prompt, getpass.getpass)
        except getpass.GetPassWarning:
            raise MenuError(
                "Откройте обычный терминал, чтобы ввести пароль скрыто."
            ) from None


def read_new_password(prompt):
    password = read_password(prompt)
    if password != read_password("Повторите пароль > "):
        raise MenuError("Пароли не совпадают.")
    return password


def json_object(response):
    try:
        data = response.json()
    except ValueError:
        data = None
    if not isinstance(data, dict):
        raise MenuError("Сервер вернул неожиданный ответ.")
    return data


def save_binary(response, path):
    output = path.open("xb")
    try:
        with output:
            for chunk in response.iter_bytes():
                output.write(chunk)
    except BaseException:
        with suppress(OSError):
            path.unlink()
        raise


def save_text(text, path):
    path.write_text(text, encoding="utf-8")


class TspCLI:
    def __init__(self, client: httpx.Client):
        self.client = client
        self.session: Session | None = None

    def run(self):
        guest_actions = {
            "1": ("Войти", self.login),
            "2": ("Зарегистрироваться", self.register),
        }
        account_actions = {
            "1": ("Вершины графа", self.vertices_menu),
            "2": ("Матрица расстояний", self.distances_menu),
            "3": ("Решить задачу", self.solve_task),
            "4": ("История решений", self.solutions_menu),
            "5": ("История действий", self.history_menu),
            "6": ("Сменить пароль", self.change_password),
            "7": ("Выйти из аккаунта", self.logout),
        }
        try:
            while True:
                actions = guest_actions if self.session is None else account_actions
                print("\nЗадача коммивояжёра")
                options = {number: label for number, (label, _) in actions.items()}
                choice = choose({**options, "0": "Закрыть программу"})
                if choice == "0":
                    break
                _, action = actions[choice]
                try:
                    action()
                except MenuError as error:
                    print(error)
                except httpx.RequestError:
                    print(NETWORK_ERROR)
        except (EOFError, KeyboardInterrupt):
            print()
        finally:
            self.session = None
        print("Работа завершена.")

    def request(
        self,
        method,
        path,
        *,
        api=API,
        params=None,
        json=None,
        protected=True,
        stream=False,
    ):
        body = b""
        headers = {}
        if json is not None:
            body = jsonlib.dumps(
                json, ensure_ascii=False, separators=(",", ":")
            ).encode("utf-8")
            headers["Content-Type"] = "application/json; charset=utf-8"
        request = self.client.build_request(
            method,
            f"{api}{path}",
            params=params,
            content=body if json is not None else None,
            headers=headers,
        )
        if protected:
            if self.session is None:
                raise MenuError("Сначала войдите в аккаунт.")
            timestamp = str(int(time.time() * 1000))
            nonce = str(uuid.uuid4())
            signature = request_signature(
                request.method,
                request.url.path,
                request.url.query,
                request.content,
                timestamp,
                nonce,
                self.session.api_key,
            )
            request.headers["Authorization"] = f"Bearer {signature}"
            request.headers["X-Timestamp"] = timestamp
            request.headers["X-Nonce"] = nonce

        response = self.client.send(
            request, auth=None, stream=stream, follow_redirects=False
        )
        if response.is_success:
            return response
        with closing(response):
            if protected and response.status_code == 401:
                self.session = None
                raise MenuError("Сессия завершена. Войдите снова.")
            if response.status_code < 500:
                response.read()
                with suppress(ValueError):
                    payload = response.json()
                    detail = (
                        payload.get("detail") if isinstance(payload, dict) else None
                    )
                    if isinstance(detail, str) and detail != "Not Found":
                        raise MenuError(detail)
            raise MenuError(f"Сервер не выполнил запрос (HTTP {response.status_code}).")



    def register(self):
        username = read_line("Имя пользователя > ").strip()
        password = read_new_password("Пароль > ")
        response = self.request(
            "POST",
            "/auth/register",
            api=AUTH_API,
            protected=False,
            json={"username": username, "password": password},
        )
        data = json_object(response)
        if not isinstance(data.get("id"), int):
            raise MenuError("Сервер вернул неожиданный ответ.")
        print(data.get("message") or "Регистрация прошла успешно")

    def login(self):
        username = read_line("Имя пользователя > ").strip()
        password = read_password("Пароль > ")
        response = self.request(
            "POST",
            "/auth/login",
            api=AUTH_API,
            protected=False,
            json={"username": username, "password": password},
        )
        data = json_object(response)
        api_key = data.get("api_key")
        if not isinstance(api_key, str) or not re.fullmatch(r"[0-9a-f]{64}", api_key):
            raise MenuError("Сервер не вернул ключ доступа.")
        self.session = Session(api_key)
        print(data.get("message") or "Успешная авторизация")

    def logout(self):
        self.session = None
        print("Вы вышли из аккаунта.")

    def change_password(self):
        current = read_password("Текущий пароль > ")
        new = read_new_password("Новый пароль > ")
        response = self.request(
            "PATCH",
            "/auth/password",
            api=AUTH_API,
            json={"old_password": current, "new_password": new},
        )
        data = json_object(response)
        self.session = None
        print(data.get("message") or "Пароль изменён, авторизуйтесь заново")



    def vertices_menu(self):
        actions = {
            "1": ("Список вершин", self.list_vertices),
            "2": ("Добавить вершину", self.create_vertex),
            "3": ("Изменить вершину", self.update_vertex),
            "4": ("Удалить вершину", self.delete_vertex),
        }
        self.submenu("Вершины графа", actions)

    def list_vertices(self):
        search = read_line("Часть названия (Enter — все) > ").strip()
        sorting = {
            "1": ("По названию", "name", "asc"),
            "2": ("Сначала новые", "created_at", "desc"),
            "3": ("Сначала старые", "created_at", "asc"),
        }
        choice = choose(
            {number: label for number, (label, _, _) in sorting.items()},
            "Сортировка (Enter — по названию) > ",
            default="1",
        )
        _, sort, order = sorting[choice]
        params = {"sort": sort, "order": order}
        if search:
            params["search"] = search
        self.list_pages("/vertices", params, self.show_vertex, "Вершин не найдено.")

    @staticmethod
    def show_vertex(vertex):
        coordinates = ""
        if vertex["x"] is not None and vertex["y"] is not None:
            coordinates = f" | ({vertex['x']:g}; {vertex['y']:g})"
        print(f"#{vertex['id']} | {vertex['name']}{coordinates}")

    def create_vertex(self):
        name = read_line("Название вершины > ").strip()
        x = read_number("Координата X для рисунка (Enter — без координаты) > ")
        y = read_number("Координата Y для рисунка (Enter — без координаты) > ")
        payload = {"name": name, "x": x, "y": y}
        response = self.request("POST", "/vertices", json=payload)
        vertex = json_object(response)
        print(f"Вершина #{vertex['id']} «{vertex['name']}» добавлена.")

    def update_vertex(self):
        vertex_id = read_id("ID вершины (Enter — отмена) > ")
        if vertex_id is None:
            return
        vertex = json_object(self.request("GET", f"/vertices/{vertex_id}"))
        print(f"Сейчас: «{vertex['name']}», версия {vertex['version']}.")
        name = read_line(
            f"Новое название (Enter — оставить «{vertex['name']}») > "
        ).strip()
        payload = {"version": vertex["version"]}
        if name:
            payload["name"] = name
        x = read_number("Новая координата X (Enter — оставить) > ")
        y = read_number("Новая координата Y (Enter — оставить) > ")
        if x is not None:
            payload["x"] = x
        if y is not None:
            payload["y"] = y
        if len(payload) == 1:
            print("Изменений нет.")
            return
        updated = json_object(
            self.request("PATCH", f"/vertices/{vertex_id}", json=payload)
        )
        print(f"Вершина «{updated['name']}» изменена, версия {updated['version']}.")

    def delete_vertex(self):
        vertex_id = read_id("ID вершины (Enter — отмена) > ")
        if vertex_id is None:
            return
        if read_line(
            "Удалить вершину и все её расстояния? (да/нет) > "
        ).strip().casefold() not in {"да", "д"}:
            print("Удаление отменено.")
            return
        self.request("DELETE", f"/vertices/{vertex_id}")
        print("Вершина удалена.")



    def distances_menu(self):
        actions = {
            "1": ("Показать матрицу", self.show_matrix),
            "2": ("Задать расстояние", self.set_distance),
            "3": ("Удалить расстояние", self.delete_distance),
            "4": ("Очистить матрицу", self.clear_distances),
        }
        self.submenu("Матрица расстояний", actions)

    def show_matrix(self):
        data = json_object(self.request("GET", "/distances"))
        vertices = data["vertices"]
        if not vertices:
            print("Вершин пока нет. Сначала добавьте вершины.")
            return
        matrix = data["matrix"]
        width = max([len(vertex["name"]) for vertex in vertices] + [4])
        header = " " * (width + 2) + " ".join(
            f"{vertex['name']:>{width}}" for vertex in vertices
        )
        print(header)
        for index, vertex in enumerate(vertices):
            cells = " ".join(
                f"{'—' if value is None else f'{value:g}':>{width}}"
                for value in matrix[index]
            )
            print(f"{vertex['name']:>{width}}  {cells}")
        print(
            f"\nЗаполнено пар: {data['pairs_filled']} из {data['pairs_total']}, "
            f"не задано: {data['pairs_missing']}."
        )

    def set_distance(self):
        from_id = read_id("ID первой вершины (Enter — отмена) > ")
        if from_id is None:
            return
        to_id = read_id("ID второй вершины > ")
        if to_id is None:
            return
        distance = read_number("Расстояние > ", minimum=0)
        if distance is None:
            return
        symmetric = read_line(
            "Задать и обратное расстояние? (да/нет) > "
        ).strip().casefold() in {"да", "д"}
        self.request(
            "PUT",
            "/distances",
            json={
                "items": [{"from_id": from_id, "to_id": to_id, "distance": distance}],
                "symmetric": symmetric,
            },
        )
        print("Расстояние сохранено.")

    def delete_distance(self):
        from_id = read_id("ID первой вершины (Enter — отмена) > ")
        if from_id is None:
            return
        to_id = read_id("ID второй вершины > ")
        if to_id is None:
            return
        symmetric = read_line(
            "Удалить и обратное расстояние? (да/нет) > "
        ).strip().casefold() in {"да", "д"}
        self.request(
            "DELETE",
            f"/distances/{from_id}/{to_id}",
            params={"symmetric": str(symmetric).lower()},
        )
        print("Расстояние удалено.")

    def clear_distances(self):
        if read_line("Удалить все расстояния? (да/нет) > ").strip().casefold() not in {
            "да",
            "д",
        }:
            print("Очистка отменена.")
            return
        data = json_object(self.request("DELETE", "/distances"))
        print(f"Удалено расстояний — {data['deleted']}.")



    def solve_task(self):
        data = json_object(self.request("POST", "/solutions"))
        route = " → ".join(item["name"] for item in data["route"])
        print(f"\nОптимальный маршрут: {route}")
        print(f"Длина маршрута: {data['length']:g}")
        print(f"Просмотрено ветвей: {data['nodes_explored']}")
        print(f"Решение сохранено под номером {data['id']}.")
        if read_line(
            "Сохранить отчёт и изображение? (да/нет) > "
        ).strip().casefold() in {"да", "д"}:
            self.save_report(data["id"])
            self.save_image(data["id"])

    def solutions_menu(self):
        actions = {
            "1": ("Список решений", self.list_solutions),
            "2": ("Подробности решения", self.show_solution),
            "3": ("Сохранить отчёт", self.save_report),
            "4": ("Сохранить изображение", self.save_image),
            "5": ("Удалить решение", self.delete_solution),
        }
        self.submenu("История решений", actions)

    def list_solutions(self):
        self.list_pages("/solutions", {}, self.show_solution_row, "Решений пока нет.")

    @staticmethod
    def show_solution_row(item):
        route = " → ".join(vertex["name"] for vertex in item["route"])
        print(
            f"#{item['id']} | {item['created_at'][:19].replace('T', ' ')} | {route} | {item['length']:g}"
        )

    def show_solution(self):
        solution_id = read_id("Номер решения (Enter — отмена) > ")
        if solution_id is None:
            return
        data = json_object(self.request("GET", f"/solutions/{solution_id}"))
        route = " → ".join(item["name"] for item in data["route"])
        print(
            f"\nРешение № {data['id']} от {data['created_at'][:19].replace('T', ' ')} UTC"
        )
        print(f"Маршрут: {route}")
        print(f"Длина: {data['length']:g}")
        print(f"Просмотрено ветвей: {data['nodes_explored']}")
        print(f"Шагов алгоритма в отчёте: {len(data['steps'])}")

    def save_report(self, solution_id=None):
        if solution_id is None:
            solution_id = read_id("Номер решения (Enter — отмена) > ")
        if solution_id is None:
            return
        with closing(
            self.request("GET", f"/solutions/{solution_id}/report", stream=True)
        ) as response:
            text = response.read().decode("utf-8")
        default_name = f"report_{solution_id}.md"
        filename = read_line(f"Путь к файлу (Enter — {default_name}) > ").strip()
        path = Path(filename or default_name).expanduser()
        try:
            save_text(text, path)
        except OSError:
            raise MenuError(
                "Не удалось сохранить файл. Проверьте путь и права записи."
            ) from None
        print(f"Отчёт сохранён в {path.absolute()}")

    def save_image(self, solution_id=None):
        if solution_id is None:
            solution_id = read_id("Номер решения (Enter — отмена) > ")
        if solution_id is None:
            return
        with closing(
            self.request("GET", f"/solutions/{solution_id}/image", stream=True)
        ) as response:
            default_name = f"route_{solution_id}.png"
            filename = read_line(f"Путь к файлу (Enter — {default_name}) > ").strip()
            try:
                path = Path(filename or default_name).expanduser()
                save_binary(response, path)
            except FileExistsError:
                raise MenuError("Файл уже существует. Укажите другое имя.") from None
            except (OSError, RuntimeError, ValueError):
                raise MenuError(
                    "Не удалось сохранить файл. Проверьте путь и права записи."
                ) from None
        print(f"Изображение сохранено в {path.absolute()}")

    def delete_solution(self):
        solution_id = read_id("Номер решения (Enter — отмена) > ")
        if solution_id is None:
            return
        if read_line("Удалить решение? (да/нет) > ").strip().casefold() not in {
            "да",
            "д",
        }:
            print("Удаление отменено.")
            return
        self.request("DELETE", f"/solutions/{solution_id}")
        print("Решение удалено.")



    def history_menu(self):
        actions = {
            "1": ("Посмотреть историю", self.list_history),
            "2": ("Очистить историю", self.clear_history),
        }
        self.submenu("История действий", actions)

    def list_history(self):
        action = choose_filter(HISTORY_ACTIONS, "Действие (Enter — все) > ")
        result = choose_filter(HISTORY_RESULTS, "Результат (Enter — все) > ")
        before = read_date("До даты ГГГГ-ММ-ДД, не включая её (Enter — все) > ")

        cutoff = datetime.now(timezone.utc)
        if before:
            cutoff = min(cutoff, datetime.combine(before, day_time.min, timezone.utc))
        params = {"before": cutoff.isoformat()}
        if action:
            params["action"] = action
        if result:
            params["result"] = result
        self.list_pages(
            "/history", params, self.show_history_entry, "Записей истории не найдено."
        )

    @staticmethod
    def show_history_entry(entry):
        timestamp = entry["created_at"][:19].replace("T", " ")
        action = HISTORY_ACTIONS.get(entry["action"], entry["action"])
        result = HISTORY_RESULTS.get(entry["result"], entry["result"])
        object_id = (
            f" | объект #{entry['object_id']}" if entry["object_id"] is not None else ""
        )
        print(f"{timestamp} UTC | {action} | {result}{object_id}")

    def clear_history(self):
        before = read_date("До даты ГГГГ-ММ-ДД (Enter — очистить всю историю) > ")
        params = {}
        if before:
            params["before"] = datetime.combine(
                before, day_time.min, timezone.utc
            ).isoformat()
            print(f"Будут удалены записи вашей истории до начала {before} по UTC.")
        else:
            print("Будут удалены все записи вашей истории.")
        if read_line("Удалить записи? (да/нет) > ").strip().casefold() not in {
            "да",
            "д",
        }:
            print("Очистка отменена.")
            return
        response = self.request("DELETE", "/history", params=params)
        print(f"Удалено записей — {json_object(response)['deleted']}.")



    def submenu(self, title, actions):
        while True:
            print(f"\n{title}")
            options = {number: label for number, (label, _) in actions.items()}
            choice = choose({**options, "0": "Назад"})
            if choice == "0":
                return
            _, action = actions[choice]
            try:
                action()
            except MenuError as error:
                print(error)
            except httpx.RequestError:
                print(NETWORK_ERROR)

    def list_pages(self, path, params, show_row, empty_message):
        page = 1
        while True:
            response = self.request(
                "GET", path, params={**params, "page": page, "page_size": PAGE_SIZE}
            )
            data = json_object(response)
            pages = max(1, (data["total"] + PAGE_SIZE - 1) // PAGE_SIZE)
            if page > pages:
                page = pages
                continue
            if not data["items"]:
                print(empty_message)
                return

            print(f"\nСтраница {page} из {pages}. Всего записей — {data['total']}.")
            for row in data["items"]:
                show_row(row)
            if pages == 1:
                return

            options = {}
            if page < pages:
                options["1"] = "Следующая страница"
            if page > 1:
                options["2"] = "Предыдущая страница"
            options["0"] = "Вернуться в меню"
            choice = choose(options)
            if choice == "0":
                return
            page += 1 if choice == "1" else -1


def server_url(value):
    try:
        url = httpx.URL(value)
    except httpx.InvalidURL:
        raise argparse.ArgumentTypeError("Введите корректный адрес сервера.") from None
    if (
        url.scheme not in {"http", "https"}
        or not url.host
        or url.userinfo
        or url.query
        or url.fragment
    ):
        raise argparse.ArgumentTypeError(
            "Укажите адрес сервера с http:// или https://."
        )
    return url


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Терминальное меню сервера «Задача коммивояжёра»."
    )
    parser.add_argument(
        "--server",
        metavar="URL",
        default=DEFAULT_SERVER,
        type=server_url,
        help=f"адрес сервера (по умолчанию {DEFAULT_SERVER})",
    )
    options = parser.parse_args(argv)
    local_server = options.server.host in {"localhost", "127.0.0.1", "::1"}
    with httpx.Client(
        base_url=options.server, timeout=30.0, trust_env=not local_server
    ) as client:
        TspCLI(client).run()


if __name__ == "__main__":
    main()
