"""Gemini (browser) b-roll image generation — free, via the user's logged-in Chrome.

Drop-in replacement for `generate_broll`: one generated image per b-roll
prompt, grabbed from the live page via canvas serialization (Chrome blocks
automated downloads; blob URLs die on reload and can't be XHR'd).

Flow per prompt (single reused conversation):
  focus input -> clear -> insert prompt -> click "Send message" ->
  wait for new blob image -> canvas toDataURL -> save -> crop to 9:16.
"""

import base64
import time
from pathlib import Path

from .browser import _eval, _stdout, _wait_for
from .log import log

SESSION = "gemini_broll"

_INPUT_JS = "!!document.querySelector('div[aria-label*=\"Enter a prompt\"]')"
_SEND_JS = "[...document.querySelectorAll('button')].some(b=>b.ariaLabel==='Send message')"
_STOP_JS = "[...document.querySelectorAll('button')].some(b=>b.ariaLabel==='Stop response')"
_MAX_EVAL_CHARS = 3000


def _insert_text(session: str, text: str) -> int:
    total = 0
    for i in range(0, len(text), _MAX_EVAL_CHARS):
        chunk = text[i:i + _MAX_EVAL_CHARS]
        b64 = base64.b64encode(chunk.encode("utf-8")).decode("ascii")
        js = (
            "(()=>{const e=document.querySelector('div[aria-label*=\"Enter a prompt\"]');"
            "e.focus();const sel=window.getSelection();if(sel&&sel.rangeCount){"
            "const r=sel.getRangeAt(0);r.selectNodeContents(e);r.collapse(false);"
            "sel.removeAllRanges();sel.addRange(r);}"
            f"document.execCommand('insertText',false,atob('{b64}'));"
            "return e.innerText.length;})()"
        )
        out = _eval(session, js).strip()
        try:
            total = int(out)
        except ValueError:
            pass
    return total


def _blob_js() -> str:
    return (
        "(()=>{const imgs=[...document.querySelectorAll('img')].filter(i=>"
        "i.offsetParent!==null&&i.src.startsWith('blob:')&&i.naturalWidth>200);"
        "return imgs.length})()"
    )


def _blob_count(session: str) -> int:
    out = _eval(session, _blob_js()).strip()
    try:
        return int(out)
    except ValueError:
        return -1


def _send(session: str) -> None:
    js = (
        "(()=>{const b=[...document.querySelectorAll('button')]."
        "find(x=>x.ariaLabel==='Send message');if(!b)return 'no-btn';"
        "b.click();return 'sent'})()"
    )
    _eval(session, js)


def _grab_latest(session: str) -> str:
    """Canvas-serialize the newest blob image; returns base64 (png data URL)."""
    js = (
        "(()=>{const imgs=[...document.querySelectorAll('img')].filter(i=>"
        "i.offsetParent!==null&&i.src.startsWith('blob:')&&i.naturalWidth>200);"
        "const img=imgs[imgs.length-1];if(!img)return 'NO_IMG';"
        "const c=document.createElement('canvas');"
        "c.width=img.naturalWidth;c.height=img.naturalHeight;"
        "const ctx=c.getContext('2d');ctx.drawImage(img,0,0);"
        "return c.toDataURL('image/png')})()"
    )
    return _eval(session, js).strip()


def generate_gemini_broll(prompts: list, out_dir: Path, per_prompt_timeout: float = 240.0) -> tuple[list[Path], list[list[Path]], list[Path | None]]:
    """Generate one Gemini image per prompt + a Pexels background clip each.

    Returns (segments, overlays=[], background_clips) where background_clips[i]
    is a stock clip path (None if download failed) — the clips play full-frame
    behind the images during assembly.
    """
    log(f"Gemini browser b-roll: {len(prompts)} images, one per prompt (session {SESSION})")

    out_dir.mkdir(parents=True, exist_ok=True)
    _stdout("browser", SESSION, "open", "https://gemini.google.com/app")
    if not _wait_for(SESSION, _INPUT_JS, 60.0):
        raise RuntimeError(
            "Gemini input did not appear (is the browser logged into Gemini?)"
        )
    time.sleep(2)

    segments = []
    clips = []
    used_ids: set = set()
    prev_count = _blob_count(SESSION)
    for i, prompt in enumerate(prompts):
        out_path = out_dir / f"broll_{i}.png"
        if out_path.exists():
            segments.append(out_path)
            bg = out_dir / f"bg_{i}.mp4"
            clips.append(bg if bg.exists() else None)
            continue

        log(f"Gemini image {i+1}/{len(prompts)}: {prompt[:60]}...")
        _insert_text(SESSION, prompt)
        _send(SESSION)

        # Phase 1: generation started (stop button) or image already appeared
        started = _wait_for(
            SESSION,
            f"({_STOP_JS})||(({_blob_js()})>{prev_count})",
            per_prompt_timeout,
        )
        if not started:
            raise RuntimeError(f"Timeout waiting for Gemini to start image {i+1}")
        # Phase 2: generation finished (stop gone) and image rendered
        _wait_for(
            SESSION,
            f"(!({_STOP_JS}))&&(({_blob_js()})>{prev_count})",
            per_prompt_timeout,
        )
        time.sleep(2)
        if _blob_count(SESSION) <= prev_count:
            log(f"Gemini image {i+1} produced no image")
            continue
        dataurl = _grab_latest(SESSION)
        if not dataurl.startswith("data:image/png;base64,"):
            log(f"Gemini image {i+1} grab failed: {dataurl[:80]} — skipping")
            prev_count = max(_blob_count(SESSION), prev_count)
            continue
        data = base64.b64decode(dataurl.split(",", 1)[1])
        out_path.write_bytes(data)
        segments.append(out_path)
        log(f"  saved {out_path.name} ({len(data)/1024:.0f} KB)")
        prev_count = _blob_count(SESSION)

        # Background clip (best-effort — never blocks the image)
        bg = out_dir / f"bg_{i}.mp4"
        clip = None
        try:
            from .pexels import download_clip

            download_clip(prompt, bg, used_ids=used_ids)
            clip = bg
            log(f"  bg clip saved {bg.name}")
        except Exception as e:
            log(f"  bg clip {i+1} failed: {e}")
        clips.append(clip)
        time.sleep(1)

    if not segments:
        raise RuntimeError("Gemini produced no b-roll images at all")
    return segments, [[] for _ in segments], clips
