"""Constants for ALDI SÜD TimeControl."""

from datetime import timedelta

DOMAIN = "aldi_timecontrol"

# TCMApp backend behind the aldiGO "Time Control" plugin.
DEFAULT_BASE_URL = "https://dm8zqayi3e.execute-api.eu-central-1.amazonaws.com/prod/"
# aldiGO (Staffbase) plugin installation that forwards to TCMApp with a signed token.
ALDIGO_FORWARD_URL = (
    "https://aldigo.aldi-sued.de/api/installations/"
    "5e009ce7331edb2cf60c70c7/service/frontend/forward?locale=de_DE"
)
# Starts the SAML login (SAP Cloud Identity Services) for aldiGO.
ALDIGO_SAML_START_URL = (
    "https://aldigo.aldi-sued.de/auth/saml/aldisuedsaml"
    "?deployedSlug=aldisued&returnURL=https%3A%2F%2Faldigo.aldi-sued.de%2F&platform=web"
)

# TimeControl publishes new plans several times a day (about 07:00, 14:00 and 21:00).
CONF_UPDATE_TIMES = "update_times"
DEFAULT_UPDATE_TIMES = "07:00, 14:00, 21:00"
# If a scheduled read fails or still shows the old data, try again this often.
RETRY_DELAY = timedelta(minutes=30)
MAX_RETRIES = 3
# Wait this long after a failed login, so a wrong password cannot lock the account.
LOGIN_BACKOFF = timedelta(minutes=25)

CONF_BASE_URL = "base_url"

CONF_INCLUDE_NOTES = "include_notes"
CONF_EVENT_TITLE = "event_title"
DEFAULT_EVENT_TITLE = "{vorname} {schicht} · {ort}"

STORAGE_VERSION = 1
