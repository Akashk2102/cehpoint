"""Run PostgreSQL 16 + pgvector without Docker. For development on this computer only.

Usage: python -m scripts.local_db start|stop

Needs `pip install -r requirements-local.txt`. Data is kept in .localdb/.
"""

import argparse
import asyncio
import subprocess
import tempfile
from importlib.util import find_spec
from pathlib import Path

import asyncpg

from app.core.config import Settings, get_settings

DATA_DIR = Path(".localdb")


def binary(name: str) -> str:
    spec = find_spec("pixeltable_pgserver")
    if spec is None or spec.origin is None:
        raise SystemExit("Run `pip install -r requirements-local.txt` first.")
    return str(Path(spec.origin).parent / "pginstall" / "bin" / name)


def initialise(settings: Settings) -> None:
    with tempfile.TemporaryDirectory() as folder:
        password_file = Path(folder) / "password"
        password_file.write_text(settings.postgres_password.get_secret_value(), encoding="utf-8")
        subprocess.run(
            [
                binary("initdb"),
                f"--pgdata={DATA_DIR}",
                f"--username={settings.postgres_user}",
                f"--pwfile={password_file}",
                "--auth=scram-sha-256",
                "--encoding=UTF8",
                "--locale=C",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )


def is_running() -> bool:
    status = subprocess.run(
        [binary("pg_ctl"), "status", "-D", str(DATA_DIR)], stdout=subprocess.DEVNULL
    )
    return status.returncode == 0


async def create_database(settings: Settings) -> None:
    connection = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.postgres_password.get_secret_value(),
        database="postgres",
    )
    try:
        exists = await connection.fetchval(
            "SELECT 1 FROM pg_database WHERE datname = $1", settings.postgres_db
        )
        if not exists:
            quoted = settings.postgres_db.replace('"', '""')
            await connection.execute(f'CREATE DATABASE "{quoted}"')
    finally:
        await connection.close()


def start() -> None:
    settings = get_settings()
    if not (DATA_DIR / "PG_VERSION").exists():
        initialise(settings)
    if not is_running():
        subprocess.run(
            [
                binary("pg_ctl"),
                "start",
                "--wait",
                f"--pgdata={DATA_DIR}",
                f"--log={DATA_DIR / 'server.log'}",
                f"--options=-p {settings.postgres_port} -c listen_addresses=127.0.0.1",
            ],
            check=True,
            stdout=subprocess.DEVNULL,
        )
    asyncio.run(create_database(settings))
    print(f"PostgreSQL is running on 127.0.0.1:{settings.postgres_port}")


def stop() -> None:
    if is_running():
        subprocess.run([binary("pg_ctl"), "stop", "-D", str(DATA_DIR), "-m", "fast"], check=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["start", "stop"])
    {"start": start, "stop": stop}[parser.parse_args().command]()
