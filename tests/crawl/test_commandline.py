"""Verify the arguments and quoting of a reproducible Crawl Command."""

from pathlib import PureWindowsPath

from openlinx.crawl.commandline import render_command


def test_quoting_for_posix_shells() -> None:
    command = render_command(
        "http://site.test/",
        {"user_agent": "Bob's Bot", "include": ["/blog/(a|b)"], "concurrency": 5},
    )

    assert command.sh == (
        "linx crawl http://site.test/ --include '/blog/(a|b)' "
        """--user-agent 'Bob'"'"'s Bot'"""
    )


def test_quoting_for_powershell() -> None:
    command = render_command(
        "http://site.test/", {"user_agent": "Bob's Bot", "include": ["/blog/(a|b)"]}
    )

    assert command.powershell == (
        "linx crawl http://site.test/ --include '/blog/(a|b)' --user-agent 'Bob''s Bot'"
    )


def test_a_windows_list_path_is_quoted_for_powershell() -> None:
    command = render_command(PureWindowsPath(r"C:\My Work\urls.txt"), {"max_depth": 0})

    assert command.powershell == r"linx crawl --list 'C:\My Work\urls.txt'"


def test_powershell_keeps_typographic_apostrophes_in_the_argument() -> None:
    command = render_command("https://site.test/", {"exclude": ["/women\u2019s/shoes"]})

    assert command.sh == "linx crawl https://site.test/ --exclude '/women\u2019s/shoes'"
    assert (
        command.powershell == "linx crawl https://site.test/ --exclude '/women\u2019\u2019s/shoes'"
    )


def test_sitemap_inputs_and_repeated_flags_keep_their_order() -> None:
    command = render_command(
        ("https://site.test/two", "https://site.test/one"),
        {
            "network_wait": 0,
            "timeout": 3.5,
            "rate": 1.5,
            "max_depth": 0,
            "check_external": False,
            "ignore_robots": True,
            "strip_params": ["tag,ref", "src"],
            "include": ["@news", "/sale%20now"],
            "max_urls": 20,
            "exclude": ["/x"],
        },
    )

    assert command.sh == (
        "linx crawl --sitemap https://site.test/two --sitemap https://site.test/one "
        "--include @news --include /sale%20now --exclude /x --strip-params tag,ref "
        "--strip-params src --max-urls 20 --ignore-robots --no-check-external "
        "--rate 1.5 --timeout 3.5 --network-wait 0"
    )
    assert "--include '@news' --include '/sale%20now'" in command.powershell
    assert "--strip-params 'tag,ref'" in command.powershell
