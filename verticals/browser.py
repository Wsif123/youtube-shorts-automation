"""OpenCLI browser bridge — drive the user's logged-in Chrome via `opencli`.

Used to talk to claude.ai for free (no API key, free plan) inside the
user's real browser session. Works around the Windows cmd-shim arg
splitting and the 8K command-line limit by base64-wrapping all JS passed
to `eval` and chunking long prompts.
"""

import base64
import json
import os
import shutil
import subprocess
import time

from .log import log

OPENCLI = "opencli"
SCRIPT_SESSION = "pipeline"
RESEARCH_SESSION = "research"

# Chrome profile the pipeline must use. Resolved from (in order):
#   VERTICALS_CHROME_PROFILE env var
#   "CHROME_PROFILE" key in ~/.verticals/config.json
#   "" (empty) -> opencli's default profile
PROFILE = os.environ.get("VERTICALS_CHROME_PROFILE", "")

def _resolve_profile() -> str:
    if PROFILE:
        return PROFILE
    try:
        cfg_file = os.path.join(os.path.expanduser("~"), ".verticals", "config.json")
        if os.path.exists(cfg_file):
            import json as _json
            return _json.loads(open(cfg_file, encoding="utf-8").read()).get("CHROME_PROFILE", "")
    except Exception:
        pass
    return ""

MAX_EVAL_CHARS = 3000  # per eval chunk — stays well under the 8K cmd-line limit

_INPUT_JS = "!!document.querySelector('[data-testid=chat-input]')"
_STOP_LABEL = "Stop response"
_FINISHED_TEXT = "Claude finished the response"


def _opencli_exe() -> str:
    """Locate the opencli executable (npm shims live outside PATH for Python)."""
    exe = shutil.which("opencli")
    if exe:
        return exe
    npm = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), "npm")
    for name in ("opencli.cmd", "opencli", "opencli.ps1"):
        cand = os.path.join(npm, name)
        if os.path.exists(cand):
            return cand
    raise RuntimeError(
        "opencli not found. Install with: npm install -g @jackwener/opencli"
    )


def _run(*args: str) -> subprocess.CompletedProcess:
    exe = _opencli_exe()
    profile = _resolve_profile()
    args = ("--profile", profile, *args) if profile else args
    if exe.endswith(".ps1"):
        quoted = " ".join(f"'{a}'" for a in args)
        cmd = ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass",
               "-Command", f"& '{exe}' {quoted}"]
    else:
        cmd = [exe, *args]
    try:
        return subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
        )
    except FileNotFoundError:
        raise RuntimeError(
            f"opencli not found at {exe}. Install with: npm install -g @jackwener/opencli"
        )


def _stdout(*args: str) -> str:
    r = _run(*args)
    if r.returncode != 0:
        raise RuntimeError(
            f"opencli {' '.join(args)} failed: {(r.stderr or r.stdout)[:400]}"
        )
    return r.stdout


def _eval(session: str, js: str):
    """Execute JS in the page context. Base64-wrapped to survive arg re-splitting."""
    b64 = base64.b64encode(js.encode("utf-8")).decode("ascii")
    return _stdout("browser", session, "eval", f"(function(){{return eval(atob('{b64}'))}})()")


def _wait_for(session: str, js_cond: str, timeout: float, step: float = 2.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            out = _eval(session, js_cond).strip()
            if out and out not in ("false", "0", "null", "undefined"):
                return True
        except Exception:
            pass
        time.sleep(step)
    return False


def daemon_available() -> bool:
    """True when the OpenCLI daemon + a connected browser profile are ready."""
    try:
        import requests

        r = requests.get(
            "http://localhost:19825/status",
            timeout=2,
            headers={"X-OpenCLI": "1"},
        )
        return r.status_code == 200
    except Exception:
        return False


def _close_tab(session: str, target: str | None):
    if not target:
        return
    try:
        _stdout("browser", session, "tab", "close", target)
    except Exception:
        pass


def _insert_text(session: str, text: str) -> int:
    """Insert text into the chat input in chunks (command-line length limit)."""
    total = 0
    for i in range(0, len(text), MAX_EVAL_CHARS):
        chunk = text[i:i + MAX_EVAL_CHARS]
        b64 = base64.b64encode(chunk.encode("utf-8")).decode("ascii")
        js = (
            "(()=>{const e=document.querySelector('[data-testid=chat-input]');"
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


def _stop_exists_js() -> str:
    return f"[...document.querySelectorAll('button')].some(b=>b.ariaLabel==='{_STOP_LABEL}')"


def _finished_js() -> str:
    return f"document.body.innerText.includes('{_FINISHED_TEXT}')"


def _last_reply(session: str) -> str:
    """Read the last assistant message from the message rows."""
    js = (
        "(()=>{const rows=[...document.querySelectorAll('[class~=\"group/message-row\"]')];"
        "const last=rows[rows.length-1];if(!last)return '';"
        "const ps=last.querySelectorAll('.font-claude-response-body');"
        "return ps.length?Array.from(ps).map(p=>p.innerText).join('\\n\\n'):last.innerText;})()"
    )
    return _eval(session, js).strip()


def _extract_last_reply(session: str) -> str:
    """Fallback extractor: parse the markdown the `extract` command returns."""
    out = _stdout("browser", session, "extract")
    try:
        data = json.loads(out)
    except Exception:
        return ""
    content = data.get("content", "")
    marker = "## Claude responded:"
    idx = content.rfind(marker)
    if idx >= 0:
        return content[idx + len(marker):].strip()
    return ""


def browser_ask(prompt: str, session: str = SCRIPT_SESSION, timeout: float = 240.0) -> str:
    """Ask Claude in the logged-in browser chat. Returns the reply text."""
    log(f"Claude browser ({session}): your logged-in free account")

    open_out = _stdout("browser", session, "open", "https://claude.ai/new")
    target = None
    try:
        target = json.loads(open_out).get("page")
    except Exception:
        pass

    try:
        if not _wait_for(session, _INPUT_JS, 45.0):
            raise RuntimeError(
                "claude.ai chat input did not appear (is the browser logged into Claude?)"
            )

        _insert_text(session, prompt)
        _stdout("browser", session, "keys", "Enter")

        # Phase 1: wait for streaming to start (stop button) or finish marker
        _wait_for(
            session,
            f"({_stop_exists_js()})||({_finished_js()})",
            90.0,
        )
        # Phase 2: wait for streaming to finish (stop button gone)
        if not _wait_for(session, f"!({_stop_exists_js()})", timeout):
            log("Timeout waiting for Claude to finish streaming.")
        time.sleep(2)

        reply = _last_reply(session)
        if not reply:
            reply = _extract_last_reply(session)
        if not reply:
            raise RuntimeError("Claude returned an empty response")
        if "message limit" in reply or "out of messages" in reply:
            raise RuntimeError(f"Claude free plan limit reached: {reply[:200]}")
        return reply
    finally:
        _close_tab(session, target)
