"""Verify which Seeds a byte stream supplies to List mode."""

import pytest

from openlinx.crawl.list_input import read_list


def test_comments_blank_lines_and_duplicates_are_ignored() -> None:
    result = read_list(
        b"# pages\n\nhttp://site.test/a\nhttp://site.test/a#top\n http://site.test/b \n"
    )

    assert [(seed.given, seed.url) for seed in result.seeds] == [
        ("http://site.test/a", "http://site.test/a"),
        ("http://site.test/b", "http://site.test/b"),
    ]


def test_invalid_lines_are_reported_in_one_warning() -> None:
    result = read_list(b"http://site.test/a\nnot a url\nftp://site.test/x\n")

    assert [seed.given for seed in result.seeds] == ["http://site.test/a"]
    assert [warning.code for warning in result.warnings] == ["list_invalid_lines"]


def test_a_utf8_byte_order_mark_is_ignored() -> None:
    result = read_list(b"\xef\xbb\xbfhttp://site.test/a\n")

    assert [seed.given for seed in result.seeds] == ["http://site.test/a"]
    assert result.warnings == ()


def test_a_utf16_list_written_by_windows_powershell_is_read() -> None:
    data = b"\xff\xfe" + "http://site.test/a\r\n".encode("utf-16-le")

    result = read_list(data)

    assert [seed.given for seed in result.seeds] == ["http://site.test/a"]
    assert result.warnings == ()


@pytest.mark.parametrize(
    ("marker", "encoding"),
    [(b"", "utf-8"), (b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")],
)
def test_mixed_line_endings_separate_seeds_at_character_boundaries(
    marker: bytes, encoding: str
) -> None:
    # In either UTF-16 byte order the fragment contains unaligned CR and LF byte pairs.
    first = "http://site.test/a#\u0100\u0d05\u0100\u0a05\u0100"
    text = f"{first}\rhttp://site.test/b\r\nhttp://site.test/c\nhttp://site.test/d"

    result = read_list(marker + text.encode(encoding))

    assert [seed.given for seed in result.seeds] == [
        first,
        "http://site.test/b",
        "http://site.test/c",
        "http://site.test/d",
    ]
    assert result.warnings == ()


def test_an_undecodable_line_keeps_the_other_seeds() -> None:
    for marker, encoding, broken in (
        (b"", "utf-8", b"\xff"),
        (b"\xfe\xff", "utf-16-be", b"\xd8\x00"),
        (b"\xff\xfe", "utf-16-le", b"\x00\xd8"),
    ):
        before = "http://site.test/a\n".encode(encoding)
        after = "\nhttp://site.test/b\n".encode(encoding)

        result = read_list(marker + before + broken + after + b"\xff")

        assert [seed.given for seed in result.seeds] == ["http://site.test/a", "http://site.test/b"]
        assert [(w.code, w.details["count"]) for w in result.warnings] == [
            ("list_invalid_lines", 2)
        ]
