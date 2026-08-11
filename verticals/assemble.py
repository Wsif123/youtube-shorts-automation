"""ffmpeg video assembly — frames + voiceover + music + captions."""

from pathlib import Path

from .broll import animate_frame, gemini_clip_segment, gemini_segment
from .config import MEDIA_DIR, VIDEO_WIDTH, VIDEO_HEIGHT, run_cmd
from .log import log


OVERLAY_SIZE = 900          # square image size — covers the upper screen area
OVERLAY_PAD = 12            # white border around the square
OVERLAY_CANVAS = OVERLAY_SIZE + 2 * OVERLAY_PAD
OVERLAY_Y_TOP = 260         # square starts this far below the top edge
OVERLAY_ANIM = 0.35         # entrance/exit animation seconds
OVERLAY_EFFECTS = ["roll_right", "roll_left", "pop_down", "pop_up"]


def _smoothstep(x: str) -> str:
    return f"({x}*{x}*(3-2*{x}))"


def _overlay_pos(effect: str, t0: float, t1: float) -> tuple[str, str]:
    """Return (x_expr, y_expr) animating an overlay visible in [t0, t1].

    Enter animation runs over [t0, t0+ANIM], exit over [t1-ANIM, t1].
    """
    cx = (VIDEO_WIDTH - OVERLAY_CANVAS) / 2
    cy = OVERLAY_Y_TOP + OVERLAY_CANVAS / 2
    e_in = _smoothstep(f"max(0,min((t-{t0})/{OVERLAY_ANIM},1))")
    e_out = _smoothstep(f"max(0,min((t-({t1}-{OVERLAY_ANIM}))/{OVERLAY_ANIM},1))")
    cx_s, cy_s = f"{cx:g}", f"{cy:g}"

    if effect == "roll_right":  # slides in from right, rolls out to the left
        x = f"{cx_s}+{(VIDEO_WIDTH - cx):g}*(1-{e_in})-{(cx + OVERLAY_CANVAS):g}*{e_out}"
        return x, cy_s
    if effect == "roll_left":   # slides in from left, rolls out to the right
        x = f"{cx_s}-{(cx + OVERLAY_CANVAS):g}*(1-{e_in})+{(VIDEO_WIDTH - cx):g}*{e_out}"
        return x, cy_s
    if effect == "pop_down":    # drops in from the top, pops back up
        y = f"{cy_s}-{(cy + OVERLAY_CANVAS):g}*(1-{e_in})-{(cy + OVERLAY_CANVAS):g}*{e_out}"
        return cx_s, y
    # pop_up: rises in from the bottom, drops back down
    y = f"{cy_s}+{(VIDEO_HEIGHT - cy):g}*(1-{e_in})+{(VIDEO_HEIGHT - cy):g}*{e_out}"
    return cx_s, y


def _clip_segment(clip: Path, out_path: Path, duration: float, overlays: list[Path] | None = None) -> None:
    """Turn a stock clip into a full-length 1080x1920 segment.

    Loops the clip (-stream_loop -1) so short stock footage fills its full
    slot, scales to cover 9:16, and normalises to 30 fps h264. Overlay images
    are scaled to 680x680 squares (white-bordered), shown one at a time in
    sequence with slide/pop entrance + exit animations and a slow zoom.
    """
    visible = [o for o in (overlays or []) if o and Path(o).exists()]
    cmd = ["ffmpeg", "-stream_loop", "-1", "-i", str(clip)]
    base_vf = (
        f"scale={VIDEO_WIDTH}:{VIDEO_HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={VIDEO_WIDTH}:{VIDEO_HEIGHT},fps=30"
    )

    if visible:
        for o in visible:
            cmd += ["-loop", "1", "-i", str(o)]

        parts = [f"{base_vf}[bg]"]
        for idx in range(len(visible)):
            parts.append(
                f"[{idx+1}:v]scale={OVERLAY_SIZE}:{OVERLAY_SIZE}:"
                f"force_original_aspect_ratio=increase,"
                f"crop={OVERLAY_SIZE}:{OVERLAY_SIZE},"
                f"pad={OVERLAY_CANVAS}:{OVERLAY_CANVAS}:{OVERLAY_PAD}:{OVERLAY_PAD}:color=white,"
                f"zoompan=z='min(zoom+0.0006,1.10)':d=1:"
                f"x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':"
                f"s={OVERLAY_CANVAS}x{OVERLAY_CANVAS}:fps=30[ov{idx}]"
            )

        win = duration / len(visible)
        cur = "bg"
        for idx in range(len(visible)):
            t0 = idx * win
            t1 = (idx + 1) * win if idx < len(visible) - 1 else duration
            x, y = _overlay_pos(OVERLAY_EFFECTS[idx % len(OVERLAY_EFFECTS)], t0, t1)
            nxt = f"s{idx}"
            parts.append(
                f"[{cur}][ov{idx}]overlay=x='{x}':y='{y}':"
                f"enable='between(t,{t0:.3f},{t1:.3f})'[{nxt}]"
            )
            cur = nxt

        cmd += ["-filter_complex", ";".join(parts), "-map", f"[{cur}]"]
    else:
        cmd += ["-vf", base_vf]

    cmd += [
        "-t", str(duration),
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        str(out_path), "-y", "-loglevel", "quiet",
    ]
    run_cmd(cmd)


def _ffmpeg_has_libass() -> bool:
    """Check whether this ffmpeg build ships the `ass` filter (libass).

    Some builds (e.g. minimal/static ones) omit libass; burning captions in
    would fail with `No such filter: 'ass'`, so we skip burn-in instead.
    """
    try:
        r = run_cmd(["ffmpeg", "-hide_banner", "-filters"], capture=True)
        return any(line.split()[1:2] == ["ass"] for line in r.stdout.splitlines())
    except Exception:
        return False


def get_audio_duration(path: Path) -> float:
    """Get duration of an audio file in seconds."""
    r = run_cmd(
        ["ffprobe", "-v", "quiet", "-show_entries", "format=duration",
         "-of", "csv=p=0", str(path)],
        capture=True,
    )
    return float(r.stdout.strip())


def assemble_video(
    frames: list[Path],
    voiceover: Path,
    out_dir: Path,
    job_id: str,
    lang: str = "en",
    ass_path: str | None = None,
    music_path: str | None = None,
    duck_filter: str | None = None,
    overlays: list[list[Path]] | None = None,
    contain_top: bool = False,
    background_clips: list[Path | None] | None = None,
    gemini_clips: list[Path] | None = None,
) -> Path:
    """Assemble final video from frames, voiceover, captions, and music.

    contain_top=True renders still frames with the image's bottom edge on
    the canvas middle line (y=960), over a full-screen background clip
    (background_clips[i]) when available; captions render in the lower band.

    gemini_clips is a list of Gemini-generated video clips (one per script
    section); each plays full-screen, muted, with boundary fades, and the
    captions render over the lower band.
    """
    log("Assembling video...")
    duration = get_audio_duration(voiceover)
    per_frame = duration / len(frames)
    effects = ["zoom_in", "pan_right", "zoom_out"]

    # Animate each frame with Ken Burns effect (or trim stock clips)
    animated = []
    for i, frame in enumerate(frames):
        anim = out_dir / f"anim_{i}.mp4"
        ovs = overlays[i] if overlays and i < len(overlays) else []
        if gemini_clips:
            gemini_clip_segment(frame, anim, per_frame + 0.1)
        elif frame.suffix.lower() in (".mp4", ".mov", ".webm", ".mkv"):
            _clip_segment(frame, anim, per_frame + 0.1, overlays=ovs)
        elif contain_top:
            bg = background_clips[i] if background_clips and i < len(background_clips) else None
            gemini_segment(frame, bg, anim, per_frame + 0.1)
        else:
            animate_frame(frame, anim, per_frame + 0.1, effects[i % len(effects)])
        animated.append(anim)

    # Concat animated segments (escape single quotes for ffmpeg concat demuxer)
    concat_file = out_dir / "concat.txt"
    def _esc(p):
        return str(p).replace("'", "'\\''" )
    concat_file.write_text("\n".join(f"file '{_esc(p)}'" for p in animated))

    merged_video = out_dir / "merged_video.mp4"
    run_cmd([
        "ffmpeg", "-f", "concat", "-safe", "0", "-i", str(concat_file),
        "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
        str(merged_video), "-y", "-loglevel", "quiet",
    ])

    # Build the final ffmpeg command with optional captions + music
    out_path = MEDIA_DIR / f"verticals_{job_id}_{lang}.mp4"

    # Determine video filter (captions via ASS)
    vf_parts = []
    if ass_path and Path(ass_path).exists():
        if _ffmpeg_has_libass():
            # ffmpeg's filter parser mangles Windows drive-colon paths
            # (C\:/... splits at the colon); run with cwd=out_dir and a
            # relative filename instead.
            vf_parts.append(f"ass={Path(ass_path).name}")
        else:
            log(
                "WARNING: this ffmpeg build has no libass — captions will NOT "
                "be burned in. The SRT is still uploaded to YouTube. Install "
                "an ffmpeg with libass (brew/apt builds include it) for "
                "burned-in captions."
            )
    vf = ",".join(vf_parts) if vf_parts else None

    if music_path and Path(music_path).exists():
        # Three inputs: video, voiceover, music
        cmd = ["ffmpeg", "-i", str(merged_video), "-i", str(voiceover)]
        # Loop music to match video duration, apply ducking
        music_filter = f"[2:a]aloop=loop=-1:size=2e+09,atrim=0:{duration}"
        if duck_filter:
            music_filter += f",{duck_filter}"
        music_filter += "[music]"

        # Mix voiceover + ducked music
        audio_filter = f"{music_filter};[1:a][music]amix=inputs=2:duration=first:dropout_transition=2[aout]"

        cmd += [
            "-stream_loop", "-1", "-i", str(music_path),
            "-filter_complex", audio_filter,
        ]

        if vf:
            cmd += ["-vf", vf]

        cmd += [
            "-map", "0:v", "-map", "[aout]",
            "-c:v", "libx264", "-preset", "fast", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest",
            str(out_path), "-y", "-loglevel", "quiet",
        ]
    else:
        # Two inputs: video + voiceover (no music)
        cmd = ["ffmpeg", "-i", str(merged_video), "-i", str(voiceover)]

        if vf:
            cmd += ["-vf", vf]

        cmd += [
            "-c:v", "libx264" if vf else "copy",
            "-c:a", "aac", "-shortest",
            str(out_path), "-y", "-loglevel", "quiet",
        ]

    run_cmd(cmd, cwd=out_dir)
    log(f"Video assembled: {out_path}")
    return out_path
