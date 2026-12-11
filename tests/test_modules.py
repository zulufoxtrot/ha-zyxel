"""Choosing which parts of the router are polled."""
from __future__ import annotations

import pytest

from conftest import load

api = load("api")
modules = load("modules")


def test_status_modules_match_the_api_endpoints():
    assert modules.STATUS_MODULES == tuple(key for _, key in api._ENDPOINTS)


def test_nothing_selected_means_everything():
    assert modules.selected_modules({}) == modules.ALL_MODULES


def test_selection_keeps_poll_order_and_drops_unknown_names():
    chosen = {"modules": ["wlan", "device", "gone", "cellular"]}
    assert modules.selected_modules(chosen) == ("cellular", "device", "wlan")


def test_selection_without_a_status_page_falls_back_to_everything():
    assert modules.selected_modules({"modules": ["nat", "wlan"]}) == modules.ALL_MODULES
    assert modules.selected_modules({"modules": []}) == modules.ALL_MODULES


def test_has_status_module():
    assert modules.has_status_module(["nat", "traffic"])
    assert not modules.has_status_module(["nat", "wlan"])
    assert not modules.has_status_module([])


@pytest.mark.parametrize(
    ("unique_id", "module"),
    [
        ("E1_cellular.INTF_RSSI", "cellular"),
        ("E1_traffic.br0.BytesSent", "traffic"),
        ("E1_wifi_mesh.Something", "wifi_mesh"),
        ("E1_one_connect.X", "one_connect"),
        ("E1_nat_3", "nat"),
        ("E1_wlan_12", "wlan"),
        ("E1_reboot", None),
        ("E1_unknown.X", None),
        ("E2_cellular.INTF_RSSI", None),
    ],
)
def test_module_of_unique_id(unique_id, module):
    assert modules.module_of_unique_id("E1", unique_id) == module


def test_entry_ids_with_underscores():
    assert modules.module_of_unique_id("a_b", "a_b_nat_1") == "nat"
    assert modules.module_of_unique_id("a_b", "a_b_lanhosts.wanInfo.wanStatus") == "lanhosts"


def test_fetch_status_refuses_a_selection_without_a_status_page():
    with pytest.raises(ValueError):
        api.fetch_status(object(), ("nat", "wlan"))
