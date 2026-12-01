from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_loopback_hosts_are_served() -> None:
    assert client.get("/healthz", headers={"host": "127.0.0.1:8000"}).status_code == 200
    assert client.get("/healthz", headers={"host": "localhost:8000"}).status_code == 200


def test_other_host_headers_are_refused_to_defeat_dns_rebinding() -> None:
    assert client.get("/healthz", headers={"host": "evil.example"}).status_code == 400


def test_the_desktop_webview_origin_may_read_responses() -> None:
    response = client.get("/healthz", headers={"host": "127.0.0.1:8000", "origin": "tauri://localhost"})
    assert response.headers["access-control-allow-origin"] == "tauri://localhost"


def test_an_arbitrary_web_origin_may_not() -> None:
    response = client.get("/healthz", headers={"host": "127.0.0.1:8000", "origin": "https://evil.example"})
    assert "access-control-allow-origin" not in response.headers
