"""Select the Zstd module shared by the Fetcher and Doctor."""


def zstd_module_name(python_version: tuple[int, int]) -> str:
    """Return the module imported by this Python line."""
    return "compression.zstd" if python_version >= (3, 14) else "backports.zstd"
