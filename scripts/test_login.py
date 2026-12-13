"""Test the aldiGO login and TimeControl read outside Home Assistant.

Run:  <python with aiohttp> scripts/test_login.py
Asks for username and password (the password is not shown) and prints
the login steps (page titles and field names only) and the planned shifts.
"""

import asyncio
import getpass
import importlib
import logging
import sys
import types
from pathlib import Path
from zoneinfo import ZoneInfo

import aiohttp

PKG_DIR = Path(__file__).resolve().parent.parent / "custom_components" / "aldi_timecontrol"
# load api/parser without the Home Assistant parts of the package
pkg = types.ModuleType("atc")
pkg.__path__ = [str(PKG_DIR)]
sys.modules["atc"] = pkg
api = importlib.import_module("atc.api")
parser = importlib.import_module("atc.parser")


async def main() -> None:
    logging.basicConfig(level=logging.DEBUG, format="%(levelname)s %(message)s")
    logging.getLogger("asyncio").setLevel(logging.WARNING)
    username = input("aldiGO E-Mail oder Personalnummer: ").strip()
    password = getpass.getpass("Passwort (wird nicht angezeigt): ")

    async with aiohttp.ClientSession() as session:
        client = api.TimeControlClient(session, api.DEFAULT_BASE_URL, ZoneInfo("Europe/Berlin"))
        try:
            token = await client.login(username, password)
        except api.TimeControlInvalidCredentials as err:
            print(f"\nFEHLER: Zugangsdaten abgelehnt ({err})")
            return
        except api.TimeControlTwoFactorRequired:
            print("\nFEHLER: aldiGO verlangt einen zweiten Faktor")
            return
        except Exception as err:  # noqa: BLE001
            print(f"\nFEHLER beim Login: {type(err).__name__}: {err}")
            return
        claims = parser.jwt_claims(token)
        print(f"\nLogin OK – Token von {claims.get('iss')}, gültig {claims.get('exp', 0) - claims.get('iat', 0)} s")

        schedule, fresh, _page = await client.fetch_schedule(token)
        fc = parser.jwt_claims(fresh)
        print(f"TimeControl OK – neues Token von {fc.get('iss')}, gültig {fc.get('exp', 0) - fc.get('iat', 0)} s")
        print(f"Datenstand: {schedule.data_as_of}")
        for shift in schedule.shifts[:8]:
            print(f"  {shift.start:%a %d.%m. %H:%M} – {shift.end:%H:%M}  {shift.location or ''}")
        print(f"… insgesamt {len(schedule.shifts)} Schichten bis {schedule.days[-1]:%d.%m.%Y}")



asyncio.run(main())
