"""Offline coverage of manual mainnet onboarding and the optional USDC route."""

import json
import sys
from types import SimpleNamespace

import pytest
from typer.testing import CliRunner

from cli import readiness
from cli.commands.setup import setup_app

runner = CliRunner()
address = "0x" + "12" * 20


@pytest.fixture
def account(monkeypatch):
    state = {"marginSummary": {"accountValue": "0.0"}, "assetPositions": []}
    monkeypatch.setattr(readiness, "_resolve_address", lambda: address)
    info = SimpleNamespace(post=lambda *args: state)
    monkeypatch.setitem(sys.modules, "hyperliquid.info", SimpleNamespace(Info=lambda *a, **k: info))
    monkeypatch.setitem(sys.modules, "hyperliquid.utils", SimpleNamespace(
        constants=SimpleNamespace(TESTNET_API_URL="test", MAINNET_API_URL="main")))
    return state


@pytest.mark.parametrize("source", ["solana", "ethereum", "base"])
def test_manual_usdc_bridge_is_separate_from_deposit(account, source):
    args = ["hl-onboard", "--mainnet", "--usdc-from", source]
    result = runner.invoke(setup_app, [*args, "--json"])
    assert result.exit_code == 1
    data = json.loads(result.stdout)
    assert data["browser_action_url"] == "https://app.hyperliquid.xyz/trade"
    url = f"https://www.bitpont.com/bridge/{source}/usdc/arbitrum/usdc/"
    assert data["usdc_bridge"]["review_url"] == url
    assert address not in json.dumps(data["usdc_bridge"])
    human = runner.invoke(setup_app, args)
    assert human.exit_code == 1
    assert url in human.stdout
    assert "hl setup status --mainnet" in human.stdout


def test_mainnet_default_does_not_add_a_bridge(account):
    data = json.loads(runner.invoke(setup_app, ["hl-onboard", "--mainnet", "--json"]).stdout)
    assert "usdc_bridge" not in data


@pytest.mark.parametrize("args", [["--usdc-from", "base"], ["--mainnet", "--usdc-from", "base?to=other"]])
def test_bad_route_stops_before_probe(monkeypatch, args):
    monkeypatch.setattr(readiness, "_resolve_address", lambda: pytest.fail("unexpected wallet lookup"))
    assert runner.invoke(setup_app, ["hl-onboard", *args]).exit_code == 2


@pytest.mark.parametrize("value", [None, "bad", "NaN", "inf", False, "-1"])
def test_invalid_balance_never_prompts_a_deposit(account, value):
    account["marginSummary"]["accountValue"] = value
    result = runner.invoke(setup_app, ["hl-onboard", "--mainnet", "--usdc-from", "base"])
    assert result.exit_code == 1
    assert "Could not verify" in result.stdout
    assert "https://" not in result.stdout
    assert "deposit" not in result.stdout.lower()


@pytest.mark.parametrize("case", ["missing", "unknown", "funded", "position"])
def test_no_route_for_missing_unknown_or_active_wallet(monkeypatch, account, case):
    if case == "missing":
        monkeypatch.setattr(readiness, "_resolve_address", lambda: None)
    if case == "unknown":
        account.pop("assetPositions")
    if case == "funded":
        account["marginSummary"]["accountValue"] = "5"
    if case == "position":
        account["assetPositions"].append({"position": {}})
    result = runner.invoke(setup_app, ["hl-onboard", "--mainnet", "--usdc-from", "solana", "--json"])
    assert result.exit_code == (0 if case in {"funded", "position"} else 1)
    data = json.loads(result.stdout)
    assert "usdc_bridge" not in data
    assert data["browser_action_url"] is None


def test_connection_error_never_prompts_funding(monkeypatch, account):
    def offline(*args, **kwargs):
        raise ConnectionError("offline")

    monkeypatch.setattr(sys.modules["hyperliquid.info"], "Info", offline)
    result = runner.invoke(setup_app, ["hl-onboard", "--mainnet", "--usdc-from", "base"])
    assert result.exit_code == 1
    assert "Could not verify" in result.stdout
    assert "deposit" not in result.stdout.lower()
    assert "https://" not in result.stdout


def test_mainnet_probes_the_wallet_it_displays(monkeypatch, account):
    # A keystore refresh can change which address sorts first between reads.
    wallets = iter([address, "0x" + "34" * 20])
    monkeypatch.setattr(readiness, "_resolve_address", lambda: next(wallets))
    info = sys.modules["hyperliquid.info"].Info()
    queried = []

    def state(path, request):
        queried.append(request["user"])
        value = "5" if request["user"] == address else "0"
        return {"marginSummary": {"accountValue": value}, "assetPositions": []}

    monkeypatch.setattr(info, "post", state)
    result = runner.invoke(setup_app, ["hl-onboard", "--mainnet", "--usdc-from", "base", "--json"])
    data = json.loads(result.stdout)
    assert queried == [data["address"]] == [address]
    assert result.exit_code == 0
    assert data["browser_action_url"] is None
    assert "usdc_bridge" not in data


@pytest.mark.parametrize("invalid", ["0xbackup", "0x" + "gg" * 20, "0x" + "00" * 20])
def test_bad_keystore_name_never_prompts_funding(monkeypatch, account, invalid):
    monkeypatch.setattr(readiness, "_resolve_address", lambda: invalid)
    info = sys.modules["hyperliquid.info"].Info()
    monkeypatch.setattr(info, "post", lambda *args: pytest.fail("unexpected account lookup"))
    result = runner.invoke(setup_app, ["hl-onboard", "--mainnet", "--usdc-from", "base", "--json"])
    data = json.loads(result.stdout)
    assert result.exit_code == 1
    assert data["onboarding"]["status"] == "unknown"
    assert data["browser_action_url"] is None
    assert "usdc_bridge" not in data

    human = runner.invoke(setup_app, ["hl-onboard", "--mainnet", "--usdc-from", "base"])
    assert human.exit_code == 1
    assert "invalid wallet address" in human.stdout
    assert "https://" not in human.stdout
