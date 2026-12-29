"""Check the licence and instructions users receive from the wheel."""

from email.parser import BytesHeaderParser
from pathlib import Path
from zipfile import ZipFile

import pytest

from tests.support.skill import install_project_skill
from tests.support.workspace import TempWorkspace


@pytest.mark.slow
def test_wheel_carries_the_recipe_licence(wheel: Path, temp_workspace: TempWorkspace) -> None:
    with ZipFile(wheel) as archive:
        (name,) = [entry for entry in archive.namelist() if entry.endswith(".dist-info/METADATA")]
        metadata = BytesHeaderParser().parsebytes(archive.read(name))
        (expression,) = metadata.get_all("License-Expression", [])
        assert "MIT" in expression.split(" AND ")
        path = "licenses/seo-guides-MIT.txt"
        assert path in metadata.get_all("License-File", [])
        notice = archive.read(name.removesuffix("METADATA") + "licenses/" + path)

    assert notice.startswith(b"MIT License\n\nCopyright (c) 2026 bogzak\n")
    folder = install_project_skill(temp_workspace.root)
    recipes = (folder / "references/recipes.md").read_bytes()
    assert recipes.count(notice) == 1
