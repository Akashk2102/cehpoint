import re

import pytest
from httpx import AsyncClient

from app.console import STATIC


async def test_home_page_opens_the_console(client: AsyncClient) -> None:
    response = await client.get("/", follow_redirects=True)
    assert response.status_code == 200
    assert response.url.path == "/console/"
    assert "Agent Memory Console" in response.text


async def test_scripts_are_served_as_scripts_with_a_strict_policy(client: AsyncClient) -> None:
    response = await client.get("/console/js/main.js")
    assert response.headers["content-type"].startswith("text/javascript")
    assert response.headers["content-security-policy"].startswith("default-src 'self'")


async def test_every_file_the_console_uses_exists(client: AsyncClient) -> None:
    page = (STATIC / "index.html").read_text(encoding="utf-8")
    used = {f"/console/{path}" for path in re.findall(r'(?:href|src)="([a-z][\w./]*)"', page)}
    for script in (STATIC / "js").glob("*.js"):
        imports = re.findall(r'from "\./([\w-]+\.js)"', script.read_text(encoding="utf-8"))
        used |= {f"/console/js/{name}" for name in imports}
    assert len(used) > 5
    for path in used:
        assert (await client.get(path)).status_code == 200, path


async def test_every_endpoint_the_console_calls_exists(client: AsyncClient) -> None:
    documented = (await client.get("/openapi.json")).json()["paths"]
    known = [re.sub(r"\{\w+\}", "[^/]+", path) for path in documented]
    called = set()
    for script in (STATIC / "js").glob("*.js"):
        source = script.read_text(encoding="utf-8")
        called |= {
            re.sub(r"\$\{[^}]*\}", "x", path)
            for path in re.findall(r'["`](/(?:api/v1|health)[^"`]*)["`]', source)
        }
    assert len(called) >= 10
    for path in called:
        assert any(re.fullmatch(pattern, path) for pattern in known), path


@pytest.mark.parametrize(
    "pattern", ["innerHTML", "insertAdjacentHTML", "document.write", "https?://"]
)
def test_console_never_inserts_html_or_loads_from_elsewhere(pattern: str) -> None:
    for file in STATIC.rglob("*.*"):
        source = file.read_text(encoding="utf-8").replace("http://www.w3.org/2000/svg", "")
        assert not re.search(pattern, source), file.name
