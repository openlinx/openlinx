"""Verify robots.txt and sitemap routes in the fixture server."""

import gzip
from io import BytesIO

import aiohttp

from tests.fixture_site.plugin import StartSite
from tests.fixture_site.routes import Robots, Site, Sitemap, SitemapIndex, oversized_sitemap
from tests.fixture_site.server import ServerHandle


async def fetch(server: ServerHandle, path: str) -> tuple[int, str, bytes]:
    async with aiohttp.ClientSession() as session, session.get(server.url(path)) as response:
        return response.status, response.headers["Content-Type"], await response.read()


async def test_robots_txt_is_served_as_declared(fixture_site: StartSite) -> None:
    text = "User-agent: *\nDisallow: /private/\n"
    server = fixture_site(Site(routes={"/robots.txt": Robots(text)}))

    assert await fetch(server, "/robots.txt") == (
        200,
        "text/plain; charset=utf-8",
        b"User-agent: *\nDisallow: /private/\n",
    )


async def test_a_sitemap_lists_absolute_urls_of_its_paths(fixture_site: StartSite) -> None:
    server = fixture_site(Site(routes={"/sitemap.xml": Sitemap(paths=["/", "/about"])}))
    base = server.base_url

    assert await fetch(server, "/sitemap.xml") == (
        200,
        "application/xml",
        (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"  <url><loc>{base}/</loc></url>\n"
            f"  <url><loc>{base}/about</loc></url>\n"
            "</urlset>\n"
        ).encode(),
    )


async def test_a_sitemap_index_lists_absolute_urls_of_its_sitemaps(
    fixture_site: StartSite,
) -> None:
    server = fixture_site(Site(routes={"/sitemap.xml": SitemapIndex(paths=["/sitemap-1.xml"])}))

    assert await fetch(server, "/sitemap.xml") == (
        200,
        "application/xml",
        (
            '<?xml version="1.0" encoding="UTF-8"?>\n'
            '<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
            f"  <sitemap><loc>{server.base_url}/sitemap-1.xml</loc></sitemap>\n"
            "</sitemapindex>\n"
        ).encode(),
    )


async def test_oversized_sitemap_expands_to_110_mib_of_spaces(fixture_site: StartSite) -> None:
    server = fixture_site(Site(routes={"/bomb.xml.gz": oversized_sitemap()}))

    status, content_type, body = await fetch(server, "/bomb.xml.gz")

    assert (status, content_type) == (200, "application/gzip")
    size = 0
    with gzip.GzipFile(fileobj=BytesIO(body), mode="rb") as stream:
        while chunk := stream.read(64 * 1024):
            assert chunk.count(b" ") == len(chunk)
            size += len(chunk)
    assert size == 115_343_360
