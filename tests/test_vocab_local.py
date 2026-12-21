import datetime

from conftest import login
from hub import create_app, reminders, starter_decks, users
from hub.config import Config


def test_starter_deck_catalog():
    decks = starter_decks.list_starter_decks()
    assert len(decks) == 4
    ids = {d["id"] for d in decks}
    assert ids == {"core-daily", "ielts-speaking", "phrasal-verbs", "pronunciation-traps"}
    for d in decks:
        assert d["cardCount"] >= 30
        assert len(d["preview"]) == 3


def test_local_vocab_starter_deck_import_and_reminders(tmp_path):
    config = Config(
        DATA_DIR=str(tmp_path),
        SECRET_KEY="test",
        START_WORKERS=False,
        ANKI_ENABLED=True,
        PUBLIC_URL="https://hub.example",
        SESSION_COOKIE_SECURE=False,
    )
    app = create_app(config)
    with app.app_context():
        from hub import db
        conn = db.connect(config.DATABASE)
        uid = users.create_user(conn, "huy", "Huy", "password123", "Asia/Ho_Chi_Minh")
        conn.close()

    c = app.test_client()
    login(c, "huy")

    # Before importing any cards: Vocab is not active yet
    s0 = c.get("/api/summary").get_json()
    assert s0["ankiAvailable"] is True
    assert s0["ankiConnected"] is False
    assert s0["ankiActive"] is False

    # List starter decks
    decks = c.get("/api/anki/starter-decks").get_json()
    assert len(decks) == 4
    assert all(d["installedCount"] == 0 for d in decks)

    # Import core-daily twice -> idempotent
    r1 = c.post("/api/anki/starter-decks/core-daily/import", json={})
    assert r1.status_code == 201
    d1 = r1.get_json()
    assert d1["added"] == 30 and d1["skipped"] == 0

    r2 = c.post("/api/anki/starter-decks/core-daily/import", json={})
    assert r2.status_code == 201
    d2 = r2.get_json()
    assert d2["added"] == 0 and d2["skipped"] == 30

    # Verify deck config cap of 10 new/day
    pool = app.extensions["hub"].pool
    svc = pool.get(uid)
    deck_id = svc.col.decks.id(d1["deckName"])
    cfg = svc.col.decks.config_dict_for_deck_id(deck_id)
    assert cfg["new"]["perDay"] == 10

    # Check state & summary now recognize local vocab as active WITHOUT AnkiWeb login
    st = c.get("/api/anki/state").get_json()
    assert st["loggedIn"] is False and st["hasLocalCards"] is True and st["cards"] == 30

    s1 = c.get("/api/summary").get_json()
    assert s1["ankiConnected"] is False
    assert s1["ankiActive"] is True

    # Quick-add from Shadowing Studio
    qa = c.post("/api/anki/quick-add", json={
        "word": "autonomous",
        "ipa": "/ɔːˈtɑːnəməs/",
        "meaning": "tự chủ",
        "example": "Autonomous vehicles are improving quickly.",
    })
    assert qa.status_code == 201
    assert qa.get_json()["deck"] == "From Shadowing"
    assert c.get("/api/anki/state").get_json()["cards"] == 31

    # Reminders must read local reviews without calling AnkiWeb sync()
    sync_called = []
    orig_sync = svc.sync
    svc.sync = lambda *a, **kw: sync_called.append(True) or orig_sync(*a, **kw)
    rem = app.extensions["hub"].reminders
    conn = db.connect(config.DATABASE)
    user_row = users.get_user(conn, uid)
    days = rem._anki_days(user_row)
    conn.close()
    assert isinstance(days, dict)
    assert sync_called == []

    # /api/me reports active=True, connected=False
    me = c.get("/api/me").get_json()
    assert me["anki"]["available"] is True
    assert me["anki"]["connected"] is False
    assert me["anki"]["active"] is True

    pool.close_all()
