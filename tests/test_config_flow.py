"""Config flow steps that talk to the router, with the router check faked."""
from __future__ import annotations

import asyncio
import types

import pytest

from conftest import Stub, load, stub_module


class _FlowBase:
    def __init_subclass__(cls, **kwargs):  # swallows domain=...
        super().__init_subclass__()


def _install_flow_stubs() -> None:
    stub_module(
        "homeassistant.config_entries",
        ConfigFlow=_FlowBase,
        OptionsFlow=_FlowBase,
    )
    stub_module("homeassistant.core", callback=lambda func: func)
    stub_module(
        "homeassistant.helpers.selector",
        SelectSelector=Stub,
        SelectSelectorConfig=Stub,
        SelectSelectorMode=types.SimpleNamespace(LIST="list"),
    )
    stub_module(
        "voluptuous",
        Optional=lambda *args, **kwargs: None,
        All=lambda *args, **kwargs: None,
        Coerce=lambda *args, **kwargs: None,
        Range=lambda *args, **kwargs: None,
    )


_install_flow_stubs()
api = load("api")
config_flow = load("config_flow")

HTTP_HOST = "http://192.168.1.1"
HTTPS_HOST = "https://192.168.1.1"


class FakeEntry:
    def __init__(self, host: str, title: str | None = None):
        self.data = {"host": host, "username": "admin", "password": "old"}
        self.options = {}
        self.title = title or config_flow._entry_title(host)


def _flow(entry: FakeEntry, tried: list[str], works_over: str):
    async def validate_input(hass, data, modules=None):
        tried.append(data["host"])
        if not data["host"].startswith(works_over):
            # What a login over http looks like when the router now redirects.
            raise api.ZyxelAuthenticationError("rejected")
        return {"title": "ignored"}

    config_flow.validate_input = validate_input
    flow = config_flow.ConfigFlow()
    flow.hass = None
    flow._get_reauth_entry = lambda: entry
    flow.saved = None

    def update_reload_and_abort(entry, **kwargs):
        flow.saved = kwargs
        return "aborted"

    flow.async_update_reload_and_abort = update_reload_and_abort
    flow.async_show_form = lambda **kwargs: kwargs
    return flow


@pytest.fixture(autouse=True)
def _restore_validate_input():
    original = config_flow.validate_input
    yield
    config_flow.validate_input = original


def test_reauth_retries_an_http_host_over_https_and_saves_it():
    entry = FakeEntry(HTTP_HOST)
    tried: list[str] = []
    flow = _flow(entry, tried, works_over="https://")

    result = asyncio.run(
        flow.async_step_reauth_confirm({"username": "admin", "password": "new"})
    )

    assert result == "aborted"
    assert tried == [HTTP_HOST, HTTPS_HOST]
    assert flow.saved["data_updates"] == {
        "username": "admin",
        "password": "new",
        "host": HTTPS_HOST,
    }
    assert flow.saved["title"] == config_flow._entry_title(HTTPS_HOST)


def test_reauth_keeps_a_working_http_host_and_a_custom_title():
    entry = FakeEntry(HTTP_HOST, title="Attic modem")
    tried: list[str] = []
    flow = _flow(entry, tried, works_over="http://")

    asyncio.run(flow.async_step_reauth_confirm({"username": "admin", "password": "new"}))

    assert tried == [HTTP_HOST]
    assert flow.saved["data_updates"]["host"] == HTTP_HOST
    assert flow.saved["title"] == "Attic modem"


def test_reauth_shows_the_error_when_both_schemes_fail():
    entry = FakeEntry(HTTP_HOST)
    tried: list[str] = []
    flow = _flow(entry, tried, works_over="nothing")

    result = asyncio.run(
        flow.async_step_reauth_confirm({"username": "admin", "password": "bad"})
    )

    assert tried == [HTTP_HOST, HTTPS_HOST]
    assert flow.saved is None
    assert result["errors"] == {"base": "invalid_auth"}
