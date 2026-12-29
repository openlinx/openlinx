"""Share the HTTP recheck instructions across response, image and canonical Rules."""

from openlinx.naming import COMMAND_NAME

HTTP_RECHECK = (
    f"For Internal URLs, inspect the saved response with {COMMAND_NAME} http-rechecks. "
    "Respect Retry-After when applicable and recheck within the site's load limits. "
    "Investigate persistent failures."
)
