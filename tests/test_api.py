"""Tests for the login hop detection (no network)."""

import importlib

import pytest

pytest.importorskip("aiohttp")

FORM = (
    "<form id='postform' action='/auth/jwt/sso' method='post'>"
    "<input type='hidden' name='jwt' value='abc.def.ghi'>"
    "<noscript><input type='submit' value='submit' /></noscript></form>"
)
PAGES = {
    "inline submit": FORM + "<script>document.getElementById('postform').submit();</script>",
    "requestSubmit": FORM + "<script>document.forms.postform.requestSubmit()</script>",
    "external script": FORM + "<script src='/static/redirect.js' nonce='x'></script>",
}


@pytest.fixture
def api():
    return importlib.import_module("atc.api")


@pytest.mark.parametrize("variant", list(PAGES))
def test_hop_form_found(api, variant):
    form = api._auto_submit_form(
        f"<html><title>Redirecting...</title><body>{PAGES[variant]}</body></html>", relaxed=True
    )
    assert form is not None
    assert form.action == "/auth/jwt/sso"
    assert form.fields == {"jwt": "abc.def.ghi"}


def test_strict_needs_script(api):
    assert api._auto_submit_form(PAGES["external script"]) is None
    assert api._auto_submit_form(PAGES["inline submit"]) is not None


def test_login_form_is_not_a_hop(api):
    page = (
        "<form action='/login' method='post'><input type='hidden' name='t' value='1'>"
        "<input type='text' name='j_username'></form>"
    )
    assert api._auto_submit_form(page, relaxed=True) is None


def test_page_shape_has_no_values(api):
    shape = api._page_shape(PAGES["external script"])
    assert "abc.def.ghi" not in shape
    assert "/auth/jwt/sso" in shape and "jwt" in shape and "/static/redirect.js" in shape
