"""In-App Shadowing Studio: subtitle parsing, sentence merging, YouTube caching, clip CRUD, dictionary.

Design goals for Raspberry Pi:
- Lightweight YouTube extraction via `youtube-transcript-api` (no heavy `yt-dlp` binary).
- Shared SQLite cache (`yt_subtitle_cache`) so repeat opens or friends studying the same
  talk cost 0 external requests and <5ms.
- Strict user-level tenant isolation on `shadowing_clips` (every query scoped by user_id).
- Graceful manual fallback for SRT / VTT / JSON3 / plain text when YouTube captions fail.
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request

from . import titles

MAX_SEGMENTS = 600
MAX_RAW_SUBS = 2 * 1024 * 1024  # 2 MB cap
SENTENCE_END_RE = re.compile(r'[.!?]["\')\]]*$')
ABBREV_RE = re.compile(r'\b(?:Mr|Mrs|Ms|Dr|Prof|St|Jr|Sr|vs|etc|e\.g|i\.e|U\.S|U\.K|No)\.$', re.IGNORECASE)
TAG_RE = re.compile(r"<[^>]+>")
NOISE_RE = re.compile(r"\[(?:music|applause|laughter|cheering|singing|inaudible|silence)\]|♪+", re.IGNORECASE)
YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{11}$")
WORD_RE = re.compile(r"^[A-Za-z][A-Za-z' -]{0,48}$")
TIME_LINE_RE = re.compile(
    r"(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(\d{1,2}:)?(\d{2}):(\d{2})[.,](\d{3})"
)


class StudioError(Exception):
    """Error safe to return to the client."""


def extract_youtube_id(raw):
    """Extract an 11-char YouTube video ID from any YouTube URL or raw ID, else ''."""
    text = (raw or "").strip()
    if not text:
        return ""
    if YT_ID_RE.fullmatch(text):
        return text
    try:
        parts = urllib.parse.urlparse(text)
    except Exception:
        return ""
    host = (parts.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host in ("m.youtube.com", "music.youtube.com"):
        host = "youtube.com"
    if host == "youtu.be":
        vid = parts.path.strip("/").split("/")[0]
        return vid if YT_ID_RE.fullmatch(vid) else ""
    if host in ("youtube.com", "youtube-nocookie.com"):
        if parts.path == "/watch":
            qs = urllib.parse.parse_qs(parts.query)
            vid = (qs.get("v") or [""])[0]
            return vid if YT_ID_RE.fullmatch(vid) else ""
        m = re.match(r"^/(?:embed|shorts|live|v)/([A-Za-z0-9_-]{11})(?:[/?#]|$)", parts.path)
        if m:
            return m.group(1)
    return ""


def _clean_text(text):
    text = TAG_RE.sub("", text or "")
    text = NOISE_RE.sub(" ", text)
    text = text.replace("\u200b", "").replace("\ufeff", "")
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _parse_ts(hours, mins, secs, ms):
    h = int((hours or "0:").rstrip(":"))
    return h * 3600 + int(mins) * 60 + int(secs) + int(ms) / 1000.0


def _distribute_words(text, start, end):
    """Build character-weighted word timings across [start, end] for karaoke highlight."""
    tokens = text.split()
    if not tokens:
        return []
    if start is None or end is None or end <= start:
        return [{"w": tok, "t": start, "d": 0.0} for tok in tokens]
    dur = max(0.2, end - start)
    weights = [max(1, len(tok)) for tok in tokens]
    total_w = float(sum(weights))
    cursor = float(start)
    out = []
    for tok, w in zip(tokens, weights):
        wd = dur * (w / total_w)
        out.append({"w": tok, "t": round(cursor, 3), "d": round(wd, 3)})
        cursor += wd
    return out


def parse_json3(raw_text):
    """Parse YouTube JSON3 caption payload, preserving exact word-level tOffsetMs."""
    data = json.loads(raw_text)
    events = data.get("events") if isinstance(data, dict) else None
    if not isinstance(events, list):
        raise ValueError("Invalid JSON3 format: missing 'events' list")
    cues = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        segs = ev.get("segs")
        if not segs:
            continue
        base_ms = float(ev.get("tStartMs") or 0)
        dur_ms = float(ev.get("dDurationMs") or 0)
        start = base_ms / 1000.0
        end = (base_ms + max(dur_ms, 0)) / 1000.0 if dur_ms > 0 else None
        words = []
        raw_parts = []
        for seg in segs:
            if not isinstance(seg, dict):
                continue
            chunk = (seg.get("utf8") or "").replace("\n", " ")
            if not chunk.strip():
                continue
            cleaned_chunk = _clean_text(chunk)
            if not cleaned_chunk:
                continue
            raw_parts.append(cleaned_chunk)
            offset_ms = float(seg.get("tOffsetMs") or 0)
            toks = cleaned_chunk.split()
            t0 = (base_ms + offset_ms) / 1000.0
            for idx, tok in enumerate(toks):
                words.append({"w": tok, "t": round(t0 + idx * 0.08, 3), "d": None})
        text = " ".join(raw_parts).strip()
        if not text:
            continue
        if end is None or end <= start:
            end = round(start + max(1.0, len(text.split()) * 0.38), 3)
        cues.append({"start": round(start, 3), "end": round(end, 3), "text": text, "words": words})
    return cues


def parse_srt_or_vtt(raw_text):
    """Parse SRT or WebVTT cues into [{start, end, text, words}]."""
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n").lstrip("\ufeff")
    blocks = re.split(r"\n{2,}", text)
    cues = []
    for block in blocks:
        lines = [ln.strip() for ln in block.split("\n") if ln.strip()]
        if not lines:
            continue
        if lines[0].upper().startswith("WEBVTT") or lines[0].upper().startswith("NOTE"):
            continue
        ts_idx = None
        m = None
        for i, ln in enumerate(lines):
            mm = TIME_LINE_RE.search(ln)
            if mm:
                ts_idx = i
                m = mm
                break
        if ts_idx is None:
            continue
        start = _parse_ts(m.group(1), m.group(2), m.group(3), m.group(4))
        end = _parse_ts(m.group(5), m.group(6), m.group(7), m.group(8))
        if end < start:
            end = start + 1.0
        body = _clean_text(" ".join(lines[ts_idx + 1:]))
        if not body:
            continue
        # Deduplicate progressive rolling captions (common in auto-generated VTT)
        if cues and body == cues[-1]["text"] and abs(start - cues[-1]["end"]) < 0.2:
            cues[-1]["end"] = round(end, 3)
            continue
        cues.append({"start": round(start, 3), "end": round(end, 3), "text": body, "words": []})
    return cues


def parse_plain_text(raw_text):
    """Split raw article/transcript text into sentence cues with no timestamps."""
    text = (raw_text or "").replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"\n+", " ", text)
    text = _clean_text(text)
    if not text:
        return []
    parts = re.split(r'(?<=[.!?])\s+', text)
    cues = []
    for p in parts:
        p = p.strip()
        if not p:
            continue
        cues.append({"start": None, "end": None, "text": p, "words": []})
    return cues


def parse_subtitles(raw_text, fmt="auto"):
    """Auto-detect and parse JSON3, VTT, SRT, or plain text into cue dicts."""
    raw = (raw_text or "").strip()
    if not raw:
        return []
    if len(raw) > MAX_RAW_SUBS:
        raise ValueError("Subtitle payload too large (max 2 MB).")
    f = (fmt or "auto").lower()
    if f == "json3" or (f == "auto" and raw.startswith("{") and '"events"' in raw[:5000]):
        try:
            return parse_json3(raw)
        except Exception as e:
            if f == "json3":
                raise ValueError(f"Could not parse JSON3 subtitles: {e}") from e
    if f in ("srt", "vtt") or (f == "auto" and ("WEBVTT" in raw[:100].upper() or TIME_LINE_RE.search(raw[:2000]))):
        cues = parse_srt_or_vtt(raw)
        if cues or f in ("srt", "vtt"):
            return cues
    return parse_plain_text(raw)


def _ends_sentence(text):
    t = text.strip()
    if not SENTENCE_END_RE.search(t):
        return False
    return not ABBREV_RE.search(t)


def _fill_word_durations(words, seg_start, seg_end):
    if not words:
        return []
    out = []
    for i, w in enumerate(words):
        t = w.get("t")
        if t is None:
            out.append({"w": w["w"], "t": None, "d": None})
            continue
        if w.get("d") is not None:
            out.append({"w": w["w"], "t": round(float(t), 3), "d": round(float(w["d"]), 3)})
            continue
        if i + 1 < len(words) and words[i + 1].get("t") is not None:
            next_t = float(words[i + 1]["t"])
            d = max(0.05, min(1.5, next_t - float(t)))
        elif seg_end is not None:
            d = max(0.08, min(1.5, float(seg_end) - float(t)))
        else:
            d = 0.25
        out.append({"w": w["w"], "t": round(float(t), 3), "d": round(d, 3)})
    return out


def _align_vietnamese(segments, vi_cues):
    """Attach Vietnamese translation cues to each English sentence by maximum time overlap."""
    if not vi_cues:
        return False
    has_any = False
    for seg in segments:
        s0, s1 = seg["start"], seg["end"]
        if s0 is None or s1 is None:
            continue
        best = []
        for vc in vi_cues:
            v0, v1 = vc.get("start"), vc.get("end")
            if v0 is None or v1 is None:
                continue
            overlap = min(s1, v1) - max(s0, v0)
            if overlap > 0.05:
                mid_v = (v0 + v1) / 2.0
                if s0 - 0.15 <= mid_v <= s1 + 0.15 or overlap >= 0.4 * max(0.2, v1 - v0):
                    best.append(vc["text"])
        if best:
            seg["vi"] = " ".join(best).strip()
            has_any = True
    return has_any


def merge_into_sentences(raw_cues, vi_cues=None):
    """Merge fragmented subtitle cues into grammatical, shadowable sentences."""
    if not raw_cues:
        return [], False

    # Plain-text cues (no timestamps): keep each parsed sentence directly.
    if all(c.get("start") is None for c in raw_cues):
        segments = []
        for idx, cue in enumerate(raw_cues[:MAX_SEGMENTS]):
            txt = _clean_text(cue.get("text", ""))
            if not txt:
                continue
            segments.append({
                "index": idx,
                "start": None,
                "end": None,
                "text": txt,
                "vi": "",
                "words": _distribute_words(txt, None, None),
            })
        return segments, False

    segments = []
    acc_text = []
    acc_words = []
    acc_start = None
    acc_end = None

    def flush():
        nonlocal acc_text, acc_words, acc_start, acc_end
        if not acc_text:
            return
        text = " ".join(acc_text).strip()
        if not text:
            acc_text, acc_words, acc_start, acc_end = [], [], None, None
            return
        s0 = round(float(acc_start), 3) if acc_start is not None else None
        s1 = round(float(acc_end), 3) if acc_end is not None else None
        if s0 is not None and (s1 is None or s1 <= s0):
            s1 = round(s0 + max(1.0, len(text.split()) * 0.38), 3)
        if acc_words:
            words = _fill_word_durations(acc_words, s0, s1)
        else:
            words = _distribute_words(text, s0, s1)
        segments.append({
            "index": len(segments),
            "start": s0,
            "end": s1,
            "text": text,
            "vi": "",
            "words": words,
        })
        acc_text, acc_words, acc_start, acc_end = [], [], None, None

    # Detect human-punctuated caption tracks vs. unpunctuated auto-captions.
    non_empty_texts = [_clean_text(c.get("text", "")) for c in raw_cues]
    non_empty_texts = [t for t in non_empty_texts if t]
    punct_hits = sum(1 for t in non_empty_texts if _ends_sentence(t))
    punctuated = punct_hits >= max(2, int(len(non_empty_texts) * 0.12))
    gap_limit = 1.5 if punctuated else 0.75
    max_words = 45 if punctuated else 22
    max_dur = 25.0 if punctuated else 12.0

    for cue in raw_cues:
        txt = _clean_text(cue.get("text", ""))
        if not txt:
            continue
        c_start = cue.get("start")
        c_end = cue.get("end")
        if c_start is None:
            c_start = acc_end if acc_end is not None else 0.0
        if c_end is None or c_end < c_start:
            c_end = c_start + max(0.8, len(txt.split()) * 0.38)

        # If there's a natural pause gap or adding this cue exceeds our length cap, split cleanly.
        if acc_text and acc_end is not None:
            gap = float(c_start) - float(acc_end)
            acc_word_count = sum(len(t.split()) for t in acc_text)
            next_word_count = len(txt.split())
            acc_dur = float(acc_end) - float(acc_start or 0)
            if ((gap >= gap_limit and acc_word_count >= 5)
                    or acc_word_count >= max_words
                    or (acc_word_count >= 5 and acc_word_count + next_word_count > max_words)
                    or acc_dur >= max_dur):
                flush()

        if acc_start is None:
            acc_start = float(c_start)
        acc_end = max(float(acc_end), float(c_end)) if acc_end is not None else float(c_end)
        acc_text.append(txt)
        if cue.get("words"):
            acc_words.extend(cue["words"])

        if _ends_sentence(txt):
            flush()
        elif not punctuated and sum(len(t.split()) for t in acc_text) >= 24:
            flush()

        if len(segments) >= MAX_SEGMENTS:
            break

    if len(segments) < MAX_SEGMENTS:
        flush()

    # Clamp overlapping boundaries so adjacent segments never overlap in time.
    for i in range(len(segments) - 1):
        prev_seg, curr_seg = segments[i], segments[i + 1]
        if (prev_seg["start"] is not None and prev_seg["end"] is not None
                and curr_seg["start"] is not None and prev_seg["end"] > curr_seg["start"]
                and curr_seg["start"] > prev_seg["start"]):
            prev_seg["end"] = round(curr_seg["start"], 3)

    has_vi = _align_vietnamese(segments, vi_cues or [])
    return segments, has_vi


def _snippet_to_cue(item):
    """Convert youtube-transcript-api v1.x snippet OR v0.x dict into our cue dict."""
    if isinstance(item, dict):
        text = item.get("text", "")
        start = float(item.get("start", 0.0))
        dur = float(item.get("duration", 0.0))
    else:
        text = getattr(item, "text", "")
        start = float(getattr(item, "start", 0.0))
        dur = float(getattr(item, "duration", 0.0))
    text = _clean_text(text)
    if not text:
        return None
    end = round(start + max(0.25, dur), 3)
    return {"start": round(start, 3), "end": end, "text": text, "words": []}


def _list_yt_transcripts(video_id):
    """Support both youtube-transcript-api v1.x and legacy v0.6.x APIs."""
    from youtube_transcript_api import YouTubeTranscriptApi

    api = YouTubeTranscriptApi()
    if hasattr(api, "list"):
        return api.list(video_id)
    return YouTubeTranscriptApi.list_transcripts(video_id)


def _fetch_yt_raw_cues(video_id):
    """Fetch English cues (+ Vietnamese cues if available/translatable)."""
    tlist = _list_yt_transcripts(video_id)
    en_codes = ["en", "en-US", "en-GB", "en-CA", "en-AU"]
    en_transcript = None
    try:
        en_transcript = tlist.find_manually_created_transcript(en_codes)
    except Exception:
        try:
            en_transcript = tlist.find_generated_transcript(en_codes)
        except Exception:
            for tr in tlist:
                code = getattr(tr, "language_code", "") or ""
                if code.startswith("en"):
                    en_transcript = tr
                    break
    if en_transcript is None:
        raise StudioError("This YouTube video doesn't have English captions. You can paste SRT/VTT/text instead.")

    raw_en = en_transcript.fetch()
    en_cues = [c for c in (_snippet_to_cue(x) for x in raw_en) if c]

    vi_cues = []
    try:
        vi_transcript = tlist.find_transcript(["vi"])
        vi_cues = [c for c in (_snippet_to_cue(x) for x in vi_transcript.fetch()) if c]
    except Exception:
        try:
            if getattr(en_transcript, "is_translatable", False):
                vi_cues = [c for c in (_snippet_to_cue(x) for x in en_transcript.translate("vi").fetch()) if c]
        except Exception:
            vi_cues = []

    return en_cues, vi_cues


def get_cached_youtube_ids(conn):
    rows = conn.execute("SELECT youtube_id FROM yt_subtitle_cache").fetchall()
    return {r["youtube_id"] for r in rows}


def fetch_youtube_subtitles(conn, video_id, force_refresh=False):
    """Fetch YouTube English (+VI) captions with SQLite caching."""
    if not YT_ID_RE.fullmatch(video_id or ""):
        raise StudioError("Invalid YouTube video ID.")

    if not force_refresh:
        row = conn.execute(
            "SELECT title, segments_json, has_vi FROM yt_subtitle_cache WHERE youtube_id = ?",
            (video_id,),
        ).fetchone()
        if row:
            return {
                "youtubeId": video_id,
                "title": row["title"],
                "segments": json.loads(row["segments_json"]),
                "hasVi": bool(row["has_vi"]),
                "cached": True,
            }

    try:
        en_cues, vi_cues = _fetch_yt_raw_cues(video_id)
    except StudioError:
        raise
    except ImportError as e:
        raise StudioError("youtube-transcript-api is not installed on the server.") from e
    except Exception as e:
        raise StudioError(
            f"Couldn't fetch captions from YouTube ({e.__class__.__name__}). Paste SRT/VTT or text below instead."
        ) from e

    segments, has_vi = merge_into_sentences(en_cues, vi_cues)
    if not segments:
        raise StudioError("No usable English caption lines were found for this video.")

    title = ""
    try:
        title = titles.fetch_title(f"https://www.youtube.com/watch?v={video_id}")
    except Exception:
        title = ""

    seg_json = json.dumps(segments, ensure_ascii=False)
    with conn:
        conn.execute(
            "INSERT INTO yt_subtitle_cache (youtube_id, title, segments_json, has_vi, fetched_at)"
            " VALUES (?, ?, ?, ?, datetime('now'))"
            " ON CONFLICT(youtube_id) DO UPDATE SET title = excluded.title,"
            " segments_json = excluded.segments_json, has_vi = excluded.has_vi, fetched_at = datetime('now')",
            (video_id, title[:300], seg_json, 1 if has_vi else 0),
        )

    return {
        "youtubeId": video_id,
        "title": title,
        "segments": segments,
        "hasVi": has_vi,
        "cached": False,
    }


# ---- User-scoped Clip CRUD ----------------------------------------------------

def _row_to_clip(row, include_segments=True):
    segs = json.loads(row["segments_json"]) if include_segments else None
    out = {
        "id": row["id"],
        "sourceType": row["source_type"],
        "youtubeId": row["youtube_id"],
        "url": row["url"],
        "title": row["title"],
        "channel": row["channel"],
        "level": row["level"],
        "accent": row["accent"],
        "topic": row["topic"],
        "hasVi": bool(row["has_vi"]),
        "createdAt": row["created_at"],
    }
    if include_segments:
        out["segments"] = segs
        out["segmentCount"] = len(segs)
    else:
        out["segmentCount"] = int(row["segment_count"])
    return out


def list_clips(conn, user_id):
    rows = conn.execute(
        "SELECT id, source_type, youtube_id, url, title, channel, level, accent, topic, has_vi, created_at,"
        " json_array_length(segments_json) AS segment_count"
        " FROM shadowing_clips WHERE user_id = ? ORDER BY created_at DESC, id DESC",
        (user_id,),
    ).fetchall()
    return [_row_to_clip(r, include_segments=False) for r in rows]


def get_clip(conn, user_id, clip_id):
    row = conn.execute(
        "SELECT id, source_type, youtube_id, url, title, channel, level, accent, topic, segments_json, has_vi, created_at"
        " FROM shadowing_clips WHERE id = ? AND user_id = ?",
        (clip_id, user_id),
    ).fetchone()
    return _row_to_clip(row, include_segments=True) if row else None


def save_clip(conn, user_id, source_type, title, segments, url="", youtube_id="", channel="",
              level="Medium", accent="", topic="", has_vi=False):
    if source_type not in ("youtube", "custom"):
        raise ValueError("Invalid source type.")
    clean_title = (title or "").strip()[:300] or ("YouTube Clip" if source_type == "youtube" else "Custom Clip")
    clean_segments = list(segments or [])[:MAX_SEGMENTS]
    if not clean_segments:
        raise ValueError("Clip has no sentence segments.")
    seg_json = json.dumps(clean_segments, ensure_ascii=False)
    has_vi_int = 1 if has_vi or any((s.get("vi") or "").strip() for s in clean_segments) else 0

    with conn:
        if youtube_id:
            existing = conn.execute(
                "SELECT id FROM shadowing_clips WHERE user_id = ? AND youtube_id = ? LIMIT 1",
                (user_id, youtube_id),
            ).fetchone()
            if existing:
                conn.execute(
                    "UPDATE shadowing_clips SET title = ?, url = ?, segments_json = ?, has_vi = ?, level = ?,"
                    " accent = ?, topic = ? WHERE id = ? AND user_id = ?",
                    (clean_title, (url or "")[:1000], seg_json, has_vi_int, (level or "Medium")[:40],
                     (accent or "")[:20], (topic or "")[:60], existing["id"], user_id),
                )
                return get_clip(conn, user_id, existing["id"])
        cur = conn.execute(
            "INSERT INTO shadowing_clips"
            " (user_id, source_type, youtube_id, url, title, channel, level, accent, topic, segments_json, has_vi)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (user_id, source_type, (youtube_id or "")[:20], (url or "")[:1000], clean_title,
             (channel or "")[:120], (level or "Medium")[:40], (accent or "")[:20],
             (topic or "")[:60], seg_json, has_vi_int),
        )
        new_id = cur.lastrowid
    return get_clip(conn, user_id, new_id)


def update_clip(conn, user_id, clip_id, data):
    existing = get_clip(conn, user_id, clip_id)
    if not existing:
        return None
    title = str(data.get("title", existing["title"])).strip()[:300] or existing["title"]
    level = str(data.get("level", existing["level"])).strip()[:40] or existing["level"]
    segments = existing["segments"]
    if isinstance(data.get("segments"), list):
        cleaned = []
        for idx, seg in enumerate(data["segments"][:MAX_SEGMENTS]):
            if not isinstance(seg, dict):
                continue
            txt = str(seg.get("text") or "").strip()[:2000]
            if not txt:
                continue
            start = seg.get("start")
            end = seg.get("end")
            words = seg.get("words") if isinstance(seg.get("words"), list) else _distribute_words(txt, start, end)
            cleaned.append({
                "index": idx,
                "start": float(start) if start is not None else None,
                "end": float(end) if end is not None else None,
                "text": txt,
                "vi": str(seg.get("vi") or "").strip()[:2000],
                "words": words,
            })
        if cleaned:
            segments = cleaned
    has_vi = 1 if any((s.get("vi") or "").strip() for s in segments) else 0
    with conn:
        conn.execute(
            "UPDATE shadowing_clips SET title = ?, level = ?, segments_json = ?, has_vi = ?"
            " WHERE id = ? AND user_id = ?",
            (title, level, json.dumps(segments, ensure_ascii=False), has_vi, clip_id, user_id),
        )
    return get_clip(conn, user_id, clip_id)


def delete_clip(conn, user_id, clip_id):
    with conn:
        cur = conn.execute("DELETE FROM shadowing_clips WHERE id = ? AND user_id = ?", (clip_id, user_id))
    return cur.rowcount == 1


# ---- Cached Dictionary Lookup --------------------------------------------------

def lookup_dictionary(conn, word):
    """Look up an English word via Free Dictionary API with SQLite caching."""
    clean = re.sub(r"\s+", " ", (word or "").strip().strip(".,!?;:\"'()[]{}“”’"))
    if not clean or not WORD_RE.fullmatch(clean):
        raise ValueError("Please provide a valid English word or short phrase.")

    key = clean.lower()
    row = conn.execute("SELECT payload_json FROM dict_cache WHERE word = ?", (key,)).fetchone()
    if row:
        return json.loads(row["payload_json"])

    payload = {"word": clean, "ipa": "", "pos": "", "definition": "", "example": ""}
    api_url = "https://api.dictionaryapi.dev/api/v2/entries/en/" + urllib.parse.quote(key, safe="")
    req = urllib.request.Request(api_url, headers={"User-Agent": "EnglishHub/3.1"})
    try:
        with urllib.request.urlopen(req, timeout=5) as res:
            entries = json.loads(res.read(256 * 1024).decode("utf-8", errors="replace"))
        if isinstance(entries, list) and entries:
            e = entries[0]
            ipa = e.get("phonetic") or ""
            if not ipa:
                for p in e.get("phonetics") or []:
                    if p.get("text"):
                        ipa = p["text"]
                        break
            meanings = e.get("meanings") or []
            pos = ""
            definition = ""
            example = ""
            for m in meanings:
                defs = m.get("definitions") or []
                if defs:
                    pos = pos or (m.get("partOfSpeech") or "")
                    definition = definition or (defs[0].get("definition") or "")
                    example = example or (defs[0].get("example") or "")
                    if definition and example:
                        break
            payload = {
                "word": e.get("word") or clean,
                "ipa": ipa,
                "pos": pos,
                "definition": definition,
                "example": example,
            }
            with conn:
                conn.execute(
                    "INSERT INTO dict_cache (word, payload_json, fetched_at) VALUES (?, ?, datetime('now'))"
                    " ON CONFLICT(word) DO UPDATE SET payload_json = excluded.payload_json, fetched_at = datetime('now')",
                    (key, json.dumps(payload, ensure_ascii=False)),
                )
    except (urllib.error.URLError, TimeoutError, ValueError, OSError):
        pass
    return payload
