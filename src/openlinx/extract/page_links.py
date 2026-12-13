"""Extract the element attributes associated with each HTML Link."""

from collections.abc import Mapping

import msgspec
from selectolax.lexbor import LexborHTMLParser, LexborNode

from openlinx.crawl.pages.links import locate_links
from openlinx.crawl.pages.preparation import PageInput, extractor
from openlinx.crawl.references import DiscoveredLink
from openlinx.extract.text import element_text, normalized, trimmed
from openlinx.store.page_records import LinkPosition
from openlinx.store.records import LinkType

_SECTIONS: Mapping[str, LinkPosition] = {
    "nav": "navigation",
    "header": "header",
    "footer": "footer",
    "aside": "sidebar",
}


class LinkAttributes(msgspec.Struct, frozen=True, kw_only=True):
    ordinal: int
    anchor_text: str | None
    alt_text: str | None
    hreflang: str | None
    media: str | None
    link_position: LinkPosition


class PageLinks(msgspec.Struct, frozen=True, kw_only=True):
    links: tuple[LinkAttributes, ...]


def extract_page_links(tree: LexborHTMLParser, page: PageInput, config: None) -> PageLinks:
    # Many Links share their ancestors, so each element's position is found once.
    positions: dict[int, LinkPosition] = {}
    located = locate_links(tree, page.links, expected_total=len(page.links))
    attributes: list[LinkAttributes] = []
    previous_element: int | None = None
    alt_text: str | None = None
    for link in page.links:
        if link.declared_in == "http_header":
            continue
        location = located[link.ordinal]
        element = location.element
        element_id = element.mem_id
        # Discovery keeps an element's Links together, so one alt covers its src and srcset.
        if element_id != previous_element:
            previous_element = element_id
            alt_text = _alt_text(link, element)
        attributes.append(
            LinkAttributes(
                ordinal=link.ordinal,
                anchor_text=_anchor_text(link, element),
                alt_text=alt_text,
                hreflang=_attribute(link, element, "hreflang", "hreflang"),
                media=_attribute(link, element, "mobile_alternate", "media"),
                link_position=_position(link, location.placing, positions),
            )
        )
    return PageLinks(links=tuple(attributes))


def _anchor_text(link: DiscoveredLink, element: LexborNode) -> str | None:
    if link.type != "hyperlink":
        return None
    if element.tag == "area":
        return normalized(element.attributes.get("alt") or "")
    text = normalized(element_text(element))
    if text:
        return text
    # A logo or an icon as the whole link: what its images say is the link's text.
    return normalized(" ".join(img.attributes.get("alt") or "" for img in element.css("img")))


def _alt_text(link: DiscoveredLink, element: LexborNode) -> str | None:
    if link.type != "image" or element.tag != "img":
        return None
    attributes = element.attributes
    # <img alt> has an empty value, while a missing attribute has no alt text.
    return normalized(attributes["alt"] or "") if "alt" in attributes else None


def _attribute(
    link: DiscoveredLink, element: LexborNode, link_type: LinkType, name: str
) -> str | None:
    if link.type != link_type:
        return None
    return trimmed(element.attributes.get(name) or "")


def _position(
    link: DiscoveredLink, placing: LexborNode, positions: dict[int, LinkPosition]
) -> LinkPosition:
    if link.declared_in == "head":
        return "head"
    below: list[int] = []
    position: LinkPosition = "content"
    node = placing.parent
    while node is not None and node.tag not in ("body", "html"):
        if node.mem_id in positions:
            position = positions[node.mem_id]
            break
        section = _SECTIONS.get(node.tag or "")
        if section is not None:
            position = section
            break
        below.append(node.mem_id)
        node = node.parent
    positions.update(dict.fromkeys(below, position))
    return position


PAGE_LINKS = extractor("page_links", extract_page_links, None)
