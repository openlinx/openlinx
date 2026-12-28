"""Verify named Workspace discovery, creation and settings through the Workspace API."""

import os
from pathlib import Path

import pytest

from openlinx.crawl.settings import CrawlSettings
from openlinx.output.diagnostics import OpenLinxError
from openlinx.output.reporter import Collected
from openlinx.services.settings import default_tables
from openlinx.services.workspace import InitRequest, init_workspace
from openlinx.workspace.creation import create_data_folder
from openlinx.workspace.discovery import crawl_folders, named_workspace, resolve_workspace
from openlinx.workspace.settings import load_settings
from tests.support.filesystem import before_open, file_symlink, windows_share
from tests.support.workspace import TempWorkspace


def test_a_named_root_is_also_a_workspace_by_path(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    shop = data / "workspaces" / "shop"
    (shop / "crawls").mkdir(parents=True)

    workspace = resolve_workspace(cwd=shop / "crawls", flag=None, home=home)
    explicit = resolve_workspace(cwd=temp_workspace.root, flag=shop, home=home)

    assert workspace == explicit
    assert (
        workspace.root,
        workspace.data_dir,
        workspace.crawls_dir,
        workspace.settings_file,
        workspace.is_global,
        workspace.global_data_dir,
    ) == (shop, shop, shop / "crawls", shop / "openlinx.toml", False, data)


def test_a_named_workspace_inherits_global_settings(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    data.mkdir()
    (data / "openlinx.toml").write_text("[crawl]\nmax_urls = 17\n", encoding="utf-8")

    settings = load_settings(named_workspace(home, "shop"), default_tables())

    assert settings.table(CrawlSettings).max_urls == 17
    assert not (data / "workspaces").exists()


def test_init_by_path_creates_both_data_folders(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    shop = data / "workspaces" / "shop"
    request = InitRequest(cwd=temp_workspace.root, home=home, workspace=shop)

    result = init_workspace(request, Collected())

    assert result.created == [
        data,
        data / ".gitignore",
        data / "crawls",
        shop,
        shop / ".gitignore",
        shop / "crawls",
        shop / "openlinx.toml",
    ]
    for folder in (data, shop):
        assert (folder / "crawls").is_dir()
        assert (folder / ".gitignore").read_bytes() == (
            b"# Created by OpenLinx: crawl data is not committed.\n*\n"
        )
    assert (shop / "openlinx.toml").is_file()
    assert not (data / "openlinx.toml").exists()


def test_global_settings_do_not_mark_a_local_parent_of_a_named_workspace(
    temp_workspace: TempWorkspace,
) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    data.mkdir()
    global_file = data / "openlinx.toml"
    global_file.write_bytes(b"[crawl]\nmax_urls = 17\n")
    shop = data / "workspaces" / "shop"
    reporter = Collected()

    request = InitRequest(cwd=temp_workspace.root, home=home, workspace=shop)
    result = init_workspace(request, reporter)

    assert not reporter.warnings
    assert global_file.read_bytes() == b"[crawl]\nmax_urls = 17\n"
    assert load_settings(result.workspace, default_tables()).table(CrawlSettings).max_urls is None


@pytest.mark.parametrize(
    "relative",
    [
        ".openlinx",
        ".openlinx/crawls",
        ".openlinx/openlinx.toml",
        ".openlinx/workspaces",
        ".openlinx/workspaces/shop",
        ".openlinx/workspaces/shop/crawls",
        ".openlinx/workspaces/shop/openlinx.toml",
    ],
)
def test_named_workspace_refuses_managed_links(
    temp_workspace: TempWorkspace, relative: str
) -> None:
    home = temp_workspace.home
    link = home / relative
    link.parent.mkdir(parents=True, exist_ok=True)
    file_symlink(link, str(temp_workspace.root / "missing"))

    with pytest.raises(OpenLinxError) as raised:
        named_workspace(home, "shop")

    assert raised.value.code == "workspace_not_writable"
    assert raised.value.diagnostic.details["path"] == str(link)


@pytest.mark.parametrize("alias_of", ["none", "home", "prefix", "sites"])
def test_init_by_path_cannot_resolve_away_a_linked_site(
    temp_workspace: TempWorkspace, alias_of: str
) -> None:
    home = temp_workspace.home
    sites = home / ".openlinx" / "workspaces"
    sites.mkdir(parents=True)
    file_symlink(sites / "shop", str(temp_workspace.root))
    shop = sites / "shop"
    if alias_of != "none":
        alias = home.with_name("alias")
        prefix = sites if alias_of == "sites" else home
        file_symlink(alias, str(prefix))
        shop = alias / shop.relative_to(prefix)
        if alias_of == "home":
            home = alias
    request = InitRequest(cwd=temp_workspace.root, home=home, workspace=shop)

    with pytest.raises(OpenLinxError) as raised:
        init_workspace(request, Collected())

    assert raised.value.code == "workspace_not_writable"
    assert list(temp_workspace.root.iterdir()) == []


@pytest.mark.parametrize(
    "kind", ["absolute", "relative"] + (["double-slash"] if os.name == "posix" else [])
)
def test_init_refuses_an_external_alias_to_a_linked_site(
    temp_workspace: TempWorkspace, kind: str
) -> None:
    home = temp_workspace.home
    shop = home / ".openlinx" / "workspaces" / "shop"
    shop.parent.mkdir(parents=True)
    outside = temp_workspace.root
    file_symlink(shop, str(outside), directory=True)
    alias = home.with_name("alias")
    target = str(shop)
    if kind == "relative":
        target = str(shop.relative_to(alias.parent))
    elif kind == "double-slash":
        target = "/" + target
    file_symlink(alias, target, directory=True)
    request = InitRequest(cwd=temp_workspace.root, home=home, workspace=alias)

    with pytest.raises(OpenLinxError) as raised:
        init_workspace(request, Collected())

    assert raised.value.code == "workspace_not_writable"
    assert list(outside.iterdir()) == []


def test_init_rejects_another_spelling_of_the_same_managed_link(
    temp_workspace: TempWorkspace,
) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    alias = home / ".OPENLINX"
    file_symlink(data, str(temp_workspace.root), directory=True)
    if not alias.is_symlink():
        # Give both names the same link identity even on a case-sensitive filesystem.
        os.link(data, alias, follow_symlinks=False)
    request = InitRequest(cwd=home, home=home, workspace=alias / "workspaces" / "shop")

    with pytest.raises(OpenLinxError) as raised:
        init_workspace(request, Collected())

    assert raised.value.code == "workspace_not_writable"
    assert list(temp_workspace.root.iterdir()) == []


def test_only_the_same_directory_inherits_managed_workspace_rules(
    temp_workspace: TempWorkspace,
) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    shop = data / "workspaces" / "shop"
    shop.mkdir(parents=True)
    other = home / ".OPENLINX" / "WORKSPACES" / "SHOP"
    if other.exists():
        # The same site must still use its own settings on case-insensitive volumes.
        expected = shop
    else:
        other.mkdir(parents=True)
        expected = other / ".openlinx"

    workspace = resolve_workspace(cwd=home, flag=other, home=home)

    assert workspace.data_dir == expected


@pytest.mark.parametrize("failure", ["stat-denied", "link-removed"])
def test_init_reports_an_unreadable_external_alias(
    temp_workspace: TempWorkspace, monkeypatch: pytest.MonkeyPatch, failure: str
) -> None:
    alias = temp_workspace.home / "site"
    file_symlink(alias, str(temp_workspace.root), directory=True)
    lstat = Path.lstat

    def inspect_link(path: Path) -> os.stat_result:
        info = lstat(path)
        if path == alias:
            if failure == "stat-denied":
                raise PermissionError("The link is no longer accessible.")
            path.unlink()
        return info

    monkeypatch.setattr(Path, "lstat", inspect_link)
    request = InitRequest(cwd=temp_workspace.root, home=temp_workspace.home, workspace=alias)
    with pytest.raises(OpenLinxError) as raised:
        init_workspace(request, Collected())

    assert raised.value.code == "workspace_not_writable"
    assert raised.value.diagnostic.details["path"] == str(alias)
    assert list(temp_workspace.root.iterdir()) == []


def test_external_aliases_can_select_a_real_named_workspace(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    shop = home / ".openlinx" / "workspaces" / "shop"
    shop.mkdir(parents=True)
    file_symlink(home / "site", str(shop), directory=True)
    file_symlink(temp_workspace.root / "alias", "../site", directory=True)

    workspace = resolve_workspace(cwd=temp_workspace.root / "alias", flag=None, home=home)

    assert workspace.root == workspace.data_dir == shop
    assert workspace.global_data_dir == home / ".openlinx"


@pytest.mark.skipif(os.name != "nt", reason="UNC paths are Windows paths")
def test_home_at_the_root_of_a_share_is_global(temp_workspace: TempWorkspace) -> None:
    drive = Path(temp_workspace.home.anchor)
    share = windows_share(drive)

    workspace = resolve_workspace(cwd=temp_workspace.root, flag=share, home=drive)

    assert workspace.is_global
    assert workspace.root == share


@pytest.mark.skipif(os.name != "nt", reason="UNC paths are Windows paths")
def test_a_unc_alias_of_home_still_stops_workspace_discovery(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    (home / "openlinx.toml").touch()
    share = windows_share(home)

    workspace = resolve_workspace(cwd=share / "work", flag=None, home=home)

    assert workspace.is_global
    assert workspace.root == share
    assert workspace.settings_file == share / ".openlinx" / "openlinx.toml"


@pytest.mark.skipif(os.name != "nt", reason="UNC paths are Windows paths")
def test_init_refuses_a_managed_link_under_the_unc_home(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    shop = home / ".openlinx" / "workspaces" / "shop"
    shop.parent.mkdir(parents=True)
    file_symlink(shop, str(temp_workspace.root), directory=True)
    request = InitRequest(cwd=temp_workspace.root, home=home, workspace=windows_share(shop))

    with pytest.raises(OpenLinxError) as raised:
        init_workspace(request, Collected())

    assert raised.value.code == "workspace_not_writable"
    assert raised.value.diagnostic.details["path"] == str(windows_share(shop))
    assert list(temp_workspace.root.iterdir()) == []


def test_init_refuses_a_cycle_of_external_workspace_aliases(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    alias = home / "alias"
    file_symlink(alias, "other", directory=True)
    file_symlink(home / "other", "alias", directory=True)

    request = InitRequest(cwd=temp_workspace.root, home=home, workspace=alias)

    with pytest.raises(OpenLinxError) as raised:
        init_workspace(request, Collected())

    assert raised.value.code == "workspace_not_writable"
    assert raised.value.diagnostic.details["error"] == "ELOOP"


def test_data_creation_rechecks_links_after_discovery(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    workspace = named_workspace(home, "shop")
    sites = home / ".openlinx" / "workspaces"
    sites.mkdir(parents=True)
    file_symlink(sites / "shop", str(temp_workspace.root))

    with pytest.raises(OpenLinxError) as raised:
        create_data_folder(workspace)

    assert raised.value.code == "workspace_not_writable"
    assert list(temp_workspace.root.iterdir()) == []


def test_inherited_settings_cannot_be_redirected_after_discovery(
    temp_workspace: TempWorkspace,
) -> None:
    home = temp_workspace.home
    workspace = named_workspace(home, "shop")
    data = home / ".openlinx"
    data.mkdir()
    outside = temp_workspace.root / "other.toml"
    outside.write_bytes(b"[crawl]\nmax_urls = 1\n")
    file_symlink(data / "openlinx.toml", str(outside))

    with pytest.raises(OpenLinxError) as raised:
        load_settings(workspace, default_tables())

    assert raised.value.code == "workspace_not_writable"


def test_concurrent_creators_share_the_global_data_folder(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    shop = data / "workspaces" / "shop"
    other = named_workspace(home, "other")
    workspace = named_workspace(home, "shop")

    def create_other() -> None:
        create_data_folder(other)

    with before_open(data / ".gitignore", create_other):
        created = create_data_folder(workspace)

    assert created == [data, shop, shop / ".gitignore", shop / "crawls"]
    assert (data / "workspaces" / "other" / "crawls").is_dir()
    assert (data / "crawls").is_dir()
    assert not (shop / "openlinx.toml").exists()


def test_a_link_inserted_while_creating_the_global_folder_cannot_receive_a_site(
    temp_workspace: TempWorkspace,
) -> None:
    home = temp_workspace.home
    data = home / ".openlinx"
    workspace = named_workspace(home, "shop")

    with (
        before_open(
            data / ".gitignore", lambda: file_symlink(data / "workspaces", str(temp_workspace.root))
        ),
        pytest.raises(OpenLinxError) as raised,
    ):
        create_data_folder(workspace)

    assert raised.value.code == "workspace_not_writable"
    assert list(temp_workspace.root.iterdir()) == []


def test_a_linked_sibling_does_not_hide_existing_crawls(temp_workspace: TempWorkspace) -> None:
    home = temp_workspace.home
    sites = home / ".openlinx" / "workspaces"
    (sites / "shop" / "crawls").mkdir(parents=True)
    (sites / "other").mkdir()
    file_symlink(sites / "other" / "crawls", str(temp_workspace.root))
    workspace = resolve_workspace(cwd=home, home=home, flag=None)

    assert list(crawl_folders(workspace)) == [
        home / ".openlinx" / "crawls",
        sites / "shop" / "crawls",
    ]
    with pytest.raises(OpenLinxError) as error:
        named_workspace(home, "other")
    assert error.value.code == "workspace_not_writable"


def test_a_site_replaced_at_creation_cannot_redirect_its_files(
    temp_workspace: TempWorkspace,
) -> None:
    workspace = named_workspace(temp_workspace.home, "shop")
    site = workspace.root

    def redirect() -> None:
        site.rename(site.with_name("old"))
        file_symlink(site, str(temp_workspace.root), directory=True)

    with before_open(site / ".gitignore", redirect), pytest.raises(OpenLinxError) as raised:
        create_data_folder(workspace)

    assert raised.value.code == "workspace_not_writable"
    assert list(temp_workspace.root.iterdir()) == []


def test_an_inherited_settings_link_cannot_be_substituted_at_open(
    temp_workspace: TempWorkspace,
) -> None:
    workspace = named_workspace(temp_workspace.home, "shop")
    settings = temp_workspace.home / ".openlinx" / "openlinx.toml"
    settings.parent.mkdir()
    settings.touch()
    other = temp_workspace.root / "other.toml"
    other.write_bytes(b"[crawl]\nmax_urls = 1\n")

    def redirect() -> None:
        settings.unlink()
        file_symlink(settings, str(other))

    with before_open(settings, redirect), pytest.raises(OpenLinxError) as raised:
        load_settings(workspace, default_tables())

    assert raised.value.code == "settings_invalid"
