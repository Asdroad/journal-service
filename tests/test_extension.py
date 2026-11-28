import json
import shutil
import subprocess
from pathlib import Path

import pytest

EXTENSION = Path(__file__).resolve().parent.parent / "extension"


def test_manifest_asks_only_for_what_it_uses():
    manifest = json.loads((EXTENSION / "manifest.json").read_text())
    assert manifest["manifest_version"] == 3
    # Страница сканируется только по нажатию на значок: без доступа ко всем сайтам заранее.
    assert set(manifest["permissions"]) == {"activeTab", "scripting", "storage"}
    assert all("localhost" in h or "127.0.0.1" in h for h in manifest["host_permissions"])
    for name in ("background.js", "issn.js", "scan.js", "options.html"):
        assert (EXTENSION / name).exists(), name


@pytest.mark.skipif(not shutil.which("node"), reason="нужен Node.js")
def test_extension_javascript():
    result = subprocess.run(["node", "--test", *map(str, sorted((EXTENSION / "test").glob("*.test.js")))], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
