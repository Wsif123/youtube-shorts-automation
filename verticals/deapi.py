"""deAPI (app.deapi.ai) image generation — free-credit provider.

Fallback chain used by b-roll/thumbnail: deAPI -> Gemini -> solid frame.
deAPI jobs are async: submit POST /api/v2/images/generations, poll
GET /api/v2/jobs/{request_id} until done, download result_url.
"""

import time
from pathlib import Path

import requests

from .config import _get_key
from .log import log

DEAPI_BASE = "https://api.deapi.ai"
DEAPI_MODEL = "Flux_2_Klein_4B_BF16"
DEAPI_STEPS = 4
DEAPI_MAX_HEIGHT = 1536  # Klein caps height at 1536; broll crop handles the rest


def get_deapi_key() -> str:
    return _get_key("DEAPI_API_KEY")


def generate_image(
    prompt: str,
    output_path: Path,
    width: int,
    height: int,
    timeout: int = 240,
) -> Path:
    """Generate an image via deAPI and save it to output_path."""
    api_key = get_deapi_key()
    if not api_key:
        raise RuntimeError("DEAPI_API_KEY not set")

    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}

    # FLUX.2 Klein rejects heights above 1536 — clamp and let the caller's
    # 9:16 crop logic stretch/crop the result into place.
    if height > DEAPI_MAX_HEIGHT:
        height = DEAPI_MAX_HEIGHT

    r = requests.post(
        f"{DEAPI_BASE}/api/v2/images/generations",
        json={
            "prompt": prompt,
            "model": DEAPI_MODEL,
            "width": width,
            "height": height,
            "seed": int(time.time()) % 100000,
            "steps": DEAPI_STEPS,
        },
        headers=headers,
        timeout=60,
    )
    if r.status_code != 200:
        raise RuntimeError(f"deAPI submit {r.status_code}: {r.text[:300]}")
    request_id = r.json()["data"]["request_id"]

    deadline = time.time() + timeout
    while time.time() < deadline:
        r = requests.get(f"{DEAPI_BASE}/api/v2/jobs/{request_id}", headers=headers, timeout=30)
        if r.status_code != 200:
            raise RuntimeError(f"deAPI poll {r.status_code}: {r.text[:300]}")
        data = r.json().get("data", {})
        status = data.get("status")
        if status == "done":
            url = data.get("result_url")
            if not url:
                raise RuntimeError("deAPI job done but no result_url")
            img = requests.get(url, timeout=60)
            if img.status_code != 200:
                raise RuntimeError(f"deAPI download {img.status_code}")
            output_path.write_bytes(img.content)
            return output_path
        if status in ("failed", "error"):
            raise RuntimeError(
                f"deAPI job failed: {data.get('error_message') or data.get('error_code')}"
            )
        time.sleep(2)

    raise RuntimeError(f"deAPI job timed out after {timeout}s")
