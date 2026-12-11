"""Make requests through the Requester, which owns admission and retry policy.

fetcher: Fetcher, FetcherFactory, FetchPolicy, ProbesHttpVersion, Request, FetchResult,
FetchFailure, aiohttp_fetcher, header_values, joined_header, DEFAULT_USER_AGENT.
politeness: RequestLimits, RateGate, global_cap.
requester: Requester, RequestRate, RequestStart, NotStarted, Attempted, ProbeResult,
watchdog_seconds.
body: BODY_LIMIT, is_decodable. proxy: SECRET_KEYS, ProxyVariables.
proxy_connect: CONNECT_STREAM_LIMIT, connect_authority, establish_tunnel.
system_dns: resolve_system. tls: tls_context_with_source.
zstd_provider: zstd_module_name.
"""
