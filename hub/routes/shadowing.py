"""In-App Shadowing Studio routes under /api/shadowing/."""
from flask import Blueprint, g, jsonify, request

from .. import curated_clips, shadowing_studio as studio, titles
from ..db import get_db
from ..security import login_required

bp = Blueprint("shadowing", __name__, url_prefix="/api/shadowing")


def _data():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.before_request
@login_required
def _guard():
    return None


@bp.get("/curated")
def list_curated():
    cached_ids = studio.get_cached_youtube_ids(get_db())
    return jsonify(curated_clips.list_curated(cached_ids))


@bp.get("/clips")
def list_clips():
    return jsonify(studio.list_clips(get_db(), g.user["id"]))


@bp.get("/clips/<clip_id>")
def get_clip(clip_id):
    conn = get_db()
    if clip_id.startswith("curated:"):
        item = curated_clips.get_curated(clip_id)
        if not item:
            return jsonify(error="No such curated clip."), 404
        if item["sourceType"] == "tts":
            return jsonify({
                "id": "curated:" + item["id"],
                "sourceType": "tts",
                "youtubeId": "",
                "url": "",
                "title": item["title"],
                "channel": item["channel"],
                "level": item["level"],
                "accent": item["accent"],
                "topic": item["topic"],
                "hasVi": bool(item.get("hasVi")),
                "segments": item["segments"],
                "segmentCount": len(item["segments"]),
                "curated": True,
            })
        try:
            fetched = studio.fetch_youtube_subtitles(conn, item["youtubeId"])
        except studio.StudioError as e:
            return jsonify(
                error=str(e),
                needsSubtitles=True,
                youtubeId=item["youtubeId"],
                url=item["url"],
                title=item["title"],
            ), 502
        return jsonify({
            "id": "curated:" + item["id"],
            "sourceType": "youtube",
            "youtubeId": item["youtubeId"],
            "url": item["url"],
            "title": item["title"] or fetched["title"],
            "channel": item["channel"],
            "level": item["level"],
            "accent": item["accent"],
            "topic": item["topic"],
            "hasVi": fetched["hasVi"],
            "segments": fetched["segments"],
            "segmentCount": len(fetched["segments"]),
            "curated": True,
        })

    try:
        numeric_id = int(clip_id)
    except ValueError:
        return jsonify(error="Invalid clip id."), 400
    clip = studio.get_clip(conn, g.user["id"], numeric_id)
    if not clip:
        return jsonify(error="No such clip."), 404
    clip["curated"] = False
    return jsonify(clip)


@bp.post("/import")
def import_clip():
    conn = get_db()
    data = _data()
    url = str(data.get("url") or "").strip()
    title = str(data.get("title") or "").strip()
    raw_subs = str(data.get("rawSubtitles") or "").strip()
    fmt = str(data.get("format") or "auto").strip()
    level = str(data.get("level") or "Medium").strip()
    accent = str(data.get("accent") or "").strip()
    topic = str(data.get("topic") or "").strip()
    yt_id = studio.extract_youtube_id(url)

    if raw_subs:
        try:
            cues = studio.parse_subtitles(raw_subs, fmt=fmt)
            segments, has_vi = studio.merge_into_sentences(cues)
            if not segments:
                return jsonify(error="Could not find any sentences in those subtitles."), 400
            if not title and yt_id:
                try:
                    title = titles.fetch_title(f"https://www.youtube.com/watch?v={yt_id}")
                except Exception:
                    title = ""
            clip = studio.save_clip(
                conn,
                g.user["id"],
                source_type="youtube" if yt_id else "custom",
                title=title or ("YouTube Clip" if yt_id else "Custom Practice Text"),
                segments=segments,
                url=url or (f"https://www.youtube.com/watch?v={yt_id}" if yt_id else ""),
                youtube_id=yt_id,
                level=level,
                accent=accent,
                topic=topic,
                has_vi=has_vi,
            )
            clip["curated"] = False
            return jsonify(clip), 201
        except ValueError as e:
            return jsonify(error=str(e)), 400

    if not yt_id:
        return jsonify(
            error="Please paste a valid YouTube link, or open 'Paste SRT / VTT / Text' to import custom text."
        ), 400

    canonical_url = f"https://www.youtube.com/watch?v={yt_id}"
    try:
        fetched = studio.fetch_youtube_subtitles(conn, yt_id)
    except studio.StudioError as e:
        guessed_title = title
        if not guessed_title:
            try:
                guessed_title = titles.fetch_title(canonical_url)
            except Exception:
                guessed_title = ""
        return jsonify(
            error=str(e),
            needsSubtitles=True,
            youtubeId=yt_id,
            url=canonical_url,
            title=guessed_title,
        ), 422

    clip = studio.save_clip(
        conn,
        g.user["id"],
        source_type="youtube",
        title=title or fetched["title"] or "YouTube Clip",
        segments=fetched["segments"],
        url=canonical_url,
        youtube_id=yt_id,
        level=level,
        accent=accent,
        topic=topic,
        has_vi=fetched["hasVi"],
    )
    clip["curated"] = False
    return jsonify(clip), 201


@bp.put("/clips/<int:clip_id>")
def update_clip(clip_id):
    clip = studio.update_clip(get_db(), g.user["id"], clip_id, _data())
    if not clip:
        return jsonify(error="No such clip."), 404
    clip["curated"] = False
    return jsonify(clip)


@bp.delete("/clips/<int:clip_id>")
def delete_clip(clip_id):
    if not studio.delete_clip(get_db(), g.user["id"], clip_id):
        return jsonify(error="No such clip."), 404
    return jsonify(ok=True)
