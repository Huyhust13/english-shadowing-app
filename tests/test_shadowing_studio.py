import json

import pytest

from conftest import login
from hub import shadowing_studio as studio


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://www.youtube.com/watch?v=UNP03fDSj1U", "UNP03fDSj1U"),
        ("https://youtu.be/eIho2S0ZahI?si=abc", "eIho2S0ZahI"),
        ("https://m.youtube.com/watch?v=H14bBuluwB8&t=12s", "H14bBuluwB8"),
        ("https://www.youtube.com/shorts/arj7oStGLkU", "arj7oStGLkU"),
        ("https://www.youtube.com/embed/Ks-_Mh1QhMc", "Ks-_Mh1QhMc"),
        ("RcGyVTAoXEU", "RcGyVTAoXEU"),
        ("https://example.com/not-youtube", ""),
        ("not-an-id", ""),
        ("", ""),
    ],
)
def test_extract_youtube_id(raw, expected):
    assert studio.extract_youtube_id(raw) == expected


def test_parse_json3_preserves_word_timestamps():
    payload = {
        "events": [
            {"tStartMs": 1000, "dDurationMs": 2000, "segs": [
                {"utf8": "Hello "},
                {"utf8": "world!", "tOffsetMs": 600},
            ]},
            {"tStartMs": 3200, "dDurationMs": 1500, "segs": [
                {"utf8": "[Music]"},
            ]},
        ]
    }
    cues = studio.parse_subtitles(json.dumps(payload), fmt="auto")
    assert len(cues) == 1
    assert cues[0]["text"] == "Hello world!"
    assert cues[0]["start"] == 1.0
    assert cues[0]["words"][0]["t"] == 1.0
    assert cues[0]["words"][1]["t"] == 1.6


def test_parse_srt_and_vtt():
    srt = "1\n00:00:01,000 --> 00:00:02,500\nI went to see Dr. Smith\n\n2\n00:00:02,600 --> 00:00:04,000\nat the cafe.\n"
    cues = studio.parse_subtitles(srt)
    assert len(cues) == 2
    assert cues[0]["start"] == 1.0 and cues[1]["end"] == 4.0

    vtt = "WEBVTT\n\n00:05.000 --> 00:07.500\n<c>Hello</c> <i>everyone</i>.\n"
    vcues = studio.parse_subtitles(vtt)
    assert len(vcues) == 1
    assert vcues[0]["text"] == "Hello everyone."


def test_parse_plain_text():
    cues = studio.parse_subtitles("First sentence here. Second one! And a third?")
    assert [c["text"] for c in cues] == ["First sentence here.", "Second one!", "And a third?"]
    assert all(c["start"] is None for c in cues)


def test_merge_into_sentences_and_vi_alignment():
    # Punctuated + abbreviation (should NOT split after "Dr.")
    cues = [
        {"start": 0.0, "end": 1.5, "text": "I met Dr.", "words": []},
        {"start": 1.6, "end": 3.0, "text": "Smith yesterday.", "words": []},
        {"start": 3.2, "end": 4.5, "text": "He was super kind.", "words": []},
    ]
    vi_cues = [
        {"start": 0.1, "end": 2.9, "text": "Tôi đã gặp bác sĩ Smith hôm qua."},
        {"start": 3.3, "end": 4.4, "text": "Ông ấy rất tốt bụng."},
    ]
    segs, has_vi = studio.merge_into_sentences(cues, vi_cues)
    assert len(segs) == 2
    assert segs[0]["text"] == "I met Dr. Smith yesterday."
    assert segs[0]["vi"] == "Tôi đã gặp bác sĩ Smith hôm qua."
    assert segs[1]["text"] == "He was super kind."
    assert has_vi is True
    assert len(segs[0]["words"]) == 5


def test_merge_unpunctuated_auto_captions_splits_on_gap_and_cap():
    cues = [
        {"start": 0.0, "end": 2.0, "text": "today we are going to talk about", "words": []},
        {"start": 3.2, "end": 5.0, "text": "how habits shape our daily lives", "words": []},
        {"start": 5.1, "end": 7.0, "text": "one tiny step every single morning really adds up over time for everyone", "words": []},
        {"start": 7.1, "end": 9.0, "text": "and makes speaking feel completely natural and effortless without stress", "words": []},
    ]
    segs, has_vi = studio.merge_into_sentences(cues)
    assert has_vi is False
    assert len(segs) >= 3
    assert segs[0]["text"] == "today we are going to talk about"


def test_shadowing_routes_and_tenant_isolation(app, make_user):
    make_user("huy"), make_user("lan")
    a, b = app.test_client(), app.test_client()
    login(a, "huy"), login(b, "lan")

    # Security header for YouTube IFrame embed + static assets allowed
    r_page = a.get("/shadowing")
    assert r_page.status_code == 200
    assert r_page.headers["Referrer-Policy"] == "strict-origin-when-cross-origin"
    assert a.get("/static/shadowing-studio.js").status_code == 200
    assert a.get("/static/shadowing-studio.css").status_code == 200

    # Curated library + offline TTS drill load
    cur = a.get("/api/shadowing/curated")
    assert cur.status_code == 200
    items = cur.get_json()
    assert len(items) == 11
    tts = a.get("/api/shadowing/clips/curated:tts-coffee-chat")
    assert tts.status_code == 200
    tts_data = tts.get_json()
    assert tts_data["sourceType"] == "tts" and tts_data["hasVi"] is True and len(tts_data["segments"]) == 10

    # Import SRT clip for user A
    srt = "1\n00:00:00,000 --> 00:00:02,000\nKeep going!\n\n2\n00:00:02,200 --> 00:00:04,000\nYou got this.\n"
    imp = a.post("/api/shadowing/import", json={
        "url": "https://www.youtube.com/watch?v=UNP03fDSj1U",
        "title": "My Test Clip",
        "rawSubtitles": srt,
        "level": "Easy",
    })
    assert imp.status_code == 201
    clip_id = imp.get_json()["id"]
    assert len(imp.get_json()["segments"]) == 2

    # User A sees clip; User B cannot read/update/delete it
    assert len(a.get("/api/shadowing/clips").get_json()) == 1
    assert len(b.get("/api/shadowing/clips").get_json()) == 0
    assert b.get(f"/api/shadowing/clips/{clip_id}").status_code == 404
    assert b.put(f"/api/shadowing/clips/{clip_id}", json={"title": "Hacked"}).status_code == 404
    assert b.delete(f"/api/shadowing/clips/{clip_id}").status_code == 404

    # User A can update and delete
    upd = a.put(f"/api/shadowing/clips/{clip_id}", json={"title": "Updated Title"})
    assert upd.status_code == 200 and upd.get_json()["title"] == "Updated Title"
    assert a.delete(f"/api/shadowing/clips/{clip_id}").status_code == 200
    assert a.get(f"/api/shadowing/clips/{clip_id}").status_code == 404


def test_dict_rejects_bad_inputs(app, make_user):
    make_user("huy")
    c = app.test_client()
    login(c, "huy")
    for bad in ("", "../etc/passwd", "http://127.0.0.1", "foo;rm -rf /", "12345"):
        assert c.get("/api/dict", query_string={"word": bad}).status_code == 400, bad


def test_migrate_from_legacy_user_version_2(tmp_path):
    """Simulate the live Pi DB (v3.0 tables with PRAGMA user_version = 2) and verify #3 runs."""
    from hub import db

    path = str(tmp_path / "legacy.db")
    conn = db.connect(path)
    conn.executescript(f"BEGIN; {db.MIGRATIONS[0]}; PRAGMA user_version = 2; COMMIT;")
    conn.close()

    db.migrate(path)
    conn = db.connect(path)
    ver = conn.execute("PRAGMA user_version").fetchone()[0]
    tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    conn.close()
    assert ver == 3
    assert {"shadowing_clips", "yt_subtitle_cache", "dict_cache"} <= tables


def test_merge_punctuated_keeps_long_sentence_and_clamps_overlap():
    cues = [
        {"start": 0.0, "end": 4.2, "text": "When we talk about artificial intelligence and the risks that worry researchers around the world right now,", "words": []},
        {"start": 4.0, "end": 8.5, "text": "we really need to look carefully at both short term misuse and long term control.", "words": []},
        {"start": 8.6, "end": 10.0, "text": "That is the key.", "words": []},
    ]
    segs, _ = studio.merge_into_sentences(cues)
    assert len(segs) == 2
    assert len(segs[0]["text"].split()) >= 28
    assert segs[0]["end"] <= segs[1]["start"]


def test_merge_clamps_overlapping_segment_boundaries():
    cues = [
        {"start": 0.0, "end": 2.8, "text": "First complete sentence.", "words": []},
        {"start": 2.3, "end": 4.5, "text": "Second complete sentence.", "words": []},
    ]
    segs, _ = studio.merge_into_sentences(cues)
    assert len(segs) == 2
    assert segs[0]["end"] == 2.3
    assert segs[0]["end"] <= segs[1]["start"]
