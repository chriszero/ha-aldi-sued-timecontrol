"""HTTP client for ALDI SÜD TimeControl (TCMApp), including the aldiGO SAML login."""

from __future__ import annotations

import html
import logging
import re
from datetime import tzinfo
from urllib.parse import urljoin, urlsplit

import aiohttp
from multidict import CIMultiDict

from .const import ALDIGO_FORWARD_URL, ALDIGO_SAML_START_URL, DEFAULT_BASE_URL
from .parser import (
    HtmlForm,
    Schedule,
    extract_token,
    find_form,
    is_no_data_page,
    page_title,
    parse_forms,
    parse_schedule,
)

_LOGGER = logging.getLogger(__name__)
TIMEOUT = aiohttp.ClientTimeout(total=30)
BROWSER_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/130.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "de-DE,de;q=0.9,en;q=0.5",
}
TFA_HINT_RE = re.compile(
    r"two-factor|zwei-faktor|passcode|einmalkennwort|verification code|bestätigungscode|authenticator",
    re.IGNORECASE,
)
ERROR_TEXT_RE = re.compile(
    r'class="[^"]*(?:ids-message--error|error-message|message-error)[^"]*"[^>]*>\s*(?:<[^>]+>\s*)*([^<]{3,200})',
    re.IGNORECASE,
)


class TimeControlAuthError(Exception):
    """Token or login is not valid."""


class TimeControlInvalidCredentials(TimeControlAuthError):
    """Username or password were rejected."""


class TimeControlTwoFactorRequired(TimeControlAuthError):
    """The identity provider asks for a second factor."""


class TimeControlConnectionError(Exception):
    """TimeControl could not be reached or answered unexpectedly."""


def base_url_from_link(link: str) -> str:
    """Derive the TCMApp base URL (…/prod/) from a TCMApp link, if it is one."""
    parts = urlsplit(link.strip())
    if parts.scheme == "https" and parts.netloc.endswith(".amazonaws.com"):
        path = parts.path
        idx = path.find("/v1")
        prefix = path[: idx + 1] if idx >= 0 else "/prod/"
        return f"https://{parts.netloc}{prefix}"
    return DEFAULT_BASE_URL


REDIRECT_RES = (
    re.compile(r'http-equiv=["\']?refresh["\']?[^>]*content=["\']?\d+\s*;\s*url=([^"\'>]+)', re.I),
    re.compile(r'(?:window\.|document\.)?location(?:\.href)?\s*=\s*["\']([^"\']+)["\']', re.I),
    re.compile(r'location\.(?:replace|assign)\(\s*["\']([^"\']+)["\']', re.I),
)
LONG_VALUE_RE = re.compile(r"[A-Za-z0-9_\-+/=.%]{24,}")


def _redact(text: str) -> str:
    """Hide long token-like values in debug output."""
    return LONG_VALUE_RE.sub("<redacted>", text)


def _cookie_names(headers) -> list[str]:
    names = []
    for value in getattr(headers, "getall", lambda *_: [])("Set-Cookie", []):
        name, _, rest = value.partition("=")
        attrs = [a.strip().split("=")[0] for a in rest.split(";")[1:]]
        names.append(f"{name}({','.join(attrs)})")
    return names


def _jar_summary(session: aiohttp.ClientSession) -> list[str]:
    return [f"{c.key}@{c['domain'] or '-'}{c['path']}" for c in session.cookie_jar]


AUTO_SUBMIT_RE = re.compile(r"submit\s*\(|onload=[\"'][^\"']*submit", re.I)
SCRIPT_SRC_RE = re.compile(r"<script[^>]*\bsrc=[\"']?([^\"'\s>]+)", re.I)


def _auto_submit_form(page: str, *, relaxed: bool = False) -> HtmlForm | None:
    """A form that the page submits by itself: only hidden fields, no user input.

    Strict: the page must also contain a submit script. Relaxed (used after the
    SAML hand-off, where aldiGO only answers with hop pages): a form made of hidden
    fields alone is enough. aldiGO's "Redirecting..." page may submit it from an
    external script or with requestSubmit(), which no regex can rely on.
    """
    if not relaxed and not AUTO_SUBMIT_RE.search(page):
        return None
    for form in parse_forms(page):
        if form.fields and all(t == "hidden" for t in form.field_types.values()):
            return form
    return None


def _page_shape(page: str) -> str:
    """Structure of a page for debug logs: forms and field names/types, no values."""
    forms = [
        f"{form.method.upper()} {urlsplit(form.action).path or '(self)'} "
        + str({name: form.field_types.get(name, "?") for name in form.fields})
        for form in parse_forms(page)
    ]
    scripts = [urlsplit(src).path for src in SCRIPT_SRC_RE.findall(page)]
    inline = len(re.findall(r"<script(?![^>]*\bsrc=)[^>]*>", page, re.I))
    return f"forms={forms} script_src={scripts} inline_scripts={inline}"


def _page_redirects(page: str, url: str) -> list[str]:
    targets = []
    for regex in REDIRECT_RES:
        for match in regex.finditer(page):
            target = urljoin(url, html.unescape(match.group(1).strip()))
            if target.startswith("https://") and target not in targets:
                targets.append(target)
    return targets


async def _request(
    session: aiohttp.ClientSession, method: str, url: str, **kwargs
) -> tuple[str, str, int, CIMultiDict[str]]:
    try:
        async with session.request(method, url, timeout=TIMEOUT, **kwargs) as resp:
            text = await resp.text(errors="replace")
            return text, str(resp.url), resp.status, resp.headers.copy()
    except (aiohttp.ClientError, TimeoutError) as err:
        # aiohttp messages can contain the full URL incl. ?jwt=...: redact, and do not
        # chain the original exception so tracebacks in the log cannot carry the token.
        raise TimeControlConnectionError(
            f"{method} {urlsplit(url).netloc}: {type(err).__name__}: {_redact(str(err))}"
        ) from None


async def _submit(session: aiohttp.ClientSession, page_url: str, form: HtmlForm) -> tuple[str, str]:
    target = urljoin(page_url, form.action or page_url)
    if form.method == "get":
        text, url, status, _ = await _request(session, "GET", target, params=form.fields)
    else:
        text, url, status, _ = await _request(session, "POST", target, data=form.fields)
    if status >= 500:
        raise TimeControlConnectionError(f"{urlsplit(target).netloc} answered HTTP {status}")
    return text, url


class TimeControlClient:
    """Logs in through aldiGO, keeps the TCMApp token chain alive, reads the schedule."""

    def __init__(self, session: aiohttp.ClientSession, base_url: str, tz: tzinfo) -> None:
        self._session = session
        self.base_url = base_url if base_url.endswith("/") else base_url + "/"
        self._tz = tz

    async def fetch_schedule(self, token: str) -> tuple[Schedule, str, str]:
        """Load the start page. Returns the schedule, the fresh token and the page."""
        page, _url, status, _ = await _request(
            self._session,
            "GET",
            urljoin(self.base_url, "v1"),
            params={"jwt": token},
            headers=BROWSER_HEADERS,
        )
        if status in (401, 403) or is_no_data_page(page):
            raise TimeControlAuthError(f"TimeControl rejected the token (HTTP {status})")
        if status != 200:
            raise TimeControlConnectionError(f"TimeControl answered HTTP {status}")

        new_token = extract_token(page)
        if not new_token:
            raise TimeControlConnectionError("no fresh token on TimeControl page")
        return parse_schedule(page, self._tz), new_token, page

    async def login(self, username: str, password: str) -> str:
        """Full aldiGO login (SAML via SAP Cloud Identity). Returns a TCMApp token.

        Uses a private session with its own cookie jar, the way a browser would.
        """
        async with aiohttp.ClientSession(
            cookie_jar=aiohttp.CookieJar(), headers=BROWSER_HEADERS
        ) as session:
            # 1. aldiGO creates a SAML request and auto-posts it to the identity provider.
            page, url, _, _ = await _request(session, "GET", ALDIGO_SAML_START_URL)
            saml_request = find_form(page, with_field="SAMLRequest")
            if saml_request is None:
                raise TimeControlConnectionError("aldiGO did not start the SAML login")
            page, url = await _submit(session, url, saml_request)

            # 2. Identity provider: username, then password (one or two pages).
            password_sent = False
            saml_response: HtmlForm | None = None
            for _ in range(5):
                _LOGGER.debug(
                    "login step: %s %r forms=%s",
                    urlsplit(url).netloc,
                    page_title(page),
                    [sorted(f.fields) for f in parse_forms(page)],
                )
                saml_response = find_form(page, with_field="SAMLResponse")
                if saml_response is not None:
                    break
                form = find_form(page, with_field="j_password") or find_form(
                    page, with_field="j_username"
                )
                if form is None:
                    if TFA_HINT_RE.search(page):
                        raise TimeControlTwoFactorRequired(
                            "the identity provider asks for a second factor"
                        )
                    raise TimeControlConnectionError(
                        f"unexpected login page: {page_title(page)!r} at {urlsplit(url).netloc}"
                    )
                if "j_password" in form.fields and password_sent:
                    msg = ERROR_TEXT_RE.search(page)
                    raise TimeControlInvalidCredentials(
                        msg.group(1).strip() if msg else "login rejected"
                    )
                if "j_username" in form.fields:
                    form.fields["j_username"] = username
                if "j_password" in form.fields:
                    form.fields["j_password"] = password
                    password_sent = True
                page, url = await _submit(session, url, form)
            if saml_response is None:
                raise TimeControlConnectionError("login did not finish")

            # 3. Hand the SAML assertion back to aldiGO. aldiGO answers with more
            #    self-submitting forms (e.g. jwt -> /auth/jwt/sso) and redirects;
            #    play them like a browser until no further hop is left.
            next_form: HtmlForm | None = saml_response
            last_hop = "saml"
            for hop in range(6):
                if next_form is not None:
                    target = urljoin(url, next_form.action or url)
                    method = "GET" if next_form.method == "get" else "POST"
                    kwargs = (
                        {"params": next_form.fields}
                        if method == "GET"
                        else {"data": next_form.fields}
                    )
                    page, url, status, headers = await _request(session, method, target, **kwargs)
                else:
                    redirects = _page_redirects(page, url)
                    if not redirects:
                        break
                    target = redirects[0]
                    page, url, status, headers = await _request(session, "GET", target)
                _LOGGER.debug(
                    "hop %s: %s %s -> HTTP %s %r set-cookie=%s",
                    hop,
                    "form" if next_form else "redirect",
                    urlsplit(target).path,
                    status,
                    page_title(page),
                    _cookie_names(headers),
                )
                last_hop = f"{urlsplit(url).path} HTTP {status} {page_title(page)!r}"
                next_form = _auto_submit_form(page, relaxed=True)
                if next_form is None:
                    _LOGGER.debug("hop %s page: %s", hop, _page_shape(page))
            _LOGGER.debug("cookie jar: %s", _jar_summary(session))

            # 4. The Time Control plugin forwards to TCMApp with a signed token.
            fwd_page, _, status, headers = await _request(
                session, "GET", ALDIGO_FORWARD_URL, allow_redirects=False
            )
            location = headers.get("Location", "")
            token = extract_token(location)
            if not token:
                _LOGGER.debug(
                    "forward: HTTP %s location=%s body=%s",
                    status,
                    urlsplit(location).netloc + urlsplit(location).path if location else "-",
                    _redact(" ".join(fwd_page.split())[:300]),
                )
                raise TimeControlAuthError(
                    f"aldiGO session was not accepted (HTTP {status}; last page: {last_hop})"
                )
            self.base_url = base_url_from_link(location)
            _LOGGER.debug("aldiGO login succeeded")
            return token
