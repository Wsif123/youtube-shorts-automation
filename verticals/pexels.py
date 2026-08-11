"""Pexels stock-video b-roll — free API clip source.

Primary b-roll source when a PEXELS_API_KEY is set; the pipeline falls
back to deAPI FLUX images, then solid-color frames.

Get a free API key at https://www.pexels.com/api/ (no payment card needed).
Rate limit on the free tier: 200 requests/hour.
"""

from pathlib import Path

import requests

from .config import _get_key
from .log import log

PEXELS_BASE = "https://api.pexels.com/v1"


def get_pexels_key() -> str:
    return _get_key("PEXELS_API_KEY")


def search_videos(query: str, per_page: int = 10, orientation: str = "portrait"):
    """Search Pexels for videos. Returns parsed video entries (raw JSON list)."""
    api_key = get_pexels_key()
    if not api_key:
        raise RuntimeError("PEXELS_API_KEY not set")

    r = requests.get(
        f"{PEXELS_BASE}/videos/search",
        params={"query": query, "per_page": per_page, "orientation": orientation},
        headers={"Authorization": api_key},
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Pexels search {r.status_code}: {r.text[:300]}")
    return r.json().get("videos", [])


def _pick_file(video: dict) -> dict | None:
    """Pick the best video_file: prefer portrait-ish HD mp4, largest size."""
    files = [
        f for f in video.get("video_files", [])
        if f.get("file_type") == "video/mp4"
        and f.get("link")
        and f.get("width") and f.get("height")
    ]
    if not files:
        return None
    files.sort(key=lambda f: f["width"] * f["height"], reverse=True)
    return files[0]


def _search_query(prompt: str) -> str:
    """Trim an AI-image prompt into a short stock-footage search phrase."""
    q = prompt.strip()
    for cut in (". ", ", photorealistic", ", cinematic", ", 8K", ", shallow"):
        idx = q.find(cut)
        if idx > 0:
            q = q[:idx]
    q = q.strip(", .").replace("shot of", "")
    return q[:80] if q else prompt


def download_clip(query: str, out_path: Path, timeout: int = 180, used_ids: set | None = None) -> Path:
    """Download the best-matching portrait stock clip from Pexels.

    used_ids: set of Pexels video IDs already used in this video — they are
    skipped so each segment gets a distinct clip when possible.
    """
    query = _search_query(query)
    videos = search_videos(query, per_page=10)
    if not videos:
        raise RuntimeError(f"Pexels: no videos for query {query!r}")

    def _usable(v):
        return _pick_file(v) and (not used_ids or v.get("id") not in used_ids)

    video = next((v for v in videos if _usable(v)), None)
    if not video:
        raise RuntimeError(f"Pexels: no downloadable mp4 for query {query!r}")

    entry = _pick_file(video)
    r = requests.get(entry["link"], timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"Pexels download {r.status_code}")
    out_path.write_bytes(r.content)
    if used_ids is not None:
        used_ids.add(video["id"])
    log(f"Pexels: downloaded clip {video.get('id')} ({entry['width']}x{entry['height']})")
    return out_path


def clip_from_query(query: str, out_path: Path, used_ids: set | None = None) -> Path:
    """Download a matching portrait stock clip to out_path."""
    log(f"Pexels: fetching stock clip for {query!r}...")
    download_clip(query, out_path, used_ids=used_ids)
    return out_path


def search_photos(query: str, per_page: int = 5, orientation: str = "square"):
    """Search Pexels photos. Returns parsed photo entries (raw JSON list)."""
    api_key = get_pexels_key()
    if not api_key:
        raise RuntimeError("PEXELS_API_KEY not set")

    r = requests.get(
        f"{PEXELS_BASE}/search",
        params={"query": query, "per_page": per_page, "orientation": orientation},
        headers={"Authorization": api_key},
        timeout=30,
    )
    if r.status_code != 200:
        raise RuntimeError(f"Pexels photo search {r.status_code}: {r.text[:300]}")
    return r.json().get("photos", [])


def download_photo(query: str, out_path: Path, timeout: int = 90, used_ids: set | None = None) -> Path:
    """Download a square photo matching the query to out_path.

    used_ids: set of Pexels photo IDs already used in this video — they are
    skipped so each overlay gets a distinct image when possible.
    """
    query = _search_query(query)
    photos = search_photos(query, per_page=20)
    if not photos:
        raise RuntimeError(f"Pexels: no photos for query {query!r}")

    photo = next(
        (p for p in photos
         if p.get("src", {}).get("large") and (not used_ids or p.get("id") not in used_ids)),
        None,
    )
    if not photo:
        raise RuntimeError(f"Pexels: no downloadable photo for query {query!r}")

    r = requests.get(photo["src"]["large"], timeout=timeout)
    if r.status_code != 200:
        raise RuntimeError(f"Pexels photo download {r.status_code}")
    out_path.write_bytes(r.content)
    if used_ids is not None:
        used_ids.add(photo["id"])
    log(f"Pexels: downloaded photo {photo.get('id')} ({out_path.name})")
    return out_path
