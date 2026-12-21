# English Hub — Roadmap & Architecture Decisions

## Phase 1: Core Upgrade (v3.1)

Delivered in this release, designed specifically to stay light and reliable on a **Raspberry Pi (ARM64, 8-thread `waitress`, microSD)**:

### What's included
1. **Zero-Setup Local Vocab & Starter Decks**
   - Users can study vocab immediately on their local Anki collection (`data/users/<id>/anki/collection.anki2`) without needing an AnkiWeb account first.
   - AnkiWeb sync remains optional for users who also use Anki Desktop / AnkiDroid / AnkiMobile.
   - Explicit `Upload local collection to AnkiWeb` action added for users who start locally and connect a fresh AnkiWeb account later. Never auto-uploads during normal sync.
   - 4 built-in Starter Decks (30–35 cards each) with IPA, Vietnamese + English meanings, example sentences, usage/stress notes, and a gentle default cap of **10 new cards/day**:
     - Core Daily Spoken English
     - IELTS Speaking Collocations (Band 6.5–7.5)
     - Essential Phrasal Verbs & Spoken Chunks
     - Pronunciation Traps for Vietnamese
   - 1-tap `Quick-Add to Anki` directly from Shadowing Studio word popovers into the `From Shadowing` deck, capturing the active sentence as context.
2. **In-App Shadowing Studio (`/shadowing`)**
   - Embedded **YouTube IFrame Player** (video streams directly from YouTube to the browser — zero Pi bandwidth/storage cost).
   - Lightweight YouTube subtitle extraction via `youtube-transcript-api` (handles JSON3 word-level timings, SRT/VTT, plain text fallback, and bilingual EN–VI alignment) with shared SQLite caching (`yt_subtitle_cache`) and user-scoped clip storage (`shadowing_clips`).
   - Smart sentence merger handling both punctuated manual captions and unpunctuated auto-captions (splitting on natural pause gaps and length caps).
   - Fallback paste/upload form for `.srt`, `.vtt`, `.json3`, or plain text when a video has no captions or YouTube blocks fetching.
   - Curated Library: 8 verified TED talks + 3 built-in offline TTS Practice Drills (zero network required).
   - Sentence-by-sentence focus view with word-level karaoke highlighting, clickable word dictionary popover (`dict_cache`), VI subtitle toggle, Blind listening toggle, speed selector (`0.7×`–`1.15×`), Loop 1 Sentence, and Echo Pause (auto-pause after each sentence).
   - 100% client-side `MediaRecorder` recording & `Compare (Native → Mine)` playback (stops mic tracks immediately, never writes audio to the Pi's SD card).
   - Auto-counts reps and pre-fills the session log form (`POST /api/sessions`). Existing manual log, edit, back-dating, and delete history remain untouched.

### Raspberry Pi Trade-offs & Decisions
| Area | Decision | Why / Trade-off |
|---|---|---|
| Starter deck audio | Anki `{{tts en_US:...}}` tags instead of bundled `.mp3` files | Saves tens of thousands of duplicated files on microSD and keeps AnkiWeb sync fast (~200 KB/user vs. tens of MB). Uses device TTS voices. |
| YouTube subtitle fetching | `youtube-transcript-api` (pure Python, <1 MB) + SQLite cache | Avoids `yt-dlp` (~35 MB, 3–5 s ARM startup blocking waitress workers). Trade-off: occasional YouTube IP throttling handled gracefully via manual SRT/VTT/text paste fallback. |
| YouTube embed policy | `Referrer-Policy: strict-origin-when-cross-origin` | Prevents YouTube IFrame Error 153 while still stripping paths so `/join/<token>` and `/anki-media/<key>/` never leak. |
| Voice recording | Browser-only `MediaRecorder` Blobs (per-sentence) | Zero SD card wear, zero upload bandwidth, preserves privacy guarantee. Recordings clear on reload. |
| iOS PWA mic + audio | Echo mode pauses video before starting mic | Prevents iOS Safari/PWA audio ducking and distortion when speaker + mic are open simultaneously. |
| Local Anki vs. AnkiWeb | Warn users before adding Starter Decks if they already use AnkiWeb | Anki cannot merge two independent collections; users with existing AnkiWeb decks should sign in & sync first. |

---

## Phase 2–3 Todo List (Deferred)

- [ ] **AI Pronunciation Assessment & Prosody/Linking Markup**
  - Add optional `GEMINI_API_KEY` (multimodal audio coaching in Vietnamese: ending sounds `-s/-ed/-t`, linking, stress, intonation).
  - Optional `AZURE_SPEECH_KEY` integration for `0–100` phoneme/IPA scores, using client-side `AudioContext` 16 kHz PCM WAV encoding so the Pi needs **no `ffmpeg`**.
  - On-demand linking/stress/intonation markup overlay on tricky sentences (e.g., `pick‿it‿up`, stressed words, `↗/↘` arrows).
- [ ] **AI Sentence Practice Tutor on `/practice`**
  - Implement the 4 placeholder modes on `/practice`:
    - *Correct my sentence* (correction + short reason + natural band-7 rewrite).
    - *Reflex drill* (IELTS Part 1–3 timed Q&A with feedback).
    - *Use today's words* (auto-pull 3–5 words reviewed today in Anki, check user sentences, auto-save corrections into the daily note).
    - *Mistake log* (recurring grammar/article/preposition errors tracked over time).
- [ ] **Custom Text / Article Reader Mode**
  - Paste articles, blog posts, or IELTS Reading passages and generate audio + exact `WordBoundary` timestamps using `edge-tts` with a bounded 100 MB LRU cache on disk.
  - Add PWA `share_target` in `web/manifest.webmanifest` and a 1-click desktop bookmarklet (lighter maintenance than a Chrome Extension).
- [ ] **Dictation Mode (Fill-in-the-blank / Type What You Hear)**
  - Reuse the merged sentence segments already stored in Shadowing Studio to add a listening-first dictation / cloze step before shadowing.
- [ ] **Privacy-First Friends Features**
  - *Shared Clips ("Friends' Picks")*: allow users to nominate a cached clip into a shared group shelf without exposing personal notes or history.
  - *Opt-in Friends' Streaks card*: show participating friends' streak counts & today's badge on `/today`, plus a 1/day cheer/nudge via existing `hub/notify.py` channels (Telegram / Web Push).
- [ ] **1-Click Smart Card Auto-Fill on `Vocab → Add`**
  - Auto-populate IPA, concise Vietnamese meaning, collocation, and example sentence when adding custom words manually.
