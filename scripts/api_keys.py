"""Manage the API keys of agents.

Usage: python -m scripts.api_keys create NAME [--expires-in-days 90]
       python -m scripts.api_keys list
       python -m scripts.api_keys test            asks for the key without showing it
       python -m scripts.api_keys revoke PREFIX   for example amk_0f3a91bc22
"""

import argparse
import asyncio
import getpass
import sys
from datetime import UTC, datetime

from pydantic import ValidationError

from app.core.config import get_settings
from app.core.errors import ApiKeyNotFoundError
from app.db.session import create_engine, create_session_factory
from app.schemas.access import ApiKeyCreate
from app.services.agent_keys import AgentKeyService, state_of

ACTOR = "cli"


def day(value: datetime | None, missing: str) -> str:
    return value.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC") if value else missing


async def create(service: AgentKeyService, args: argparse.Namespace) -> None:
    try:
        wanted = ApiKeyCreate(agent_name=args.name, expires_in_days=args.expires_in_days)
    except ValidationError as error:
        sys.exit("\n".join(f"{problem['loc'][0]}: {problem['msg']}" for problem in error.errors()))
    created = await service.create(wanted.agent_name, wanted.expires_in_days, ACTOR)
    print(f"Key for {created.record.agent_name}. Copy it now: it cannot be shown again.\n")
    print(created.secret)


async def show(service: AgentKeyService, _: argparse.Namespace) -> None:
    now = datetime.now(UTC)
    row = "{:<16} {:<9} {:<21} {:<21} {}"
    print(row.format("PREFIX", "STATE", "LAST USED", "EXPIRES", "AGENT"))
    for key in await service.list():
        print(
            row.format(
                key.key_prefix,
                state_of(key, now),
                day(key.last_used_at, "never"),
                day(key.expires_at, "never"),
                key.agent_name,
            )
        )


async def test(service: AgentKeyService, _: argparse.Namespace) -> None:
    # Typed in rather than passed as an argument, which other programs on the computer could read.
    secret = getpass.getpass("API key: ") if sys.stdin.isatty() else sys.stdin.readline()
    key = await service.find(secret.strip())
    if key is None:
        sys.exit("No stored key matches this one.")
    state = state_of(key, datetime.now(UTC))
    print(f"This key belongs to {key.agent_name}. It is {state}.")
    if state != "active":
        sys.exit(1)


async def revoke(service: AgentKeyService, args: argparse.Namespace) -> None:
    try:
        key = await service.revoke(args.prefix, ACTOR)
    except ApiKeyNotFoundError as error:
        sys.exit(str(error))
    print(f"{key.key_prefix} ({key.agent_name}) is revoked and no longer works.")


async def run(args: argparse.Namespace) -> None:
    engine = create_engine(get_settings().sqlalchemy_url())
    try:
        await args.action(AgentKeyService(create_session_factory(engine)), args)
    finally:
        await engine.dispose()


def parse(arguments: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    commands = parser.add_subparsers(required=True)
    creating = commands.add_parser("create", help="create a key and show it once")
    creating.add_argument("name", help="which agent will use it, for example billing-bot")
    creating.add_argument("--expires-in-days", type=int)
    creating.set_defaults(action=create)
    commands.add_parser("list", help="show every key").set_defaults(action=show)
    commands.add_parser("test", help="check whether a key works").set_defaults(action=test)
    revoking = commands.add_parser("revoke", help="switch a key off for good")
    revoking.add_argument("prefix", help="the start of the key, as shown by list")
    revoking.set_defaults(action=revoke)
    return parser.parse_args(arguments)


if __name__ == "__main__":
    asyncio.run(run(parse()))
