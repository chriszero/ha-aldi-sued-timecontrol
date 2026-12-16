"""Coordinator: logs in at fixed times of day and reads the schedule."""

from __future__ import annotations

import logging
import time
from datetime import datetime

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_time_change
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    TimeControlAuthError,
    TimeControlClient,
    TimeControlConnectionError,
    TimeControlInvalidCredentials,
    TimeControlTwoFactorRequired,
)
from .const import (
    CONF_BASE_URL,
    CONF_UPDATE_TIMES,
    DEFAULT_BASE_URL,
    DEFAULT_UPDATE_TIMES,
    DOMAIN,
    LOGIN_BACKOFF,
    MAX_RETRIES,
    RETRY_DELAY,
    STORAGE_VERSION,
)
from .parser import (
    JWT_RE,
    Schedule,
    jwt_claims,
    parse_schedule,
    parse_times,
    person_from_token,
)

_LOGGER = logging.getLogger(__name__)

type TimeControlConfigEntry = ConfigEntry[TimeControlCoordinator]


class TimeControlCoordinator(DataUpdateCoordinator[Schedule]):
    """Reads the schedule at configured times (TimeControl updates twice a day)."""

    config_entry: TimeControlConfigEntry

    def __init__(self, hass: HomeAssistant, entry: TimeControlConfigEntry) -> None:
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=None,  # driven by fixed times, see async_start_schedule
        )
        self._store: Store[dict] = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._stored_page: str | None = None
        self.person: dict[str, str] = {}
        self.last_fetch: datetime | None = None  # last successful read from TimeControl
        self._token: str | None = None
        self._next_login: float = 0.0
        self._retries_left = 0
        self._retry_unsub: CALLBACK_TYPE | None = None
        self._client = TimeControlClient(
            async_get_clientsession(hass),
            DEFAULT_BASE_URL,
            dt_util.get_default_time_zone(),
        )

    # ---------------------------------------------------------------- schedule

    @callback
    def async_start_schedule(self) -> None:
        """Refresh at the configured times of day; cleaned up with the entry."""
        times = parse_times(
            self.config_entry.options.get(CONF_UPDATE_TIMES, DEFAULT_UPDATE_TIMES)
        ) or parse_times(DEFAULT_UPDATE_TIMES)
        for hour, minute in times:
            self.config_entry.async_on_unload(
                async_track_time_change(
                    self.hass, self._async_scheduled, hour=hour, minute=minute, second=0
                )
            )
        self.config_entry.async_on_unload(self._cancel_retry)
        _LOGGER.debug("TimeControl refresh times: %s", times)

    @callback
    def _cancel_retry(self) -> None:
        if self._retry_unsub:
            self._retry_unsub()
            self._retry_unsub = None

    async def _async_scheduled(self, _now: datetime) -> None:
        self._cancel_retry()
        self._retries_left = MAX_RETRIES
        await self._async_refresh_and_check()

    async def async_refresh_now(self) -> None:
        """Manual refresh (button): read once now, no automatic retries.

        A deliberate press is allowed to log in even during the pause after a
        failed login (the pause only throttles automatic attempts).
        """
        self._cancel_retry()
        self._retries_left = 0
        self._next_login = 0.0
        await self.async_refresh()

    async def _async_retry(self, _now: datetime) -> None:
        self._retry_unsub = None
        await self._async_refresh_and_check()

    async def _async_refresh_and_check(self) -> None:
        """Refresh; if it failed or TimeControl has no newer data yet, try again later."""
        before = self.data.data_as_of if self.data else None
        await self.async_refresh()
        after = self.data.data_as_of if self.data else None
        unchanged = before is not None and after == before
        if isinstance(self.last_exception, ConfigEntryAuthFailed):
            return  # wrong password: wait for the user (reauth), never retry by itself
        if (not self.last_update_success or unchanged) and self._retries_left > 0:
            self._retries_left -= 1
            _LOGGER.debug(
                "TimeControl %s, retry in %s (%s left)",
                "unchanged" if self.last_update_success else "failed",
                RETRY_DELAY,
                self._retries_left,
            )
            self._retry_unsub = async_call_later(self.hass, RETRY_DELAY, self._async_retry)

    # ------------------------------------------------------------------ fetch

    async def _async_setup(self) -> None:
        """Load the last schedule so the calendar works even if aldiGO is down at startup."""
        stored = await self._store.async_load() or {}
        self._stored_page = stored.get("page")
        self.person = stored.get("person") or {}
        self.last_fetch = dt_util.parse_datetime(stored.get("last_fetch") or "")
        self._client.base_url = stored.get(CONF_BASE_URL) or DEFAULT_BASE_URL

    def _stored_schedule(self) -> Schedule | None:
        if not self._stored_page:
            return None
        try:
            return parse_schedule(self._stored_page, dt_util.get_default_time_zone())
        except Exception:  # noqa: BLE001 - stale cache is optional
            return None

    def _token_usable(self) -> bool:
        if not self._token:
            return False
        return jwt_claims(self._token).get("exp", 0) > time.time() + 15

    async def _login(self) -> None:
        if time.monotonic() < self._next_login:
            raise UpdateFailed("aldiGO-Login pausiert nach Fehlversuch")
        data = self.config_entry.data
        # back off before the next attempt unless this one succeeds
        self._next_login = time.monotonic() + LOGIN_BACKOFF.total_seconds()
        try:
            self._token = await self._client.login(data[CONF_USERNAME], data[CONF_PASSWORD])
        except TimeControlInvalidCredentials as err:
            raise ConfigEntryAuthFailed(f"aldiGO-Login abgelehnt: {err}") from err
        except TimeControlTwoFactorRequired as err:
            raise ConfigEntryAuthFailed(
                "aldiGO verlangt einen zweiten Faktor; automatischer Login nicht möglich"
            ) from err
        except (TimeControlAuthError, TimeControlConnectionError) as err:
            raise UpdateFailed(f"aldiGO-Login fehlgeschlagen: {err}") from err
        self._next_login = 0.0
        if person := person_from_token(self._token):
            self.person = person
        _LOGGER.debug("Logged in to aldiGO")

    async def _fetch(self) -> Schedule:
        # A token from a refresh less than 15 minutes ago is reused, otherwise log in.
        if not self._token_usable():
            await self._login()
        try:
            schedule, self._token, page = await self._client.fetch_schedule(self._token)
        except TimeControlAuthError:
            await self._login()
            try:
                schedule, self._token, page = await self._client.fetch_schedule(self._token)
            except (TimeControlAuthError, TimeControlConnectionError) as err:
                raise UpdateFailed(str(err)) from err
        except TimeControlConnectionError as err:
            raise UpdateFailed(str(err)) from err

        self._stored_page = JWT_RE.sub("", page)
        self.last_fetch = dt_util.utcnow()
        await self._store.async_save(
            {
                "page": self._stored_page,
                "person": self.person,
                "last_fetch": self.last_fetch.isoformat(),
                CONF_BASE_URL: self._client.base_url,
            }
        )
        return schedule

    async def _async_update_data(self) -> Schedule:
        try:
            return await self._fetch()
        except UpdateFailed:
            if self.data is None and (cached := self._stored_schedule()):
                _LOGGER.warning(
                    "TimeControl not reachable, using the schedule saved at %s",
                    cached.data_as_of,
                )
                if self._retry_unsub is None:
                    self._retries_left = max(self._retries_left, 1)
                    self._retry_unsub = async_call_later(
                        self.hass, RETRY_DELAY, self._async_retry
                    )
                return cached
            raise
