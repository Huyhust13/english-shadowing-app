"""One person's Anki collection, synced with their own AnkiWeb account.

Each user has a collection in data/users/<id>/anki/, kept in step with *their*
AnkiWeb account exactly like Anki desktop or AnkiDroid would. AnkiWeb stays the
source of truth: this module only ever does a normal sync, or a full *download* when
the local copy is empty or when explicitly asked. It never uploads over AnkiWeb.

AnkiService doesn't know where the AnkiWeb login is stored; it's given a store
object with load() / save() / clear() (see anki_pool.AccountStore). Opening,
closing and periodic syncing are driven by anki_pool.AnkiPool.

Needs the `anki` package (pip install anki); the app runs without it and reports
the Anki part as unavailable.
"""
import datetime
import html
import mimetypes
import os
import re
import threading
import time

import anki.lang
from anki.collection import Collection  # must come first: anki.cards imports it circularly
from anki.cards import Card
from anki.scheduler_pb2 import CardAnswer, SchedulingStates
from anki.sound import SoundOrVideoTag, TTSTag
from anki.sync import SyncAuth, SyncOutput
from anki.utils import strip_html

ADD_DECK = "My Words"   # where cards added from this app go
STARTER_NOTETYPE = "English Hub Vocab"
STARTER_CONFIG_NAME = "English Hub Starter (10/day)"
STARTER_NEW_PER_DAY = 10
SYNC_EVERY = 10 * 60    # background sync interval, seconds
SYNC_AFTER_REVIEW = 60  # sync this long after the last answer, seconds

STARTER_CSS = """
.card {
  font-family: 'Plus Jakarta Sans', system-ui, -apple-system, 'Segoe UI', sans-serif;
  font-size: 18px;
  text-align: center;
  color: #0F2438;
  background-color: #FFFFFF;
  line-height: 1.5;
  padding: 12px;
}
.nightMode.card, .night_mode.card {
  color: #E6EEF5;
  background-color: #12212F;
}
.eh-word { font-size: 1.8em; font-weight: 700; margin: 10px 0 4px; }
.eh-ipa { font-family: 'JetBrains Mono', ui-monospace, monospace; font-size: 0.9em; color: #557086; margin-bottom: 10px; }
.nightMode .eh-ipa, .night_mode .eh-ipa { color: #8BA3B8; }
.eh-meaning { font-size: 1.15em; font-weight: 600; color: #1F6FD1; margin: 10px 0 8px; }
.nightMode .eh-meaning, .night_mode .eh-meaning { color: #5AA2F5; }
.eh-example { font-size: 0.95em; margin: 10px auto; max-width: 520px; text-align: left; border-left: 3px solid #1F6FD1; padding: 6px 12px; background: rgba(31,111,209,0.06); border-radius: 0 8px 8px 0; }
.eh-notes { font-size: 0.82em; color: #557086; margin-top: 10px; }
.nightMode .eh-notes, .night_mode .eh-notes { color: #8BA3B8; }
"""

STARTER_QFMT = (
    '<div class="eh-word">{{Word}}</div>'
    '{{#IPA}}<div class="eh-ipa">{{IPA}}</div>{{/IPA}}'
    '<div>{{tts en_US:Word}}</div>'
)
STARTER_AFMT = (
    '{{FrontSide}}<hr id="answer">'
    '<div class="eh-meaning">{{Meaning}}</div>'
    '{{#Example}}<div class="eh-example">{{Example}} {{tts en_US:Example}}</div>{{/Example}}'
    '{{#Notes}}<div class="eh-notes">{{Notes}}</div>{{/Notes}}'
)

anki.lang.set_lang("en")  # anki.utils.strip_html and translated labels need this, as in Anki desktop

RATINGS = {1: CardAnswer.AGAIN, 2: CardAnswer.HARD, 3: CardAnswer.GOOD, 4: CardAnswer.EASY}


class AnkiError(Exception):
    """An error worth showing to the person as-is."""


# ---- Card rendering ---------------------------------------------------------

PLAY_TAG = re.compile(r"\[anki:play:([qa]):(\d+)\]")
TYPE_TAG = re.compile(r"\[\[type:(.+?)\]\]")
# Same idea as Anki desktop's reviewer: an input on the front, a diff on the back.
TYPE_INPUT = ('<center><input type="text" id="typeans" autocomplete="off" autocapitalize="off" '
              'autocorrect="off" spellcheck="false" placeholder="Type the answer"></center>')
PLAY_BUTTON = (
    '<a class="replay-button soundLink" href="#" data-play="{side}:{idx}" '
    'onclick="parent.postMessage({{ankiPlay:\'{side}:{idx}\'}},\'*\');return false;">'
    '<svg class="playImage" viewBox="0 0 64 64" width="40" height="40"><circle cx="32" cy="32" r="29" '
    'fill="#fff" stroke="#888" stroke-width="2"/><path d="M26 20v24l18-12z" fill="#555"/></svg></a>'
)


def av_list(tags):
    out = []
    for tag in tags:
        if isinstance(tag, SoundOrVideoTag):
            out.append({"type": "sound", "file": tag.filename})
        elif isinstance(tag, TTSTag):
            out.append({"type": "tts", "text": tag.field_text, "lang": tag.lang})
        else:
            out.append({"type": "none"})
    return out


def render_html(text, type_html=""):
    """Turn Anki's [anki:play:…] and [[type:…]] markers into HTML for the card frame."""
    text = TYPE_TAG.sub(lambda _: type_html, text)
    return PLAY_TAG.sub(lambda m: PLAY_BUTTON.format(side=m.group(1), idx=m.group(2)), text)


# ---- The service ------------------------------------------------------------

class AnkiService:
    def __init__(self, anki_dir, store):
        os.makedirs(anki_dir, exist_ok=True)
        self.store = store
        self.backup_dir = os.path.join(anki_dir, "backups")
        self.lock = threading.RLock()
        self.col = Collection(os.path.join(anki_dir, "collection.anki2"))
        self.status = {"state": "idle", "message": "", "lastSync": None, "lastError": ""}
        self.last_answer = 0.0       # time of the last review; a sync follows a minute later
        self.last_used = time.time()  # the pool closes collections nobody used for a while
        self.next_periodic = 0.0      # due for a sync as soon as it's opened
        self.sync_requested = False
        self._last_backup_day = None

    # -- sync --

    def auth(self):
        data = self.store.load()
        if not data:
            return None
        return SyncAuth(hkey=data["hkey"], endpoint=data["endpoint"] or None)

    def login(self, username, password):
        with self.lock:
            try:
                auth = self.col.sync_login(username, password, None)
            except Exception as e:
                raise AnkiError(f"AnkiWeb login failed: {e}") from e
            self.store.save(auth.hkey, auth.endpoint, username)

    def logout(self):
        self.store.clear()

    def sync(self, force_download=False, force_upload=False):
        """Sync with AnkiWeb. Returns the status dict; only does a full upload when force_upload=True."""
        auth = self.auth()
        if not auth:
            self._set_status("needs-login", "Log in to AnkiWeb to sync.")
            return self.status
        with self.lock:
            self._set_status("syncing", "Syncing with AnkiWeb…")
            try:
                if force_download:
                    out = None
                    self._full_download(auth, None)
                elif force_upload:
                    out = None
                    self._full_upload(auth, None)
                else:
                    out = self.col.sync_collection(auth, sync_media=True)
                    self._apply_endpoint(out)
                    self._handle_required(auth, out)
                self.status["lastSync"] = datetime.datetime.now().isoformat(timespec="seconds")
                self.status["lastError"] = ""
                msg = out.server_message if out is not None and out.server_message else "Synced."
                self._set_status("ok", msg)
                self._daily_backup()
            except AnkiError as e:
                self.status["lastError"] = str(e)
                self._set_status("conflict" if "full sync" in str(e).lower() else "error", str(e))
            except Exception as e:  # network down, AnkiWeb hiccup, expired login…
                text = str(e) or e.__class__.__name__
                self.status["lastError"] = text
                if "auth" in text.lower() or "403" in text:
                    self._set_status("needs-login", "AnkiWeb rejected the login; log in again.")
                else:
                    self._set_status("error", "Sync failed: " + text)
        return self.status

    def _apply_endpoint(self, out: SyncOutput):
        if out.new_endpoint:
            data = self.store.load() or {}
            self.store.save(data.get("hkey"), out.new_endpoint, data.get("username"))

    def _handle_required(self, auth, out: SyncOutput):
        req = out.required
        if req in (out.NO_CHANGES, out.NORMAL_SYNC):
            return
        if req == out.FULL_DOWNLOAD or (req == out.FULL_SYNC and self.col.card_count() == 0):
            self._full_download(auth, out.server_media_usn)
            return
        if req == out.FULL_UPLOAD:
            raise AnkiError("AnkiWeb has no collection yet. Use \"Upload local to AnkiWeb\" "
                            "to push your local cards there, or upload from Anki desktop first.")
        raise AnkiError("AnkiWeb asks for a full sync (the copies diverged). Use "
                        "\"Replace with AnkiWeb copy\" to download AnkiWeb's version, or "
                        "\"Upload local to AnkiWeb\" to keep your local version.")

    def _full_download(self, auth, server_media_usn):
        self._set_status("syncing", "Downloading your collection from AnkiWeb…")
        self.col.close_for_full_sync()
        try:
            self.col.full_upload_or_download(auth=auth, server_usn=server_media_usn, upload=False)
        finally:
            self.col.reopen(after_full_sync=True)
        if server_media_usn is None:
            self.col.sync_media(auth)

    def _full_upload(self, auth, server_media_usn):
        self._set_status("syncing", "Uploading your local collection to AnkiWeb…")
        self.col.close_for_full_sync()
        try:
            self.col.full_upload_or_download(auth=auth, server_usn=server_media_usn, upload=True)
        finally:
            self.col.reopen(after_full_sync=True)
        self.col.sync_media(auth)

    def _daily_backup(self):
        today = datetime.date.today()
        if self._last_backup_day == today or self.col.card_count() == 0:
            return
        try:
            os.makedirs(self.backup_dir, exist_ok=True)
            self.col.create_backup(backup_folder=self.backup_dir, force=True, wait_for_completion=False)
            self._last_backup_day = today
        except Exception as e:
            print("anki backup failed:", e, flush=True)

    def _set_status(self, state, message):
        self.status["state"] = state
        self.status["message"] = message

    def media_status(self):
        try:
            st = self.col.media_sync_status()
            return {"active": st.active, "checked": strip_bidi(st.progress.checked),
                    "added": strip_bidi(st.progress.added), "removed": strip_bidi(st.progress.removed)}
        except Exception as e:
            return {"active": False, "error": str(e)}

    def request_sync_soon(self):
        self.sync_requested = True

    def sync_due(self, now):
        """Whether the pool's background loop should sync this collection now."""
        due_after_review = self.last_answer and now - self.last_answer >= SYNC_AFTER_REVIEW
        return bool(self.sync_requested or due_after_review or now >= self.next_periodic)

    def background_sync(self):
        self.sync_requested = False
        self.last_answer = 0.0
        self.sync()
        self.next_periodic = time.time() + SYNC_EVERY

    def busy(self):
        """True while a sync or media sync runs; the pool won't close it then."""
        return self.status["state"] == "syncing" or self.media_status().get("active", False)

    def close(self):
        with self.lock:
            self.col.close()

    # -- decks & stats --

    def card_count(self):
        with self.lock:
            return self.col.card_count()

    def deck_card_counts(self):
        """Return {deck_full_name: card_count} across the collection."""
        with self.lock:
            out = {}
            for d in self.col.decks.all_names_and_ids():
                n = len(self.col.decks.cids(d.id, children=False))
                out[d.name] = n
            return out

    def state(self):
        with self.lock:
            data = self.store.load()
            count = self.col.card_count()
            return {
                "available": True,
                "loggedIn": bool(data),
                "username": (data or {}).get("username", ""),
                "sync": dict(self.status),
                "media": self.media_status(),
                "cards": count,
                "hasLocalCards": count > 0,
            }

    def decks(self):
        with self.lock:
            tree = self.col.sched.deck_due_tree()
            out = []

            def walk(node, depth, prefix=""):
                for child in node.children:
                    full = prefix + child.name
                    out.append({
                        "id": child.deck_id, "name": child.name, "fullName": full, "depth": depth,
                        "new": child.new_count, "learn": child.learn_count, "review": child.review_count,
                        "total": child.total_including_children, "collapsed": child.collapsed,
                        "hasChildren": bool(child.children),
                    })
                    walk(child, depth + 1, full + "::")
            walk(tree, 0)
            return out

    def review_days(self, tz):
        """{ 'YYYY-MM-DD': reviews } by calendar date in timezone tz, for streaks and charts."""
        with self.lock:
            stamps = self.col.db.list("SELECT id FROM revlog WHERE ease > 0")
        days = {}
        for ms in stamps:
            day = datetime.datetime.fromtimestamp(ms / 1000, tz).date().isoformat()
            days[day] = days.get(day, 0) + 1
        return days

    # -- studying --

    def _top_card(self, deck_id):
        if deck_id:
            self.col.decks.select(deck_id)
        queued = self.col.sched.get_queued_cards(fetch_limit=1)
        if not queued.cards:
            return None, queued
        qc = queued.cards[0]
        card = Card(self.col)
        card._load_from_backend_card(qc.card)
        return (card, qc), queued

    def next_card(self, deck_id):
        with self.lock:
            top, queued = self._top_card(deck_id)
            deck = self.col.decks.get(self.col.decks.selected())
            counts = {"new": queued.new_count, "learn": queued.learning_count, "review": queued.review_count}
            if top is None:
                return {"done": True, "deckName": deck["name"], "counts": counts}
            card, qc = top
            labels = [strip_bidi(s) for s in self.col.sched.describe_next_states(qc.states)]
            # question()/answer() already start with the note type's <style> block.
            return {
                "done": False,
                "deckName": deck["name"],
                "counts": counts,
                "queue": {0: "new", 1: "learn", 2: "review", 3: "learn"}.get(qc.queue, "review"),
                "cardId": card.id,
                "ord": card.ord,
                "question": render_html(card.question(), TYPE_INPUT),
                "answer": render_html(card.answer()),
                "typeAnswer": bool(TYPE_TAG.search(card.question())),
                "avQuestion": av_list(card.question_av_tags()),
                "avAnswer": av_list(card.answer_av_tags()),
                "buttons": labels,
            }

    def reveal(self, card_id, typed):
        """Answer side of a type-in-the-answer card, with the typed text compared."""
        with self.lock:
            card = self.col.get_card(card_id)
            text = card.answer()
            m = TYPE_TAG.search(text)
            if not m:
                return render_html(text)
            expected = self._type_expected(card, m.group(1))
            if expected is None:
                diff = html.escape(f"(Type answer: unknown field {m.group(1)})")
            else:  # already wrapped in <code id=typeans>, with typeGood/typeBad/typeMissed spans
                diff = self.col.compare_answer(expected[0], str(typed or "")[:2000], expected[1])
            return render_html(text, f'<div class="typeans-result">{diff}</div>')

    def _type_expected(self, card, spec):
        """(correct text, combining) for a {{type:…}} field, or None if the field is unknown."""
        combining = True
        cloze = spec.startswith("cloze:")
        if cloze:
            spec = spec[len("cloze:"):]
        if spec.startswith("nc:"):
            combining, spec = False, spec[len("nc:"):]
        note = card.note()
        if spec not in note.keys():
            return None
        value = note[spec]
        if cloze:
            value = self.col.extract_cloze_for_typing(value, card.ord + 1)
        value = html.unescape(strip_html(self.col.media.strip_av_tags(value)))
        return value.strip(), combining

    def answer(self, card_id, rating, ms_taken):
        if rating not in RATINGS:
            raise AnkiError("rating must be 1–4")
        with self.lock:
            top, _ = self._top_card(None)
            if top is None or top[0].id != card_id:
                raise AnkiError("That card is no longer next in the queue; reloading.")
            card, qc = top
            states: SchedulingStates = qc.states
            new_state = {1: states.again, 2: states.hard, 3: states.good, 4: states.easy}[rating]
            self.col.sched.answer_card(CardAnswer(
                card_id=card.id,
                current_state=states.current,
                new_state=new_state,
                rating=RATINGS[rating],
                answered_at_millis=int(time.time() * 1000),
                milliseconds_taken=max(0, min(int(ms_taken or 0), 60 * 60 * 1000)),
            ))
            self.last_answer = time.time()

    def undo(self):
        with self.lock:
            try:
                changes = self.col.undo()
            except Exception as e:
                raise AnkiError("Nothing to undo.") from e
            return getattr(changes, "operation", "") or "Undone"

    # -- notes --

    def note_types(self):
        with self.lock:
            return [{"id": m["id"], "name": m["name"], "fields": [f["name"] for f in m["flds"]]}
                    for m in self.col.models.all()]

    def _ensure_hub_notetype(self):
        model = self.col.models.by_name(STARTER_NOTETYPE)
        if model:
            return model
        model = self.col.models.new(STARTER_NOTETYPE)
        for field_name in ("Word", "IPA", "Meaning", "Example", "Notes"):
            self.col.models.add_field(model, self.col.models.new_field(field_name))
        tmpl = self.col.models.new_template("Word Card")
        tmpl["qfmt"] = STARTER_QFMT
        tmpl["afmt"] = STARTER_AFMT
        self.col.models.add_template(model, tmpl)
        model["css"] = STARTER_CSS
        self.col.models.add(model)
        return self.col.models.by_name(STARTER_NOTETYPE)

    def _ensure_starter_deck_config(self, deck_id):
        conf_id = None
        for cfg in self.col.decks.all_config():
            if cfg.get("name") == STARTER_CONFIG_NAME:
                conf_id = cfg["id"]
                break
        if conf_id is None:
            conf_id = self.col.decks.add_config_returning_id(STARTER_CONFIG_NAME)
            cfg = self.col.decks.get_config(conf_id)
            cfg["new"]["perDay"] = STARTER_NEW_PER_DAY
            self.col.decks.update_config(cfg)
        deck_dict = self.col.decks.get(deck_id)
        if deck_dict:
            self.col.decks.set_config_id_for_deck_dict(deck_dict, conf_id)

    def _existing_first_fields(self, deck_name):
        escaped = deck_name.replace('"', '\\"')
        nids = self.col.find_notes(f'deck:"{escaped}"')
        existing = set()
        for nid in nids:
            note = self.col.get_note(nid)
            if note.fields:
                existing.add(strip_html(note.fields[0]).strip().lower())
        return existing

    def import_starter_deck(self, deck_info):
        """Import a curated starter deck idempotently with a 10 new/day limit."""
        with self.lock:
            model = self._ensure_hub_notetype()
            deck_name = deck_info["deckName"]
            deck_id = self.col.decks.id(deck_name)
            self._ensure_starter_deck_config(deck_id)
            existing = self._existing_first_fields(deck_name)
            added = skipped = 0
            for card in deck_info["cards"]:
                word = str(card["word"]).strip()
                if word.lower() in existing:
                    skipped += 1
                    continue
                note = self.col.new_note(model)
                meaning_parts = []
                if card.get("pos"):
                    meaning_parts.append(f"<i>({html.escape(card['pos'])})</i> ")
                meaning_parts.append(html.escape(card.get("meaning_vi") or ""))
                if card.get("meaning_en"):
                    meaning_parts.append(f"<br><small>{html.escape(card['meaning_en'])}</small>")
                example_html = html.escape(card.get("example") or "")
                if card.get("example_vi"):
                    example_html += f"<br><small>{html.escape(card['example_vi'])}</small>"
                note["Word"] = html.escape(word)
                note["IPA"] = html.escape(card.get("ipa") or "")
                note["Meaning"] = "".join(meaning_parts)
                note["Example"] = example_html
                note["Notes"] = html.escape(card.get("notes") or "")
                note.tags = [str(t) for t in (card.get("tags") or []) if t]
                self.col.add_note(note, deck_id)
                existing.add(word.lower())
                added += 1
            if added and self.auth():
                self.request_sync_soon()
            return {"added": added, "skipped": skipped, "deckId": deck_id, "deckName": deck_name}

    def quick_add_word(self, word, meaning, ipa="", example="", notes="", deck_name="From Shadowing", tags=None):
        """Quickly add a single vocabulary word (e.g. tapped inside Shadowing Studio)."""
        clean_word = str(word or "").strip()
        if not clean_word:
            raise AnkiError("Word can't be empty.")
        clean_meaning = str(meaning or "").strip() or clean_word
        with self.lock:
            model = self._ensure_hub_notetype()
            deck_id = self.col.decks.id(deck_name or "From Shadowing")
            note = self.col.new_note(model)
            note["Word"] = html.escape(clean_word)
            note["IPA"] = html.escape(str(ipa or "").strip())
            note["Meaning"] = html.escape(clean_meaning).replace("\n", "<br>")
            note["Example"] = html.escape(str(example or "").strip())
            note["Notes"] = html.escape(str(notes or "").strip())
            note.tags = [str(t).strip() for t in (tags or ["shadowing"]) if str(t).strip()]
            self.col.add_note(note, deck_id)
            if self.auth():
                self.request_sync_soon()
            return {"id": note.id, "deck": deck_name or "From Shadowing"}

    def add_note(self, notetype_name, deck_name, fields, tags):
        with self.lock:
            model = self.col.models.by_name(notetype_name or "Basic")
            if not model:
                raise AnkiError(f"no note type called {notetype_name!r}")
            note = self.col.new_note(model)
            names = [f["name"] for f in model["flds"]]
            for name, value in (fields or {}).items():
                if name in names:
                    note[name] = str(value)
            if not note.fields[0].strip():
                raise AnkiError(f"{names[0]} can't be empty")
            note.tags = [t for t in (tags or []) if t]
            deck_id = self.col.decks.id(deck_name or ADD_DECK)
            self.col.add_note(note, deck_id)
            if self.auth():
                self.request_sync_soon()
            return note.id

    def search(self, query, limit=50):
        with self.lock:
            found = list(self.col.find_notes(query or "added:7"))
            total = len(found)
            newest_first = not query or query.startswith("added:")
            ids = found[-limit:][::-1] if newest_first else found[:limit]
            out = []
            for nid in ids:
                note = self.col.get_note(nid)
                model = note.note_type()
                card = note.cards()[0] if note.cards() else None
                out.append({
                    "id": nid,
                    "notetype": model["name"],
                    "fields": dict(zip([f["name"] for f in model["flds"]], note.fields)),
                    "tags": note.tags,
                    "deck": self.col.decks.name(card.did) if card else "",
                    "due": card_due_text(self.col, card) if card else "",
                })
            return {"total": total, "notes": out}

    def update_note(self, note_id, fields, tags):
        with self.lock:
            note = self.col.get_note(note_id)
            names = [f["name"] for f in note.note_type()["flds"]]
            for name, value in (fields or {}).items():
                if name in names:
                    note[name] = str(value)
            if tags is not None:
                note.tags = [t for t in tags if t]
            self.col.update_note(note)
            self.request_sync_soon()

    def media_file(self, name):
        """Absolute path of a media file, or None. Only plain file names are allowed."""
        if not name or "/" in name or "\\" in name or name.startswith("."):
            return None
        path = os.path.join(self.col.media.dir(), name)
        return path if os.path.isfile(path) else None


def strip_bidi(text):
    """Anki wraps numbers in its translated strings with Unicode bidi isolates; drop them."""
    return text.replace("⁨", "").replace("⁩", "")


def card_due_text(col, card):
    if card.queue == -1:
        return "suspended"
    if card.type == 0:
        return "new"
    if card.queue in (1, 3) or card.type in (1, 3):
        return "learning"
    days = card.due - col.sched.today
    return "due today" if days <= 0 else f"in {days} d"


def guess_type(path):
    return mimetypes.guess_type(path)[0] or "application/octet-stream"
