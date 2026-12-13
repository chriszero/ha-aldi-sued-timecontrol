"""Config flow for ALDI SÜD TimeControl."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import CONF_PASSWORD, CONF_USERNAME
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    BooleanSelector,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
from homeassistant.util import dt as dt_util

from .api import (
    TimeControlAuthError,
    TimeControlClient,
    TimeControlConnectionError,
    TimeControlInvalidCredentials,
    TimeControlTwoFactorRequired,
)
from .const import (
    CONF_EVENT_TITLE,
    CONF_INCLUDE_NOTES,
    CONF_UPDATE_TIMES,
    DEFAULT_BASE_URL,
    DEFAULT_EVENT_TITLE,
    DEFAULT_UPDATE_TIMES,
    DOMAIN,
)
from .parser import jwt_claims, parse_times, person_from_token

_LOGGER = logging.getLogger(__name__)

USER_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_USERNAME): TextSelector(
            TextSelectorConfig(type=TextSelectorType.TEXT, autocomplete="username")
        ),
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
        ),
    }
)
REAUTH_SCHEMA = vol.Schema(
    {
        vol.Required(CONF_PASSWORD): TextSelector(
            TextSelectorConfig(type=TextSelectorType.PASSWORD, autocomplete="current-password")
        ),
    }
)


class TimeControlConfigFlow(ConfigFlow, domain=DOMAIN):
    """Connect Home Assistant to ALDI SÜD TimeControl."""

    VERSION = 2

    def __init__(self) -> None:
        self._person: dict[str, str] = {}

    async def _try_login(self, username: str, password: str) -> tuple[str | None, dict[str, str]]:
        """Log in once and read the schedule. Returns (account id, errors)."""
        client = TimeControlClient(
            async_get_clientsession(self.hass), DEFAULT_BASE_URL, dt_util.get_default_time_zone()
        )
        try:
            token = await client.login(username, password)
            _schedule, fresh, _page = await client.fetch_schedule(token)
        except TimeControlInvalidCredentials:
            return None, {"base": "invalid_auth"}
        except TimeControlTwoFactorRequired:
            return None, {"base": "two_factor"}
        except TimeControlAuthError:
            return None, {"base": "login_incomplete"}
        except TimeControlConnectionError:
            _LOGGER.warning("TimeControl login check failed", exc_info=True)
            return None, {"base": "cannot_connect"}
        except Exception:
            _LOGGER.exception("Unexpected error while checking TimeControl")
            return None, {"base": "unknown"}
        self._person = person_from_token(token)
        sub = jwt_claims(fresh).get("sub") or jwt_claims(token).get("sub")
        return (str(sub) if sub else username.strip().lower()), {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """First setup."""
        errors: dict[str, str] = {}
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            account, errors = await self._try_login(username, user_input[CONF_PASSWORD])
            if not errors:
                await self.async_set_unique_id(account)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(
                    title=f"ALDI SÜD TimeControl ({self._person.get('name') or username})",
                    data={CONF_USERNAME: username, CONF_PASSWORD: user_input[CONF_PASSWORD]},
                )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA, {CONF_USERNAME: (user_input or {}).get(CONF_USERNAME, "")}
            ),
            errors=errors,
        )

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """Login rejected: ask for the password again."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Handle the re-authentication form."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        username = entry.data[CONF_USERNAME]
        if user_input is not None:
            account, errors = await self._try_login(username, user_input[CONF_PASSWORD])
            if not errors:
                if entry.unique_id and account != entry.unique_id:
                    return self.async_abort(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_PASSWORD: user_input[CONF_PASSWORD]}
                )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=REAUTH_SCHEMA,
            errors=errors,
            description_placeholders={"username": username},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change username or password (e.g. after a password change in aldiGO)."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            username = user_input[CONF_USERNAME].strip()
            account, errors = await self._try_login(username, user_input[CONF_PASSWORD])
            if not errors:
                await self.async_set_unique_id(account)
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry,
                    data_updates={
                        CONF_USERNAME: username,
                        CONF_PASSWORD: user_input[CONF_PASSWORD],
                    },
                )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                USER_SCHEMA,
                {CONF_USERNAME: (user_input or {}).get(CONF_USERNAME, entry.data[CONF_USERNAME])},
            ),
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry) -> OptionsFlow:
        """Options."""
        return TimeControlOptionsFlow()


class TimeControlOptionsFlow(OptionsFlow):
    """Calendar presentation options."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            times = parse_times(user_input.get(CONF_UPDATE_TIMES, ""))
            if times:
                user_input[CONF_UPDATE_TIMES] = ", ".join(f"{h:02d}:{m:02d}" for h, m in times)
                return self.async_create_entry(data=user_input)
            errors[CONF_UPDATE_TIMES] = "invalid_times"
        schema = vol.Schema(
            {
                vol.Required(CONF_UPDATE_TIMES, default=DEFAULT_UPDATE_TIMES): TextSelector(),
                vol.Optional(CONF_EVENT_TITLE, default=DEFAULT_EVENT_TITLE): TextSelector(),
                vol.Optional(CONF_INCLUDE_NOTES, default=False): BooleanSelector(),
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                schema, user_input or self.config_entry.options
            ),
            errors=errors,
            description_placeholders={
                "vorname": "{vorname}",
                "nachname": "{nachname}",
                "name": "{name}",
                "ort": "{ort}",
                "schicht": "{schicht}",
                "beginn": "{beginn}",
                "ende": "{ende}",
                "pause": "{pause}",
            },
        )
