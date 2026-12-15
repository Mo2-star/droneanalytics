"""In development the dashboard runs on Vite, which forwards only listed path prefixes to the API."""
import re
from pathlib import Path

from backend.main import app

VITE_CONFIG = Path(__file__).resolve().parents[1] / "vite.config.js"


def test_every_api_route_is_forwarded_by_the_dev_server():
    listed = re.search(r"BACKEND_PREFIXES = \[(.*?)\]", VITE_CONFIG.read_text(), re.S).group(1)
    proxied = set(re.findall(r"'([^']+)'", listed))
    prefixes = {path.strip("/").split("/")[0] for path in app.openapi()["paths"]} - {""}
    assert prefixes <= proxied, f"add to BACKEND_PREFIXES in vite.config.js: {sorted(prefixes - proxied)}"
