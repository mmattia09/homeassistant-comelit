"""Check a real intercom from the command line, without Home Assistant.

Read-only by default: it authenticates, reads the configuration and the
model, prints what the integration would create, and disconnects. Nothing is
written to the intercom and no door is opened.

    uv run python scripts/live_check.py <intercom-ip>
    uv run python scripts/live_check.py <intercom-ip> --backup <folder or users file> --slot 1
    uv run python scripts/live_check.py <intercom-ip> --listen 120

The token comes from the COMELIT_TOKEN environment variable, from a
configuration backup (--backup, --slot), or from a hidden prompt. It is never
printed.

--listen registers for calls and prints rings for that many seconds, taking
part in them as the integration does (the monitor and phones keep ringing;
nothing is answered). Use a slot no phone uses: while this runs on a phone's
slot, that phone may miss the rings.
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import getpass
import gzip
import os
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from custom_components.comelit_local.viper import ViperSession, async_discover
from custom_components.comelit_local.viper.web import _read_user


def _token_from_backup(path: pathlib.Path, slot: int | None) -> str:
    """Return the token of one app user from a backup's users file."""
    users_file = path / "users" if path.is_dir() else path
    if path.is_dir() and not users_file.exists():
        users_file = path / "users.cfg"
    data = users_file.read_bytes()
    if data.startswith(b"\x1f\x8b"):
        data = gzip.decompress(data)
    users = [user for user in map(_read_user, data.decode("utf-8", "replace").splitlines()) if user is not None]
    if not users:
        raise SystemExit(f"no active app user in {users_file}")
    print("app users in the backup (token hidden):")
    for user in users:
        print(f"  slot {user.slot}: {user.description or '(no description)'}")
    if slot is None:
        if len(users) > 1:
            raise SystemExit("several users: choose one with --slot")
        return users[0].token
    for user in users:
        if user.slot == slot:
            return user.token
    raise SystemExit(f"slot {slot} is not an active user")


def _token(args: argparse.Namespace) -> str:
    """Return the user token from the backup, the environment, or a hidden prompt."""
    if args.backup:
        token = _token_from_backup(pathlib.Path(args.backup).expanduser(), args.slot)
    else:
        token = os.environ.get("COMELIT_TOKEN") or getpass.getpass("user token (hidden): ")
    return token.strip().lower()


async def _main(args: argparse.Namespace, token: str) -> None:
    device = await async_discover(args.host)
    print(
        f"device: {device.model} ({device.model_id}), firmware {device.firmware}" if device else "device: no discovery reply"
    )

    session = ViperSession(args.host)
    session.follow_calls = True
    await session.connect()
    try:
        await session.authenticate(token)
        print("authentication: ok")
        config = await session.get_configuration("all")
        info = await session.server_info()
        print(f"server-info: model={info.get('model')} version={info.get('version')}")
        print(f"entrances: {[name for name, _address in config.entrances]}")
        print(f"doors: {[(door.name, door.output_index) for door in config.doors]}")
        print(f"actuators: {[(actuator.name, actuator.module_index, actuator.output_index) for actuator in config.actuators]}")
        if not args.listen:
            print("read-only check done; nothing was changed on the intercom")
            return

        loop = asyncio.get_running_loop()
        session.on_ring = lambda event: print(
            f"[{loop.time():8.1f}] ring: kind={event.tag.decode('ascii', 'replace') or '?'}"
            f" from the entrance={config.is_entrance(event.origin)}"
        )
        session.on_call_end = lambda event, cause: print(f"[{loop.time():8.1f}] call ended, cause={cause}")
        await session.start_ctp()
        print(f"registered; ring the doorbell now (listening {args.listen} s, Ctrl+C to stop)")
        await asyncio.sleep(args.listen)
    finally:
        await session.close()


def main() -> None:
    """Parse the arguments and run the check."""
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("host", help="the intercom's IP address")
    parser.add_argument("--backup", help="a configuration backup folder (etc/comelit) or its users file")
    parser.add_argument("--slot", type=int, help="the app user slot to use from the backup")
    parser.add_argument("--listen", type=int, default=0, metavar="SECONDS", help="register and print rings for this long")
    args = parser.parse_args()
    token = _token(args)
    with contextlib.suppress(KeyboardInterrupt):
        asyncio.run(_main(args, token))


if __name__ == "__main__":
    main()
