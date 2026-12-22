"""Parameterization seams: update feed and packaging inputs keep Freefall defaults."""

from __future__ import annotations

import copy
import hashlib
import importlib.util
from pathlib import Path

import pytest

from freefall import update
from freefall.update import Feed, UpdateError

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "clients/windows/packaging"


def test_update_feed_env_overrides_keep_defaults():
    assert update.default_feed({}) == Feed()
    feed = update.default_feed(
        {
            update.REPO_ENV: "acme/alberuni",
            update.MANIFEST_ENV: "alberuni-update.json",
            update.USER_AGENT_ENV: "Alberuni-update-check",
        }
    )
    assert feed.repo == "acme/alberuni"
    assert feed.releases_api == "https://api.github.com/repos/acme/alberuni/releases?per_page=20"
    assert feed.asset_url("v1.0.0", "Alberuni-macOS.dmg") == (
        "https://github.com/acme/alberuni/releases/download/v1.0.0/Alberuni-macOS.dmg"
    )
    assert feed.manifest_name == "alberuni-update.json" and feed.signature_name == "alberuni-update.json.sig"
    assert feed.user_agent == "Alberuni-update-check"
    # The allowed hosts stay GitHub only even with another repo.
    feed.check_url("https://github.com/acme/alberuni/releases/download/v1.0.0/x")
    with pytest.raises(UpdateError, match="Refused"):
        feed.check_url("https://example.com/x")


def test_update_repo_alias_and_validation():
    alias = update.default_feed({update.REPO_ENV_ALIAS: "acme/alberuni"})
    assert alias.repo == "acme/alberuni" and alias.user_agent == update.USER_AGENT
    with pytest.raises(UpdateError, match="owner/repo"):
        update.default_feed({update.REPO_ENV: "not a repo"})
    with pytest.raises(UpdateError, match="file name"):
        update.default_feed({update.MANIFEST_ENV: "../bad.json"})
    with pytest.raises(UpdateError, match="one line"):
        update.default_feed({update.USER_AGENT_ENV: "bad\nheader"})


def test_loopback_feed_carries_manifest_and_user_agent():
    feed = Feed.loopback(
        "http://127.0.0.1:4000",
        keys_file=None,
        repo="acme/alberuni",
        manifest_name="alberuni-update.json",
        user_agent="Alberuni-update-check",
    )
    assert feed.repo == "acme/alberuni" and feed.manifest_name == "alberuni-update.json"
    assert feed.signature_name == "alberuni-update.json.sig" and feed.user_agent == "Alberuni-update-check"


def test_packaging_defaults_and_overrides_are_present():
    build = (PKG / "build-msi.ps1").read_text(encoding="utf-8")
    for needle in (
        '[string] $ProductName = "Alberuni"',
        '[string] $Manufacturer = "Achanent Private Limited"',
        '[string] $UpgradeCode = "5509B68C-201E-486D-B750-09A684B1ED8A"',
        '[string] $FeedRepo = "Azaucifer/alberuni"',
        "FREEFALL_PRODUCT_NAME",
        "FREEFALL_MANUFACTURER",
        "FREEFALL_UPGRADE_CODE",
        "FREEFALL_FEED_REPO",
        "FREEFALL_MSI_NAME",
        '-d "ProductName=$ProductName"',
        '-d "Manufacturer=$Manufacturer"',
        '-d "UpgradeCode=$UpgradeCode"',
        '-d "FeedRepo=$FeedRepo"',
    ):
        assert needle in build, needle

    wxs = (PKG / "Freefall.wxs").read_text(encoding="utf-8")
    for needle in (
        'Name="$(var.ProductName)"',
        'Manufacturer="$(var.Manufacturer)"',
        'UpgradeCode="$(var.UpgradeCode)"',
        "https://github.com/$(var.FeedRepo)",
    ):
        assert needle in wxs, needle

    check = (PKG / "check-msi.ps1").read_text(encoding="utf-8")
    for needle in (
        '[string] $ProductName = "Alberuni"',
        '[string] $Manufacturer = "Achanent Private Limited"',
        "ALBERUNI_PRODUCT_NAME",
        "FREEFALL_PRODUCT_NAME",
    ):
        assert needle in check, needle

    appimage = (ROOT / "clients/linux/packaging/build-appimage.sh").read_text(encoding="utf-8")
    for needle in ("ALBERUNI_PRODUCT_NAME", "FREEFALL_PRODUCT_NAME", "FREEFALL_APPIMAGE_NAME", "Alberuni"):
        assert needle in appimage, needle

    dmg = (ROOT / "scripts/build_dmg.sh").read_text(encoding="utf-8")
    for needle in ("ALBERUNI_PRODUCT_NAME", "FREEFALL_PRODUCT_NAME", "FREEFALL_DMG_NAME", "Alberuni"):
        assert needle in dmg, needle

    bundle = (ROOT / "app/scripts/bundle.sh").read_text(encoding="utf-8")
    for needle in ("ALBERUNI_PRODUCT_NAME", "FREEFALL_PRODUCT_NAME", "FREEFALL_APP_NAME", "providers.json"):
        assert needle in bundle, needle


def _load(module_path: Path, monkeypatch, **env):
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    spec = importlib.util.spec_from_file_location("check_under_test", module_path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_release_files_asset_name_overrides(monkeypatch, tmp_path):
    module = _load(
        ROOT / "scripts/ci/release_files.py",
        monkeypatch,
        FREEFALL_PRODUCT_NAME="Alberuni",
    )
    assert module.INSTALLERS == (
        "Alberuni-macOS.dmg",
        "Alberuni-linux-x86_64.AppImage",
        "Alberuni-windows-x64.msi",
    )
    dist = tmp_path / "dist"
    dist.mkdir()
    for name in module.INSTALLERS:
        (dist / name).write_bytes(name.encode())
    sums = {name: hashlib.sha256(name.encode()).hexdigest() for name in module.INSTALLERS}
    (dist / "SHA256SUMS").write_text("".join(f"{digest}  {name}\n" for name, digest in sums.items()))
    assert module.problems(dist) == []


def test_check_msi_product_and_upgrade_code_overrides(monkeypatch):
    from test_check_msi import good

    module = _load(
        ROOT / "scripts/ci/check_msi.py",
        monkeypatch,
        FREEFALL_PRODUCT_NAME="Alberuni",
        FREEFALL_UPGRADE_CODE="11111111-2222-3333-4444-555555555555",
    )
    assert module.PRODUCT_NAME == "Alberuni"
    assert module.UPGRADE_CODE == "{11111111-2222-3333-4444-555555555555}"
    tables = copy.deepcopy(good())
    tables["Shortcut"][0]["Name"] = "Alberuni"
    tables["Property"][0]["Value"] = "{11111111-2222-3333-4444-555555555555}"
    assert module.problems(tables) == []
