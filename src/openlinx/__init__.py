"""OpenLinx is an agent-first SEO crawler.

__init__: __file__, __version__.
aio: first_of, loop_factory.
clock: Clock, SystemClock.
file_open: create_file_no_follow, open_file_no_follow.
json_numbers: decode_json_object, encode_json.
naming: COMMAND_NAME, CRAWLER_PAGE_URL, DATA_DIR_NAME, DEFAULT_ROBOTS_TOKEN,
GLOBAL_DATA_DIR, PACKAGE_NAME, PRODUCT_NAME, SETTINGS_FILE_NAME, SKILL_NAME, invoked_command.
proxy_urls: proxy_url, split_absolute_url.

Importing the package reads the installed distribution version. The __version__
string is available to Python callers and supplies the CLI and the default User-Agent.
Installation diagnostics read the package path that Python supplies in __file__.
"""

from importlib.metadata import version

from openlinx.naming import PACKAGE_NAME

__version__ = version(PACKAGE_NAME)
