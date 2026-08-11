# YouTube Shorts Automation Pipeline

> **End-to-end automated YouTube Shorts factory: topic in, published Short out — at $0 runtime cost.**

A fully automated pipeline that researches trending topics, writes niche-tuned scripts, generates cinematic visuals, produces voiceover + captions, assembles the final video with ffmpeg, and publishes it to YouTube — completely hands-free, with resumable stages and a 15-niche content intelligence system.

```
$ python -m verticals run --topic "OpenAI price war" --niche tech

  Researching topic...        done (12 sources)
  Writing script (tech)...    done
  Generating 6 video clips... done (Gemini)
  Voiceover (Edge TTS)...     done
  Captions (Whisper)...       done
  Assembling 1080x1920...     done
  Uploading to YouTube...     done -> https://youtu.be/9-Shdv0R_n4
```

## Highlights

- **$0 runtime** — scripts and visuals use the free tiers of Claude and Gemini through the browser, not paid APIs. No API spend for the core loop.
- **AI-generated video b-roll** — drives Gemini's video generation in the browser (portrait 9:16 clips), with stock-video (Pexels) and AI-image fallbacks.
- **One command, full pipeline** — `run` chains research → script → visuals → voiceover → captions → assembly → upload.
- **Niche intelligence** — 15 YAML niche profiles (tech, finance, fitness, true_crime, ...) shape script tone, hook patterns, visual style, caption styling, music mood, and thumbnail strategy at every stage.
- **Resumable stages** — each stage's output is persisted; a crash or manual tweak never restarts the pipeline.
- **Multi-provider everything** — LLMs (Claude, Gemini, GPT, Ollama, MiniMax), TTS (Edge, ElevenLabs, MiniMax, 60db), visuals (Gemini, Pexels, deAPI FLUX).
- **YouTube integration** — official YouTube Data API: video + captions (SRT) + AI thumbnail, privacy configurable per draft.

## How It Works

```
┌───────────────────────────────────────────────────────────────────┐
│                         NICHE PROFILE                             │
│   YAML config that shapes every stage — 15 built in, BYO too      │
└─────────────┬─────────────────────────────────────────────────────┘
              ▼
┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐  ┌──────────┐
│ RESEARCH │→ │  SCRIPT  │→ │  VISUALS │→ │  VOICE   │→ │ CAPTIONS │→ │ ASSEMBLE │→ UPLOAD
│          │  │          │  │          │  │          │  │          │  │          │
│ web +    │  │ Claude   │  │ Gemini   │  │ Edge TTS │  │ Whisper  │  │ ffmpeg   │  YouTube
│ RSS +    │  │ (free    │  │ video    │  │ (free,   │  │ word-    │  │ 1080x1920│  Data API
│ Reddit + │  │ browser) │  │ clips    │  │ 300+     │  │ level    │  │ + burned │  (video +
│ trends   │  │ with     │  │ 9:16     │  │ voices)  │  │ captions │  │ captions │  captions
│          │  │ niche    │  │ + Pexels │  │          │  │ ASS+SRT  │  │ + music  │  + thumb)
│          │  │ persona  │  │ fallback │  │          │  │          │  │ ducking  │
└──────────┘  └──────────┘  └──────────┘  └──────────┘  └──────────┘  └──────────┘
```

**Stage by stage:**

1. **Research** — pulls live facts from web search, RSS, Reddit, and Google Trends; every claim in the final script traces back to this data (the anti-hallucination gate).
2. **Script** — an LLM writes a 60–90 second hook-driven voiceover script from the niche profile's tone, pacing, and hook templates, plus b-roll prompts and YouTube metadata.
3. **Visuals** — drives Gemini's **video clip generation** in the user's browser (portrait 9:16, ~10s per script section), grabs the finished clips, and falls back to Pexels stock video or AI images.
4. **Voice** — text-to-speech via Edge TTS (free, cross-platform) with per-niche voice presets; premium providers optional.
5. **Captions** — Whisper generates word-level timestamps; produces ASS for burned-in styled captions and SRT for YouTube closed captions.
6. **Assemble** — ffmpeg merges clips (muted, with boundary fades), voiceover, burned-in captions, and mood-matched music with automatic voice ducking.
7. **Upload** — publishes to YouTube with title, description, tags, captions, and AI thumbnail — public by default, override per draft.

### The $0 trick: browser-as-provider

The pipeline uses an open-source browser bridge (`opencli`) to drive the **user's own logged-in Chrome** — so Claude and Gemini's free tiers become first-class providers. This keeps the core loop at $0 while remaining fully swappable for API keys when you want higher volume.

## Quickstart

```bash
git clone https://github.com/wsif123/youtube-shorts-automation.git
cd youtube-shorts-automation
pip install -r requirements.txt

python -m verticals run --topic "your topic" --niche tech
```

YouTube upload needs a one-time OAuth setup:

```bash
python scripts/setup_youtube_oauth.py   # needs a Google Cloud client_secret.json
```

## CLI Commands

```bash
# Full pipeline: topic -> published Short
python -m verticals run --topic "headline" --niche tech

# Individual stages
python -m verticals draft   --topic "headline" --niche tech
python -m verticals produce --draft <path> --lang en --broll clips
python -m verticals upload  --draft <path> --lang en

# Trending topic discovery for a niche
python -m verticals topics --niche tech --limit 20
```

### Useful flags

| Flag | Purpose |
|------|---------|
| `--niche NAME` | Niche profile: tech, gaming, finance, fitness, ... (default: general) |
| `--broll SOURCE` | `clips` (Gemini video clips, default) · `gemini` (images) · `pexels` (stock) |
| `--provider NAME` | LLM: claude, gemini, openai, ollama, minimax |
| `--voice NAME` | TTS: edge, elevenlabs, minimax, 60db, say |
| `--lang CODE` | en, hi, es, pt, de, fr, ja, ko |
| `--dry-run` | Draft only, skip produce + upload |
| `--force` | Redo all stages even if completed |

## Niche Intelligence

A niche profile is a YAML file that encodes *how to make content for one audience* — no prompt engineering needed:

```yaml
# niches/tech.yaml (abridged)
script:
  tone: "informed, slightly opinionated, conversational"
  hooks:
    - pattern: "contrarian_take"
      template: "Everyone is celebrating {topic}. Here's why that's a problem."
    - pattern: "breaking_news"
      template: "This just happened and nobody is talking about it."

voice:
  pace: "slightly fast, ~160 wpm"
  energy: "confident, authoritative but not robotic"
  suggested_voices:
    edge_tts:
      en: "en-GB-RyanNeural"

captions:
  highlight_color: "#00FF88"
  position: "lower_third"

music:
  mood: "ambient electronic, subtle energy, no lyrics"
```

Build your own by dropping a YAML in `niches/` and passing `--niche your_name`.

## Configuration

All keys live in `~/.verticals/config.json` (0600 permissions) or environment variables:

| Variable | Used By |
|----------|---------|
| `ANTHROPIC_API_KEY` | Claude script generation |
| `GEMINI_API_KEY` | Gemini visuals/LLM (API fallback) |
| `OPENAI_API_KEY` | GPT script generation |
| `ELEVENLABS_API_KEY` | Premium voiceover |
| `MINIMAX_API_KEY` | MiniMax LLM + TTS |
| `SIXTYDB_API_KEY` | 60db voiceover |
| `PEXELS_API_KEY` | Stock video fallback b-roll |
| `CHROME_PROFILE` | Chrome profile used for browser-driven generation |

## Project Structure

```
├── verticals/
│   ├── __main__.py        # CLI entry point
│   ├── browser.py         # opencli bridge -> logged-in Chrome (free Claude/Gemini)
│   ├── config.py          # Keys, paths, setup wizard
│   ├── research.py        # Web/RSS/Reddit/Trends research gate
│   ├── draft.py           # Niche-tuned script + metadata generation
│   ├── gemini_broll.py    # Gemini image generation + Pexels background clips
│   ├── broll.py           # Clip assembly: Ken Burns, image overlays, clip segments
│   ├── tts.py             # Edge / ElevenLabs / MiniMax / 60db voiceover
│   ├── captions.py        # Whisper -> ASS + SRT
│   ├── music.py           # Track selection + voice ducking
│   ├── assemble.py        # ffmpeg final assembly (1080x1920 + captions)
│   ├── thumbnail.py       # Thumbnail generation + title overlay
│   ├── upload.py          # YouTube Data API upload (video + captions + thumb)
│   ├── state.py           # Resumable pipeline state
│   └── topics/            # Multi-source trending topic engine
├── niches/                # 15 built-in niche profiles (YAML)
├── scripts/               # setup_youtube_oauth.py
├── tests/                 # pytest suite
└── references/            # setup + troubleshooting docs
```

## Security

- Credentials stored with 0600 permissions via atomic `os.open()`; never committed
- API keys sent via headers only, never URL parameters
- YouTube uploads respect per-draft privacy (default: public after review)
- Research snippets truncated and boundary-marked to resist prompt injection
- Niche profiles parsed with `safe_load` (no code execution)

## Testing

```bash
pip install -e ".[dev]"
python -m pytest tests/ -q
```

## License

MIT
