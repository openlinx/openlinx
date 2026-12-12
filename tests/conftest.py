"""Configure pytest plugins, Hypothesis profiles and the shared test event loop."""

import asyncio
import os
from collections.abc import Callable, Mapping

from hypothesis import settings

from openlinx.aio import loop_factory

pytest_plugins = [
    "pytester",
    "tests.fixture_site.plugin",
    "tests.support.doctor",
    "tests.support.isolation",
    "tests.support.workspace",
]

settings.register_profile("dev")
settings.register_profile("ci", deadline=None, print_blob=True, max_examples=200)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))


def pytest_asyncio_loop_factories() -> Mapping[str, Callable[[], asyncio.AbstractEventLoop]]:
    return {"loop_factory": loop_factory}
