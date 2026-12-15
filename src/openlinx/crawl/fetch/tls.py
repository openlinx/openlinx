"""Build the TLS context shared by a Crawl's requests."""

import ssl
from typing import Literal

import certifi

type TrustSource = Literal["system", "bundled"]


def tls_context(trust_anchors: str | None = None) -> ssl.SSLContext:
    """A context that verifies each certificate and its host name against the OS trust store,
    or certifi's bundle when truststore cannot be loaded; `trust_anchors`, PEM certificates,
    are trusted besides them."""
    context, _ = tls_context_with_source()
    if trust_anchors is not None:
        context.load_verify_locations(cadata=trust_anchors)
    return context


def tls_context_with_source() -> tuple[ssl.SSLContext, TrustSource]:
    """Identify which trust source the shared TLS context loaded."""
    try:
        # truststore refuses to load on a Python runtime it does not support. Imported here, so
        # that a failed import falls back for this context instead of failing the module.
        import truststore

        return truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT), "system"
    except (ImportError, OSError):
        return ssl.create_default_context(cafile=certifi.where()), "bundled"
