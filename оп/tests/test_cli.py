import httpx
import pytest
from fastapi.testclient import TestClient

from tsp.app import create_app
from tsp.cli import TspCLI


@pytest.fixture
def project(tmp_path):
    database = tmp_path / "tsp.sqlite3"
    with TestClient(create_app(database, auth_limit=10_000)) as client:
        yield client


def run_menu(client, monkeypatch, capsys, answers, passwords=()):
    answers = iter(answers)
    passwords = iter(passwords)

    def enter(values):
        answer = next(values)
        return answer() if callable(answer) else answer

    monkeypatch.setattr("builtins.input", lambda _: enter(answers))
    monkeypatch.setattr("tsp.cli.getpass.getpass", lambda _: enter(passwords))
    TspCLI(client).run()
    assert next(answers, None) is None
    assert next(passwords, None) is None
    return capsys.readouterr().out


def test_cli_registers_builds_graph_and_solves(project, monkeypatch, capsys, tmp_path):
    monkeypatch.chdir(tmp_path)
    output = run_menu(
        project,
        monkeypatch,
        capsys,
        answers=[
            "2", "terminal",
            "1", "terminal",
            "1", "2", "A", "", "",
            "2", "B", "", "",
            "2", "C", "", "",
            "0",
            "2", "2", "1", "2", "5", "да",
            "2", "2", "3", "7", "да",
            "2", "3", "1", "9", "да",
            "0",
            "3", "да", "", "",
            "0",
        ],
        passwords=["password123", "password123", "password123"],
    )

    assert "Регистрация прошла успешно" in output
    assert "Успешная авторизация" in output
    assert "Вершина #1 «A» добавлена." in output
    assert "Расстояние сохранено." in output
    assert "Оптимальный маршрут: A → B → C → A" in output
    assert "Длина маршрута: 21" in output
    assert "Отчёт сохранён" in output
    assert "Изображение сохранено" in output
    assert "Работа завершена." in output
    assert (tmp_path / "report_1.md").read_text(encoding="utf-8").startswith(
        "# Отчёт о решении"
    )
    assert (tmp_path / "route_1.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")


def test_cli_shows_matrix(project, monkeypatch, capsys):
    output = run_menu(
        project,
        monkeypatch,
        capsys,
        answers=[
            "2", "matrix",
            "1", "matrix",
            "1", "2", "A", "", "",
            "2", "B", "", "",
            "0",
            "2", "2", "1", "2", "4", "да",
            "0",
            "2", "1",
            "0",
            "0",
        ],
        passwords=["password123", "password123", "password123"],
    )
    assert "Заполнено пар: 2 из 2" in output
    assert "не задано: 0" in output


def test_cli_password_change_forces_new_login(project, monkeypatch, capsys):
    output = run_menu(
        project,
        monkeypatch,
        capsys,
        answers=[
            "2", "terminal",
            "1", "terminal",
            "6",
            "1", "terminal",
            "1", "terminal",
            "0",
        ],
        passwords=[
            "password123", "password123",
            "password123",
            "password123", "новыйПароль123", "новыйПароль123",
            "password123",
            "новыйПароль123",
        ],
    )
    assert "Пароль изменён, авторизуйтесь заново" in output
    assert "Неверный логин или пароль" in output
    assert output.count("Успешная авторизация") == 2
    assert "новыйПароль123" not in output


def test_cli_reports_server_errors(project, monkeypatch, capsys):
    output = run_menu(
        project,
        monkeypatch,
        capsys,
        answers=["2", "terminal", "0"],
        passwords=["password123", "password123"],
    )
    assert "Работа завершена." in output

    output = run_menu(
        project,
        monkeypatch,
        capsys,
        answers=["2", "terminal", "0"],
        passwords=["password123", "password123"],
    )
    assert "Пользователь уже существует" in output


def test_cli_returns_to_login_when_session_is_revoked(project, monkeypatch, capsys):
    run_menu(
        project,
        monkeypatch,
        capsys,
        answers=["2", "terminal", "1", "terminal", "0"],
        passwords=["password123", "password123", "password123"],
    )

    def replace_session():
        response = project.post(
            "/api/auth/login",
            json={"username": "terminal", "password": "password123"},
        )
        assert response.status_code == 200
        return ""

    output = run_menu(
        project,
        monkeypatch,
        capsys,
        answers=["1", "terminal", "1", "1", replace_session, "", "0", "0"],
        passwords=["password123"],
    )
    assert "Сессия завершена. Войдите снова." in output
    assert output.count("1. Войти") == 2
    assert "Работа завершена." in output


def test_cli_stays_open_if_server_is_unreachable(monkeypatch, capsys):
    def unavailable(request):
        raise httpx.ConnectError("offline", request=request)

    with httpx.Client(
        base_url="http://testserver", transport=httpx.MockTransport(unavailable)
    ) as client:
        output = run_menu(
            client,
            monkeypatch,
            capsys,
            answers=["1", "terminal", "0"],
            passwords=["password123"],
        )

    assert "Не удалось связаться с сервером." in output
    assert "Работа завершена." in output
