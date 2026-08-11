"""b-roll generation (Pexels stock clips -> deAPI FLUX images -> solid) + Ken Burns."""

from pathlib import Path

from PIL import Image

from .config import VIDEO_WIDTH, VIDEO_HEIGHT, run_cmd
from .log import log


def _fallback_frame(i: int, out_dir: Path) -> Path:
    """Solid colour fallback frame if Pexels and FLUX both fail."""
    colors = [(20, 20, 60), (40, 10, 40), (10, 30, 50)]
    img = Image.new("RGB", (VIDEO_WIDTH, VIDEO_HEIGHT), colors[i % len(colors)])
    path = out_dir / f"broll_{i}.png"
    img.save(path)
    return path


def _crop_to_portrait(path: Path) -> None:
    """Resize/crop any image to 9:16 portrait in place."""
    img = Image.open(path).convert("RGB")
    target_w, target_h = VIDEO_WIDTH, VIDEO_HEIGHT
    orig_w, orig_h = img.size
    scale = max(target_w / orig_w, target_h / orig_h)
    new_w, new_h = int(orig_w * scale), int(orig_h * scale)
    img = img.resize((new_w, new_h), Image.LANCZOS)
    left = (new_w - target_w) // 2
    top = (new_h - target_h) // 2
    img = img.crop((left, top, left + target_w, top + target_h))
    img.save(path)


# Gemini image placement: the image's BOTTOM edge touches the canvas middle
# line (960px on a 1080x1920 canvas); a background clip covers the full frame.
IMAGE_BOTTOM_Y = VIDEO_HEIGHT // 2
IMAGE_ANIM = 0.8          # intro/outro animation seconds
IMAGE_SLIDE_IN = 120      # px the image rises from below on intro
IMAGE_SLIDE_OUT = 12      # px it dips on outro


def _gemini_filter(duration: float) -> str:
    """Shared ffmpeg filter graph for gemini_segment.

    bg (clip or black canvas) -> full 1080x1920.
    im -> contained in 1080x960, faded in/out, slides up on intro (from
    IMAGE_SLIDE_IN px below the middle line) and dips on outro.
    """
    d = duration
    a = IMAGE_ANIM
    s_in = IMAGE_SLIDE_IN
    s_out = IMAGE_SLIDE_OUT
    # smoothstep easing of t in [0,1]
    ein = f"min(t/{a},1)"
    eout = f"min(max(t-({d}-{a}),0)/{a},1)"
    return (
        f"[0:v]scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT},setsar=1,fps=30[bg];"
        f"[1:v]scale={VIDEO_WIDTH}:{IMAGE_BOTTOM_Y}:force_original_aspect_ratio=decrease,"
        f"format=rgba,fade=in:st=0:d={a}:alpha=1,fade=out:st={d-a}:d={a}:alpha=1[im];"
        f"[bg][im]overlay=x=(W-w)/2:y='({IMAGE_BOTTOM_Y}-h)+{s_in}*(1-"
        f"{ein}*{ein}*(3-2*{ein}))+{s_out}*({eout}*{eout}*(3-2*{eout}))',"
        f"format=yuv420p[v]"
    )


def gemini_segment(img_path: Path, clip_path: Path | None, out_path: Path, duration: float):
    """Render a Gemini image over a full-screen background clip.

    Layout: background (Pexels clip, cover-cropped to 1080x1920, or black
    if no clip) + the image contained at its ORIGINAL aspect ratio, centered
    horizontally, with its bottom edge on the canvas middle line (y=960).
    Intro: fade in + rise up; outro: fade out + slight dip. The source image
    is never modified — scaling happens inside ffmpeg.
    """
    vf = _gemini_filter(duration)
    if clip_path and Path(clip_path).exists():
        cmd = [
            "ffmpeg", "-stream_loop", "-1", "-i", str(clip_path),
            "-loop", "1", "-i", str(img_path),
            "-filter_complex", vf, "-map", "[v]",
            "-t", str(duration), "-r", "30",
            "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
            str(out_path), "-y", "-loglevel", "quiet",
        ]
    else:
        cmd = [
            "ffmpeg", "-f", "lavfi", "-i",
            f"color=black:size={VIDEO_WIDTH}x{VIDEO_HEIGHT}:rate=30",
            "-loop", "1", "-i", str(img_path),
            "-filter_complex", vf, "-map", "[v]",
            "-t", str(duration), "-r", "30",
            "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
            str(out_path), "-y", "-loglevel", "quiet",
        ]
    run_cmd(cmd)


def gemini_clip_segment(clip_path: Path, out_path: Path, duration: float) -> None:
    """Turn a Gemini-generated video clip (9:16, e.g. 720x1280, ~10s) into a
    full-length muted segment: scaled to 1080x1920, slowed (setpts) to hit the
    target duration, gentle fade in/out at the boundaries. Audio is dropped —
    Gemini clips carry their own (often unwanted) sound.
    """
    import subprocess
    probe = subprocess.run(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(clip_path)],
        capture_output=True, text=True,
    )
    try:
        src_dur = float(probe.stdout.strip())
    except ValueError:
        src_dur = duration
    speed = max(duration / src_dur, 1.0) if src_dur > 0 else 1.0
    fade_out_at = max(duration - 0.5, 0)
    vf = (
        f"scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT},setsar=1,fps=30,"
        f"setpts=PTS*{speed:.4f},"
        f"fade=in:st=0:d=0.5,fade=out:st={fade_out_at:.3f}:d=0.5,"
        f"format=yuv420p[v]"
    )
    cmd = [
        "ffmpeg", "-i", str(clip_path),
        "-filter_complex", vf, "-map", "[v]",
        "-t", str(duration), "-r", "30", "-an",
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        str(out_path), "-y", "-loglevel", "quiet",
    ]
    run_cmd(cmd)


def generate_broll(prompts: list, out_dir: Path) -> tuple[list[Path], list[list[Path]]]:
    """Generate one b-roll segment per prompt: Pexels clip -> FLUX image -> solid.

    Also generates up to 2 square overlay images per segment (best-effort),
    rendered by deAPI FLUX from the same prompt so they match the narration
    (Pexels photo fallback). Returns (segments, overlays) where overlays[i]
    is a list of overlay image paths (may be empty).

    Pexels segments are .mp4 video clips; FLUX/solid segments are .png images
    (Ken Burns animated during assembly).
    """
    from .pexels import get_pexels_key, clip_from_query, download_photo
    from .deapi import get_deapi_key, generate_image as generate_image_deapi

    use_pexels = bool(get_pexels_key())
    use_deapi = bool(get_deapi_key())
    if not use_pexels and not use_deapi:
        log(
            "No PEXELS_API_KEY or DEAPI_API_KEY set — using solid-color frames. "
            "Get a free Pexels key at https://www.pexels.com/api/"
        )
        return [_fallback_frame(i, out_dir) for i in range(len(prompts))], [[] for _ in prompts]

    if use_pexels:
        log(f"PEXELS_API_KEY found — using stock video clips for {len(prompts)} b-roll segments")
    if use_deapi:
        log("DEAPI_API_KEY found — FLUX image fallback when Pexels has no match")

    segments = []
    overlays = []
    used_photo_ids: set = set()
    used_clip_ids: set = set()
    for i, prompt in enumerate(prompts):
        # Square overlay images (best-effort — never block the segment):
        # deAPI FLUX renders them from the prompt so visuals match the script,
        # with a Pexels photo as fallback when FLUX is unavailable.
        seg_ovs = []
        for j in range(2):
            overlay = out_dir / f"overlay_{i}_{j}.png"
            if use_deapi:
                try:
                    log(f"Generating FLUX overlay image {i+1}.{j+1}...")
                    generate_image_deapi(prompt, overlay, 1080, 1080)
                    seg_ovs.append(overlay)
                    continue
                except Exception as de:
                    log(f"FLUX overlay {i+1}.{j+1} failed: {de} — trying Pexels photo")
            if use_pexels:
                try:
                    download_photo(prompt, overlay, used_ids=used_photo_ids)
                    seg_ovs.append(overlay)
                    continue
                except Exception as oe:
                    log(f"Pexels overlay photo {i+1}.{j+1} failed: {oe}")
            break
        overlays.append(seg_ovs)

        if use_pexels:
            try:
                clip = out_dir / f"broll_{i}.mp4"
                clip_from_query(prompt, clip, used_ids=used_clip_ids)
                segments.append(clip)
                continue
            except Exception as pe:
                log(f"Pexels clip {i+1} failed: {pe} — trying FLUX")

        if use_deapi:
            try:
                img = out_dir / f"broll_{i}.png"
                log(f"Generating FLUX image {i+1}/{len(prompts)}...")
                generate_image_deapi(prompt, img, VIDEO_WIDTH, VIDEO_HEIGHT)
                _crop_to_portrait(img)
                segments.append(img)
                continue
            except Exception as de:
                log(f"FLUX image {i+1} failed: {de} — using fallback")

        segments.append(_fallback_frame(i, out_dir))

    return segments, overlays


def animate_frame(img_path: Path, out_path: Path, duration: float, effect: str = "zoom_in"):
    """Ken Burns animation on a single frame."""
    fps = 30
    frames = int(duration * fps)
    w, h = VIDEO_WIDTH, VIDEO_HEIGHT

    if effect == "zoom_in":
        vf = (
            f"scale={int(w * 1.12)}:{int(h * 1.12)},"
            f"zoompan=z='1.12-0.12*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={w}x{h}:fps={fps}"
        )
    elif effect == "pan_right":
        vf = (
            f"scale={int(w * 1.15)}:{int(h * 1.15)},"
            f"zoompan=z=1.15:x='0.15*iw*on/{frames}':y='ih*0.075'"
            f":d={frames}:s={w}x{h}:fps={fps}"
        )
    else:  # zoom_out
        vf = (
            f"scale={int(w * 1.12)}:{int(h * 1.12)},"
            f"zoompan=z='1.0+0.12*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
            f":d={frames}:s={w}x{h}:fps={fps}"
        )

    run_cmd([
        "ffmpeg", "-loop", "1", "-i", str(img_path),
        "-vf", vf, "-t", str(duration), "-r", str(fps),
        "-pix_fmt", "yuv420p", str(out_path), "-y", "-loglevel", "quiet",
    ])
