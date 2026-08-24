"""Default (simulated-store) mode must never import the Shopify adapter.

Same lazy-import discipline as the GCP adapters (test_no_google_imports.py):
a fresh interpreter imports margvia_platform, builds a fully local platform
with Shopify flags off, and asserts the ``margvia_platform.shopify`` module
never landed in ``sys.modules``. Deviation notice: docs/shopify-connection.md.
"""

import subprocess
import sys

SCRIPT = """
import sys

import margvia_platform
from margvia_platform import Settings, build_platform

settings = Settings(_env_file=None, mode="local", store="memory", bus="local", tasks="local")
assert settings.shopify_enabled is False
platform = build_platform(settings)

shopify_modules = sorted(
    name for name in sys.modules if name.startswith("margvia_platform.shopify")
)
assert not shopify_modules, f"shopify adapter imported with flags off: {shopify_modules}"
print("NO_SHOPIFY_IMPORTS_OK")
"""


def test_default_mode_never_imports_shopify_adapter():
    result = subprocess.run(
        [sys.executable, "-c", SCRIPT],
        capture_output=True,
        text=True,
        timeout=120,
    )
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert "NO_SHOPIFY_IMPORTS_OK" in result.stdout
