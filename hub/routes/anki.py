"""Everything under /api/anki/: the logged-in person's decks, studying, notes, sync and AnkiWeb login."""
from flask import Blueprint, current_app, g, jsonify, request
from werkzeug.exceptions import HTTPException

from .. import services, starter_decks
from ..anki_pool import anki_service
from ..security import client_ip, limiter, login_required

bp = Blueprint("anki", __name__, url_prefix="/api/anki")


@bp.before_request
@login_required
def require_anki():
    pool = services().pool
    if not pool.available:
        return jsonify(error="Anki is not available: " + pool.error), 503
    g.anki = pool.get(g.user["id"])
    return None


@bp.errorhandler(Exception)
def errors(e):
    if isinstance(e, HTTPException):
        return jsonify(error=e.description), e.code
    if anki_service and isinstance(e, anki_service.AnkiError):
        return jsonify(error=str(e)), 409
    if isinstance(e, (ValueError, TypeError, KeyError)):
        return jsonify(error="bad request: " + str(e)), 400
    current_app.logger.exception("Anki request failed")
    return jsonify(error=str(e)), 500


def _data():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


@bp.get("/state")
def state():
    st = g.anki.state()
    st["mediaBase"] = f"/anki-media/{g.user['media_key']}/"
    return jsonify(st)


@bp.get("/decks")
def decks():
    return jsonify(g.anki.decks())


@bp.get("/next")
def next_card():
    deck = request.args.get("deck")
    return jsonify(g.anki.next_card(int(deck) if deck else None))


@bp.post("/answer")
def answer():
    data = _data()
    g.anki.answer(int(data["cardId"]), int(data["rating"]), data.get("ms"))
    return jsonify(ok=True)


@bp.post("/reveal")
def reveal():
    data = _data()
    return jsonify(answer=g.anki.reveal(int(data["cardId"]), data.get("typed", "")))


@bp.post("/undo")
def undo():
    return jsonify(undone=g.anki.undo())


@bp.post("/sync")
def sync():
    data = _data()
    return jsonify(g.anki.sync(force_download=bool(data.get("forceDownload")),
                               force_upload=bool(data.get("forceUpload"))))


@bp.get("/starter-decks")
def list_starter_decks():
    catalog = starter_decks.list_starter_decks()
    counts = g.anki.deck_card_counts()
    for item in catalog:
        item["installedCount"] = counts.get(item["deckName"], 0)
    return jsonify(catalog)


@bp.post("/starter-decks/<deck_id>/import")
def import_starter_deck(deck_id):
    deck = starter_decks.get_starter_deck(deck_id)
    if not deck:
        return jsonify(error="No such starter deck."), 404
    result = g.anki.import_starter_deck(deck)
    return jsonify(result), 201


@bp.post("/quick-add")
def quick_add():
    data = _data()
    word = str(data.get("word") or "").strip()
    meaning = str(data.get("meaning") or "").strip()
    ipa = str(data.get("ipa") or "").strip()
    example = str(data.get("example") or "").strip()
    notes = str(data.get("notes") or "").strip()
    deck_name = str(data.get("deck") or "From Shadowing").strip() or "From Shadowing"
    tags = data.get("tags") if isinstance(data.get("tags"), list) else ["shadowing"]
    result = g.anki.quick_add_word(word=word, meaning=meaning, ipa=ipa, example=example,
                                   notes=notes, deck_name=deck_name, tags=tags)
    return jsonify(result), 201


@bp.post("/login")
def login():
    keys = ("ip:" + client_ip(), "user:" + str(g.user["id"]))
    if limiter("anki-login").blocked(*keys):
        return jsonify(error="Too many AnkiWeb login attempts. Wait 15 minutes."), 429
    data = _data()
    try:
        g.anki.login(str(data.get("username", "")).strip(), str(data.get("password", "")))
    except anki_service.AnkiError:
        limiter("anki-login").fail(*keys)
        raise
    return jsonify(g.anki.sync())


@bp.post("/logout")
def logout():
    g.anki.logout()
    return jsonify(ok=True)


@bp.get("/notetypes")
def note_types():
    return jsonify(g.anki.note_types())


@bp.get("/notes")
def search_notes():
    return jsonify(g.anki.search(request.args.get("q", "")))


@bp.post("/notes")
def add_note():
    data = _data()
    nid = g.anki.add_note(data.get("notetype"), data.get("deck"), data.get("fields"), data.get("tags"))
    return jsonify(id=nid), 201


@bp.put("/notes/<int:note_id>")
def update_note(note_id):
    data = _data()
    g.anki.update_note(note_id, data.get("fields"), data.get("tags"))
    return jsonify(ok=True)
