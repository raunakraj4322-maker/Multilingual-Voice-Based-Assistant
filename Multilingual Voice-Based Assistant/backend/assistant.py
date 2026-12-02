"""Assistant intent engine with confidence-aware clarification.

Each handler returns a dict:
  {reply, intent, detected_language, confidence, needs_clarification,
   clarification, pending_action, data}
"""
import re
import unicodedata
from datetime import datetime, timedelta, timezone

from . import db, llm, weather
from .config import SUPPORTED_LANGUAGES

# ---------------- language detection ----------------

def detect_language(text: str) -> str:
    """Script-based detection + Hinglish heuristic."""
    if not text:
        return "en"
    counts = {"hi": 0, "ta": 0, "te": 0, "ur": 0, "bn": 0}
    latin = 0
    for ch in text:
        cp = ord(ch)
        if 0x0900 <= cp <= 0x097F:
            counts["hi"] += 1
        elif 0x0B80 <= cp <= 0x0BFF:
            counts["ta"] += 1
        elif 0x0C00 <= cp <= 0x0C7F:
            counts["te"] += 1
        elif 0x0600 <= cp <= 0x06FF or 0x0750 <= cp <= 0x077F or 0xFB50 <= cp <= 0xFDFF or 0xFE70 <= cp <= 0xFEFF:
            counts["ur"] += 1
        elif 0x0980 <= cp <= 0x09FF:
            counts["bn"] += 1
        elif ch.isascii() and ch.isalpha():
            latin += 1
    best = max(counts, key=counts.get)
    if counts[best] > 0:
        return best
    # Hinglish: Latin script with common Hindi/Hinglish words
    low = text.lower()
    hinglish_markers = [
        "hai ", "hain", "kya", "kaise", "kaisa", "mujhe", "mera", "meri", "tum",
        "aap", "batao", "chahiye", "nahi", "accha", "theek", "bhai", "yaar",
        "karna", "kar do", "de do", "suno", "bol", "kaam", "din", "kal ",
        "aaj", "ghar", "padh", "likh", "bata", "samjha", "matlab", "kyunki",
    ]
    hits = sum(1 for m in hinglish_markers if m in low)
    if hits >= 2 or (hits >= 1 and re.search(r"\b(kya|mujhe|hai|hain|nahi|kaise)\b", low)):
        return "hinglish"
    return "en"


# ---------------- time parsing ----------------

_DAYS = {
    "monday": 0, "tuesday": 1, "wednesday": 2, "thursday": 3,
    "friday": 4, "saturday": 5, "sunday": 6,
    "somvar": 0, "mangalvar": 1, "budhvar": 2, "guruvar": 3, "shukravar": 4, "shanivar": 5, "ravivar": 6,
    "thingal": 0, "chennaal": 1, "budhan": 2, "viyaazhan": 3, "velli": 4, "sani": 5, "anju": 6,
    "somar": 0, "mangal": 1, "budh": 2, "guru": 3, "shukra": 4, "shani": 5, "ravi": 6,
}

_REL_DAYS = {
    "today": 0, "aaj": 0, "இன்று": 0, "ఈ రోజు": 0,
    "tomorrow": 1, "kal": 1, "कल": 1, "நாளை": 1, "రేపు": 1,
    "day after tomorrow": 2, "parson": 2,
    "yesterday": -1, "parso": -1, "hinne": -1,
}


def parse_datetime(text: str, now: datetime | None = None) -> dict:
    """Extract {due_at ISO, ambiguity} from free text. Now in local tz (naive local).

    Returns dict with keys: matched(bool), due_at(iso|None), ambiguous(str|None),
    date_str, time_str, needs_clarification(bool).
    """
    now = now or datetime.now()
    low = text.lower()
    result = {"matched": False, "due_at": None, "ambiguous": None,
              "date_str": None, "time_str": None, "needs_clarification": False,
              "has_time": False, "has_date": False}

    # --- date ---
    offset = 0
    date_found = False
    for phrase, off in sorted(_REL_DAYS.items(), key=lambda x: -len(x[0])):
        if re.search(rf"\b{re.escape(phrase)}\b", low):
            offset = off
            date_found = True
            result["has_date"] = True
            result["date_str"] = phrase
            break
    if not date_found:
        for name, wd in _DAYS.items():
            if re.search(rf"\b{name}\b", low):
                delta = (wd - now.weekday()) % 7
                if delta == 0:
                    delta = 7
                offset = delta
                date_found = True
                result["has_date"] = True
                result["date_str"] = name
                break
    if not date_found:
        m = re.search(r"\b(\d{1,2})[/-](\d{1,2})(?:[/-](\d{2,4}))?\b", low)
        if m:
            d, mo = int(m.group(1)), int(m.group(2))
            yr = int(m.group(3)) if m.group(3) else now.year
            if yr < 100:
                yr += 2000
            try:
                target = datetime(yr, mo, d)
                offset = (target.date() - now.date()).days
                date_found = True
                result["has_date"] = True
                result["date_str"] = target.date().isoformat()
            except ValueError:
                pass

    base_date = (now + timedelta(days=offset)).date() if date_found else None

    # --- time ---
    hour = minute = None
    meridiem = None
    ambiguous_hour = False
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|a\.m\.|p\.m\.)\b", low)
    if m:
        hour, minute = int(m.group(1)), int(m.group(2) or 0)
        meridiem = m.group(3).replace(".", "")[0]
    else:
        m = re.search(r"\b(?:at|by|@)?\s*(\d{1,2})(?::(\d{2}))?\s*(?:o'?clock|oclock)?\b", low)
        if m:
            hour, minute = int(m.group(1)), int(m.group(2) or 0)
            if hour <= 12:
                ambiguous_hour = True  # could be am or pm
            else:
                meridiem = "p"
    if meridiem == "a" and hour == 12:
        hour = 0
    elif meridiem == "p" and hour != 12:
        hour += 12

    if hour is not None:
        result["has_time"] = True
        result["time_str"] = f"{hour}:{minute:02d}"

    if not date_found and hour is None:
        return result

    # Build datetime
    if base_date is None:
        base_date = now.date()
    try:
        due = datetime.combine(base_date, datetime.min.time()).replace(hour=hour if hour is not None else 9, minute=minute or 0)
    except ValueError:
        return result

    # If no explicit date and time already passed today, roll to tomorrow
    if not date_found and due < now:
        due += timedelta(days=1)

    result["matched"] = True
    result["due_at"] = due.isoformat()
    if ambiguous_hour:
        result["ambiguous"] = "am_pm"
        result["needs_clarification"] = True
    return result


# ---------------- sessions / clarification state ----------------

_sessions: dict[str, dict] = {}


def get_session(sid: str) -> dict:
    s = _sessions.get(sid)
    if s is None:
        s = {"history": [], "pending": None, "last_topic": None}
        _sessions[sid] = s
    return s


def clear_session(sid: str):
    _sessions.pop(sid, None)


def _reply(text: str, intent="general", lang="en", confidence=1.0, **kw):
    out = {
        "reply": text,
        "intent": intent,
        "detected_language": lang,
        "confidence": round(confidence, 2),
        "needs_clarification": False,
        "clarification": None,
        "pending_action": None,
        "data": None,
    }
    out.update(kw)
    return out


# ---------------- intent handlers ----------------

_WEATHER_RE = re.compile(r"\b(weather|mausam|havaman|వాతావరణం|வானிலை|rain|barish|तूफ़ान|inciperukal)\b", re.I)
_REMIND_CREATE_RE = re.compile(r"\b(remind|reminder|yaad|याद|గుర్తు|நினைவூட்டு|நினைவு)\b", re.I)
_TASK_RE = re.compile(r"\b(tasks?|to-?dos?|काम|పని|பணி|assigned|assignment)\b", re.I)
_TRANSLATE_REQ_RE = re.compile(r"\b(translate|translation|meaning in|का matlab|అర్థం|அர்த்தம்)\b", re.I)
_GREETING_RE = re.compile(r"^\s*(hi|hello|hey|namaste|namaskar|hola|வணக்கம்|నమస్కారం|नमस्ते|हैलो)\b[!. ]*$", re.I)

# ---- open-app / open-website commands ----
_APPS = {
    "google maps": "https://maps.google.com", "maps": "https://maps.google.com",
    "youtube": "https://www.youtube.com", "google": "https://www.google.com",
    "gmail": "https://mail.google.com", "google mail": "https://mail.google.com",
    "spotify": "https://open.spotify.com", "whatsapp": "https://web.whatsapp.com",
    "instagram": "https://www.instagram.com", "facebook": "https://www.facebook.com",
    "messenger": "https://www.messenger.com", "twitter": "https://x.com",
    "linkedin": "https://www.linkedin.com", "netflix": "https://www.netflix.com",
    "chatgpt": "https://chatgpt.com", "github": "https://github.com",
    "wikipedia": "https://www.wikipedia.org", "amazon": "https://www.amazon.in",
    "flipkart": "https://www.flipkart.com", "notion": "https://www.notion.so",
    "calendar": "https://calendar.google.com", "drive": "https://drive.google.com",
    "photos": "https://photos.google.com", "hotstar": "https://www.hotstar.com",
    "paytm": "https://paytm.com", "phonepe": "https://www.phonepe.com",
    "zoom": "https://zoom.us", "meet": "https://meet.google.com",
    "docs": "https://docs.google.com", "sheets": "https://sheets.google.com",
}
_APP_OPEN_RE = re.compile(
    r"(?i)\b(open|launch|start|khol|kholo|kholna|chalu|chalao|chala|go to|goto|visit|show me|dikha|dikhao|bulao)\b")


# Real desktop apps launched via the local /api/open endpoint.
_SYS_APPS = {
    "camera": "camera", "camera app": "camera",
    "chrome": "chrome", "google chrome": "chrome",
    "edge": "edge", "microsoft edge": "edge",
    "calculator": "calculator", "calc": "calculator",
    "notepad": "notepad", "notes app": "notepad",
    "file explorer": "files", "files": "files", "explorer": "files",
    "settings": "settings", "pc settings": "settings",
    "paint": "paint", "ms paint": "paint",
    "terminal": "terminal", "powershell": "terminal", "command prompt": "terminal",
    "whatsapp desktop": "whatsapp", "whatsapp app": "whatsapp",
    "spotify app": "spotify", "spotify desktop": "spotify",
    "downloads": "downloads", "downloads folder": "downloads",
    "documents": "documents", "documents folder": "documents",
    "desktop": "desktop folder", "pictures folder": "pictures",
    "pictures": "pictures", "music folder": "music folder",
    "videos folder": "videos", "videos": "videos",
}


def _handle_app_open(message: str, lang: str) -> dict | None:
    low = message.lower()
    # desktop apps first (more specific intent than websites)
    for name in sorted(_SYS_APPS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", low):
            return _reply(f"Opening {name} for you.", intent="app_open", lang=lang,
                          confidence=0.95,
                          data={"open_app": _SYS_APPS[name], "app": name})
    for name in sorted(_APPS, key=len, reverse=True):
        if re.search(rf"\b{re.escape(name)}\b", low):
            return _reply(f"Opening {name} for you.", intent="app_open", lang=lang,
                          confidence=0.95,
                          data={"open_url": _APPS[name], "app": name})
    return None


def _ask_llm(message: str, lang: str, history: list[dict]) -> str:
    msgs = [{"role": h["role"], "content": h["content"]} for h in history[-10:]]
    msgs.append({"role": "user", "content": message})
    return llm.chat(msgs).strip()


def _clarify(session: dict, question: str, pending: dict, lang: str) -> dict:
    session["pending"] = pending
    return _reply(question, intent=pending.get("intent", "clarify"), lang=lang,
                  confidence=0.4, needs_clarification=True, clarification=question)


def _handle_pending(session: dict, message: str, lang: str) -> dict | None:
    """If a clarification is pending, resolve it."""
    pending = session.get("pending")
    if not pending:
        return None
    kind = pending.get("kind")
    low = message.lower().strip()

    if kind == "reminder_time":
        # resolve am/pm ambiguity
        if re.search(r"\b(am|a\.m\.|subah|सुबह|ఉదయం|காலை)\b", low):
            mer = "am"
        elif re.search(r"\b(pm|p\.m\.|sham|शाम|సాయంత్రం|மாலை)\b", low):
            mer = "pm"
        elif low in ("1", "2", "morning", "evening"):
            mer = "am" if low in ("1", "morning") else "pm"
        else:
            # treat the whole reply as the time answer
            parsed = parse_datetime(message)
            if parsed["has_time"] and parsed["due_at"]:
                return _create_reminder(session, pending["title"], parsed["due_at"], lang)
            session["pending"] = None
            return None  # let the message be processed normally
        parsed = parse_datetime(pending["raw_text"])
        if parsed["due_at"]:
            dt = datetime.fromisoformat(parsed["due_at"])
            h = dt.hour % 12 or 12
            if mer == "am":
                new_h = 0 if h == 12 else h
            else:
                new_h = 12 if h == 12 else h + 12
            dt = dt.replace(hour=new_h)
            return _create_reminder(session, pending["title"], dt.isoformat(), lang)
        session["pending"] = None
        return None

    if kind == "reminder_time_missing":
        parsed = parse_datetime(message)
        if parsed["has_time"]:
            # keep the date from the original request if the reply only gave a time
            orig = parse_datetime(pending.get("raw_text", ""))
            if parsed["has_date"] or not orig["has_date"]:
                due_at = parsed["due_at"]
            else:
                # merge: original date + new time
                od = datetime.fromisoformat(orig["due_at"]).date()
                nt = datetime.fromisoformat(parsed["due_at"])
                merged = datetime.combine(od, nt.time())
                if merged < datetime.now() and orig["date_str"] in ("today", "aaj", "இன்று", "ఈ రోజు"):
                    merged += timedelta(days=1)
                due_at = merged.isoformat()
            return _create_reminder(session, pending["title"], due_at, lang)
        session["pending"] = None
        return None

    if kind == "confirm_action":
        if re.search(r"\b(yes|yeah|yep|sure|ok|okay|confirm|haan|ha|ji|ठीक|சரி|సరే|go ahead|do it)\b", low):
            return _execute_confirmed(session, pending, lang)
        session["pending"] = None
        return _reply(pending.get("cancel_reply", "Okay, cancelled."), lang=lang)

    if kind == "weather_location":
        # user provided a location — unless they changed the subject entirely
        if re.search(r"[?]", message) or re.match(r"(?i)^\s*(what|who|why|how|explain|tell me|actually|instead)\b", message.strip()):
            session["pending"] = None
            return None
        return _handle_weather(session, message, lang, forced_location=message.strip())

    session["pending"] = None
    return None


def _execute_confirmed(session: dict, pending: dict, lang: str) -> dict:
    action = pending.get("action")
    if action == "delete_reminder":
        rid = pending["id"]
        ok = db.delete_reminder(rid)
        session["pending"] = None
        return _reply(
            f"Done — reminder #{rid} deleted." if ok else f"Reminder #{rid} was not found.",
            intent="reminder_delete", lang=lang, confidence=0.95,
        )
    if action == "delete_task":
        tid = pending["id"]
        ok = db.delete_task(tid)
        session["pending"] = None
        return _reply(
            f"Done — task #{tid} deleted." if ok else f"Task #{tid} was not found.",
            intent="task_delete", lang=lang, confidence=0.95,
        )
    if action == "clear_history":
        session["history"] = []
        db.set_setting(f"history_cleared_{session.get('sid','')}", "1")
        session["pending"] = None
        return _reply("Conversation history cleared.", intent="clear", lang=lang)
    session["pending"] = None
    return _reply("Cancelled.", lang=lang)


def _create_reminder(session: dict, title: str, due_at: str, lang: str):
    title = title.strip() or "Reminder"
    try:
        rem = db.add_reminder(title, due_at)
        session["pending"] = None
        dt = datetime.fromisoformat(due_at)
        pretty = dt.strftime("%d %b %Y, %I:%M %p")
        return _reply(
            f"Reminder set: \"{title}\" on {pretty}.",
            intent="reminder_create", lang=lang, confidence=0.9,
            data={"reminder": rem},
        )
    except Exception as e:
        return _reply(f"Sorry, I couldn't save the reminder: {e}", intent="reminder_create", lang=lang, confidence=0.3)


def _handle_reminder(session: dict, message: str, lang: str) -> dict:
    low = message.lower()
    # list
    if re.search(r"\b(list|show|what|kya| enumerable|bangaru|చూపు|ப|பட்டியல்|ennae)\b", low) and not _REMIND_CREATE_RE.search(message):
        pass
    if re.search(r"\b(my )?reminders?\b", low) and re.search(r"\b(list|show|what|any|have|today|upcoming|kya|kanuga|చూపు|chartum|என்ன)\b", low):
        rems = db.list_reminders()
        if not rems:
            return _reply("You have no upcoming reminders.", intent="reminder_list", lang=lang)
        lines = []
        for r in rems[:10]:
            dt = datetime.fromisoformat(r["due_at"])
            lines.append(f"• {r['title']} — {dt.strftime('%d %b, %I:%M %p')} (id {r['id']})")
        return _reply("Your reminders:\n" + "\n".join(lines), intent="reminder_list", lang=lang, data={"reminders": rems})

    # delete
    m = re.search(r"\b(?:delete|remove|cancel)\b.*?\b(?:reminder\s*)?#?(\d+)\b", low)
    if m:
        rid = int(m.group(1))
        rem = db.get_reminder(rid)
        if not rem:
            return _reply(f"I couldn't find reminder #{rid}.", intent="reminder_delete", lang=lang, confidence=0.3)
        session["pending"] = {
            "kind": "confirm_action", "action": "delete_reminder", "id": rid,
            "cancel_reply": "Okay, I won't delete it.",
        }
        return _reply(f"Delete reminder \"{rem['title']}\"? Please confirm.", intent="reminder_delete",
                      lang=lang, needs_clarification=True, confidence=0.6,
                      pending_action={"action": "delete_reminder", "id": rid})

    # create — extract title and time
    parsed = parse_datetime(message)
    title = _extract_reminder_title(message)
    if not parsed["has_time"]:
        # no time at all → ask when
        session["pending"] = {"kind": "reminder_time_missing", "title": title, "raw_text": message}
        return _clarify(session,
                        f"When should I remind you about \"{title}\"? For example, \"tomorrow at 8 AM\".",
                        session["pending"], lang)
    if parsed["needs_clarification"]:
        session["pending"] = {
            "kind": "reminder_time", "title": title, "raw_text": message,
            "question": "Do you mean AM or PM?",
        }
        return _clarify(session, f"\"{title}\" — do you mean AM or PM?", session["pending"], lang)
    return _create_reminder(session, title, parsed["due_at"], lang)


def _extract_reminder_title(message: str) -> str:
    """Strip reminder verbs/time phrases to get the task title."""
    t = message
    t = re.sub(r"(?i)\b(remind me|reminder|please remind|yaad dila|ganapinchukomandi|ganapinchu|n reminded? me|set a reminder|create a reminder)\b", "", t)
    # remove time expressions
    t = re.sub(r"(?i)\b(today|tomorrow|day after tomorrow|yesterday|at|by|o'?clock|am|pm|a\.m\.|p\.m\.|on|in|\d{1,2}(:\d{2})?|monday|tuesday|wednesday|thursday|friday|saturday|sunday|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)\b", "", t)
    t = re.sub(r"[?.,!।]+", " ", t)
    t = re.sub(r"^\s*(to|for|about|ki|ke|ka)\s+", "", t.strip(), flags=re.I)
    t = re.sub(r"\s+", " ", t).strip(" -")
    return t[:120] or "Reminder"


def _handle_task(session: dict, message: str, lang: str) -> dict:
    low = message.lower()
    # complete / done
    m = re.search(r"\b(?:complete|finish|done with|mark)\b.*?\b(?:task\s*)?#?(\d+)\b", low)
    if m:
        tid = int(m.group(1))
        t = db.update_task(tid, done=1)
        return _reply(f"Marked task #{tid} as done." if t else f"Task #{tid} not found.",
                      intent="task_done", lang=lang)
    # create FIRST (before list) — "add X to today's tasks" must not hit list
    m = re.search(r"(?i)\b(?:add|put|note|create|remember)\b(.+?)\bto\b[^.?!]*\b(?:tasks?|to-?dos?|planner)\b", message)
    if m and not re.search(r"(?i)\b(list|show|what|delete|remove)\b", low):
        title = m.group(1).strip(" .,")
        prio = "high" if re.search(r"(?i)\b(urgent|important|asap|priority)\b", low) else "medium"
        due_date = None
        parsed = parse_datetime(message)
        if parsed["has_date"] and not parsed["has_time"]:
            due_date = parsed["date_str"]
        t = db.add_task(title, prio, due_date)
        return _reply(f"Added task: \"{title}\" (priority {prio}).", intent="task_create",
                      lang=lang, confidence=0.9, data={"task": t})
    # list — explicit query OR bare mention like "my tasks" / "tasks" / "pending tasks"
    is_bare = bool(re.fullmatch(r"(?i)\s*(my |pending |today'?s? |the )?tasks?\s*[?.!]?\s*", message))
    if (is_bare or re.search(r"\b(my |pending |today'?s? |do i )?tasks?\b", low)) and re.search(
            r"\b(list|show|what|any|have|today|pending|do i|need|ennae|irukka|చూపు|irukku|konna)\b", low) or is_bare:
        tasks = db.list_tasks()
        if not tasks:
            return _reply("You have no pending tasks.", intent="task_list", lang=lang)
        lines = []
        for t in tasks[:15]:
            pr = {"high": "!", "medium": "•", "low": "○"}[t["priority"]]
            due = f" (due {t['due_date']})" if t["due_date"] else ""
            lines.append(f"{pr} {t['title']}{due} (id {t['id']})")
        return _reply("Your tasks:\n" + "\n".join(lines), intent="task_list", lang=lang, data={"tasks": tasks})
    # delete
    m = re.search(r"\b(?:delete|remove)\b.*?\b(?:task\s*)?#?(\d+)\b", low)
    if m:
        tid = int(m.group(1))
        t = next((x for x in db.list_tasks(True) if x["id"] == tid), None)
        if not t:
            return _reply(f"Task #{tid} not found.", intent="task_delete", lang=lang, confidence=0.3)
        session["pending"] = {
            "kind": "confirm_action", "action": "delete_task", "id": tid,
            "cancel_reply": "Okay, task kept.",
        }
        return _reply(f"Delete task \"{t['title']}\"? Please confirm.", intent="task_delete",
                      lang=lang, needs_clarification=True, confidence=0.6,
                      pending_action={"action": "delete_task", "id": tid})
    # implicit task add: "remember to X" without keyword
    if re.search(r"(?i)\b(add|remember)\b", low) and re.search(r"(?i)\b(today'?s?|tomorrow|task)\b", low):
        m2 = re.search(r"(?i)\b(?:add|remember)\b\s+(.+?)(?:\s+to\b|\s+for\b|$)", message)
        if m2:
            title = m2.group(1).strip(" .,")
            t = db.add_task(title)
            return _reply(f"Added task: \"{title}\".", intent="task_create", lang=lang, confidence=0.85, data={"task": t})
    return _reply("", intent="task_unknown", lang=lang, confidence=0.1)


def _handle_daily_summary(session: dict, lang: str) -> dict:
    tasks = db.list_tasks()
    rems = db.list_reminders()
    if not tasks and not rems:
        return _reply("You have no tasks or reminders scheduled. Want to add something?",
                      intent="summary", lang=lang)
    lines = ["Here's your day:"]
    for t in tasks[:8]:
        due = f" (due {t['due_date']})" if t["due_date"] else ""
        lines.append(f"• Task: {t['title']}{due}")
    for r in rems[:8]:
        dt = datetime.fromisoformat(r["due_at"])
        lines.append(f"• Reminder: {r['title']} at {dt.strftime('%I:%M %p')}")
    return _reply("\n".join(lines), intent="summary", lang=lang,
                  data={"tasks": tasks, "reminders": rems})


_DAILY_SUMMARY_RE = re.compile(
    r"\b(what do i need to do|my (day|schedule|plan|agenda)|daily (summary|plan|schedule)|"
    r"today'?s (plan|schedule|agenda|to-?do)|what'?s on my plate)\b", re.I)


def _handle_weather(session: dict, message: str, lang: str, forced_location: str | None = None) -> dict:
    # Extract location: text after "in/at/for" or the pending reply
    loc = forced_location
    if not loc:
        # Hinglish patterns: "Patna ka mausam", "Delhi mein mausam", "Chennai lo weather"
        m = re.search(r"(?i)\b([A-Za-z\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F][A-Za-z\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F .'-]{1,40}?)\s+(?:ka|ki|ke|mein|lo|ki|ku|da)\s+(?:mausam|havaman|mousam|/weather|வானிலை|వాతావరణం)", message)
        if not m:
            m = re.search(r"(?i)\b(?:weather|mausam|havaman|వాతావరణం|வானிலை)\s+(?:in|at|for|of)\s+([a-zA-Z\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F .'-]+?)(?:\s+(?:today|tomorrow|now|like|kaisa|esa|ela|raagaa|essa|ki|ka)\b|[?.,!]|$)", message)
        if m:
            loc = m.group(1).strip()
        else:
            m = re.search(r"(?i)\b(?:in|at|for|of)\s+([a-zA-Z\u0900-\u097F\u0B80-\u0BFF\u0C00-\u0C7F .'-]+?)(?:\s+(?:today|tomorrow|now|weather|mausam|havaman|ra|ki|ka|da|nu|eday|monna|kurchi|konchem|meeru)\b|[?.,!]|$)", message)
            if m:
                loc = m.group(1).strip()
            if not loc:
                # try the tail of the message after weather keyword
                m2 = re.search(r"(?i)(?:weather|mausam|havaman|వాతావరణం|வானிலை)\s+(?:in|at|for)?\s*(.+)$", message)
                if m2:
                    loc = re.sub(r"(?i)\b(today|tomorrow|now|like|kaisa|esa|ela|raagaa|essa)\b.*$", "", m2.group(1)).strip(" .,")
    if not loc or len(loc) < 2:
        session["pending"] = {"kind": "weather_location"}
        return _clarify(session, "Which city or location should I check the weather for?",
                        session["pending"], lang)
    # strip leading filler/temporal words from extracted location
    loc = re.sub(r"(?i)^\s*(aaj|aj|today|tomorrow|abhi|now|please|batao|tell me|check|ka|ki|ke|kaunsa|konsa|enaku|kku|ki)\s+", "", loc).strip(" .,")
    try:
        w = weather.get_weather(location=loc)
        desc = weather.describe_weather(w, lang if lang in ("en", "hi", "ta", "te", "ur", "bn") else "hinglish")
        rain = w.get("tomorrow_rain_probability")
        extra = f" Tomorrow there's a {rain}% chance of rain." if rain is not None else ""
        return _reply(desc + extra, intent="weather", lang=lang, confidence=0.9, data={"weather": w})
    except ValueError as e:
        if "Location required" in str(e) or "Could not find" in str(e):
            session["pending"] = {"kind": "weather_location"}
            return _clarify(session, f"I couldn't find \"{loc}\". Which city did you mean?",
                            session["pending"], lang)
        return _reply("Sorry, the weather service is unavailable right now.", intent="weather", lang=lang, confidence=0.2)
    except Exception:
        return _reply("Sorry, I couldn't fetch the weather right now. Please try again.", intent="weather", lang=lang, confidence=0.2)


def _handle_translate(session: dict, message: str, lang: str) -> dict | None:
    """'translate X to Hindi' / 'X in Tamil' / 'X का matlab in English'."""
    m = re.search(r"(?i)translate\s+(.+?)\s+(?:to|into|in)\s+(english|hindi|tamil|telugu|urdu|bengali|hinglish)\b", message)
    if not m:
        m = re.search(r"(?i)(.+?)\s+(?:in|into)\s+(english|hindi|tamil|telugu|urdu|bengali)\b", message)
    if not m:
        return None
    text, target_name = m.group(1).strip(), m.group(2).lower()
    target = {"english": "en", "hindi": "hi", "tamil": "ta", "telugu": "te", "urdu": "ur", "bengali": "bn", "hinglish": "hinglish"}[target_name]
    if target == "hinglish":
        target = "hi"
    # detect source language of the quoted text
    source = detect_language(text)
    if source == target:
        return _reply(f"That's already in {target_name}.", intent="translate", lang=lang)
    from . import translate as tr
    try:
        res = tr.translate(text, source, target)
        return _reply(res["translated_text"], intent="translate", lang=lang,
                      confidence=res.get("confidence", 0.8), data={"translation": res})
    except Exception:
        return _reply("Sorry, translation failed. Please try again.", intent="translate", lang=lang, confidence=0.2)


# ---- PC control commands (volume, media, power, screenshot, close app) ----
_PC_ACTIONS = [
    (r"\bvolume up\b|\bawaaz (?:ko )?(?:badha|tez|upar)\b", "volume_up", "Turning the volume up."),
    (r"\bvolume down\b|\bawaaz (?:ko )?(?:kam|niche|hata|down)\b", "volume_down", "Turning the volume down."),
    (r"\bmute\b|\bsilent\b|\bawaaz band\b", "mute", "Muting the volume."),
    (r"\bnext (?:song|track|video|episode)\b", "next_track", "Skipping to the next track."),
    (r"\b(?:previous|back|last) (?:song|track|video|episode)\b", "previous_track", "Going back to the previous track."),
    (r"\b(?:play|pause|resume)\b.{0,20}\b(?:music|song|video|media)\b|\b(?:play|pause) (?:music|media)\b", "play_pause", "Toggling play/pause."),
    (r"\bscreenshot\b|\bscreen shot\b", "screenshot", "Taking a screenshot — saved to Pictures\\Screenshots."),
    (r"\bbrightness up\b|\bscreen (?:ko )?(?:bright|tez)\b|\bbrightness (?:badha|tez)\b", "brightness_up", "Increasing screen brightness."),
    (r"\bbrightness down\b|\bscreen (?:ko )?(?:dim|kam)\b|\bbrightness (?:kam|hata)\b", "brightness_down", "Decreasing screen brightness."),
    (r"\block (?:the )?(?:pc|computer|screen|laptop)\b|\bscreen lock\b|\block kar\b", "lock", "Locking your PC."),
    (r"\bshutdown\b|\bshut ?down\b|\bsystem off\b|\bpc band\b|\bcomputer band\b", "shutdown", "Shutting down your PC in 60 seconds — you can cancel with 'shutdown /a'."),
    (r"\brestart\b|\breboot\b", "restart", "Restarting your PC in 60 seconds."),
    (r"\bsleep mode\b|\bput (?:the )?(?:pc|computer) to sleep\b|\bsleep kar\b", "sleep", "Putting your PC to sleep."),
]
_PC_NEEDS_CONFIRM = {"shutdown", "restart", "sleep"}
_PC_RE = re.compile(
    r"(?i)\b(volume|awaaz|brightness|screen ?lock|\block\b|screenshot|shutdown|shut ?down|restart|reboot|sleep|play|pause|mute|silent|next|previous|close)\b")
_CLOSE_NAME_MAP = {
    "chrome": "chrome", "google chrome": "chrome", "edge": "edge",
    "microsoft edge": "edge", "notepad": "notepad", "calculator": "calculator",
    "calc": "calculator", "spotify": "spotify", "whatsapp": "whatsapp",
    "paint": "paint", "terminal": "terminal", "cmd": "cmd",
}


def _handle_pc(session: dict, message: str, lang: str) -> dict | None:
    low = message.lower()
    # close <app>
    m = re.search(r"(?i)\bclose\s+(?:the\s+|my\s+)?([a-zA-Z ]+?)\s*$", message)
    if m:
        name = m.group(1).strip()
        for k in sorted(_CLOSE_NAME_MAP, key=len, reverse=True):
            if name == k or name.startswith(k):
                return _reply(f"Closing {k}.", intent="system_control", lang=lang,
                              confidence=0.9, data={"close_app": _CLOSE_NAME_MAP[k]})
        return None
    for pat, action, text in _PC_ACTIONS:
        if re.search(pat, low):
            if action in _PC_NEEDS_CONFIRM:
                session["pending_control"] = action
                return _reply(f"{text} Confirm to proceed?", intent="system_control", lang=lang,
                              confidence=0.9, data={"control": action, "needs_confirm": True})
            return _reply(text, intent="system_control", lang=lang,
                          confidence=0.9, data={"control": action})
    return None


def _looks_like_grammar_correction(message: str) -> bool:
    """Detect 'correct my English' requests or obvious learner sentences."""
    low = message.lower()
    if re.search(r"(?i)\b(correct|fix|right)\b.*\b(english|grammar|sentence|it)\b", low):
        return True
    # common learner error patterns
    learner_patterns = [
        r"\bi am go\b", r"\bi is\b", r"\bhe go\b", r"\bshe go\b", r"\bthey was\b",
        r"\bi have went\b", r"\bi did went\b", r"\bmore better\b", r"\bpeoples\b",
        r"\bi am agree\b", r"\bcan you to\b", r"\bi am knowing\b",
    ]
    return any(re.search(p, low) for p in learner_patterns)


def process_message(session_id: str, message: str, preferred_lang: str | None = None) -> dict:
    session = get_session(session_id)
    session["sid"] = session_id
    lang = preferred_lang or detect_language(message)
    if lang not in SUPPORTED_LANGUAGES and lang != "hinglish":
        lang = "en"

    # 1) pending clarification takes priority
    pending_result = _handle_pending(session, message, lang)
    if pending_result:
        session["history"].append({"role": "user", "content": message})
        session["history"].append({"role": "assistant", "content": pending_result["reply"]})
        return pending_result

    # 1b) pending destructive-action confirmation (shutdown/restart/sleep)
    pend_ctrl = session.pop("pending_control", None)
    if pend_ctrl:
        low = message.lower().strip()
        if re.search(r"(?i)^(confirm|yes|haan|ha|sure|ok(ay)?|go ahead|theek hai)\b", low):
            verb = {"shutdown": "Shutting down", "restart": "Restarting", "sleep": "Sleeping"}[pend_ctrl]
            return _reply(f"{verb} your PC now.", intent="system_control", lang=lang,
                          confidence=0.95, data={"control": pend_ctrl})
        if re.search(r"(?i)^(cancel|no|nahi|mat|stop)\b", low):
            return _reply("Okay, cancelled — nothing was changed.", intent="system_control", lang=lang)
        session["pending_control"] = pend_ctrl  # unrelated message — keep waiting? restore and continue

    # 2) intent routing
    result: dict | None = None
    pc_result = _handle_pc(session, message, lang) if _PC_RE.search(message) else None

    if _GREETING_RE.match(message.strip()) and len(message.split()) <= 4:
        result = _reply(f"Hello! How can I help you today?", intent="greeting", lang=lang)

    elif _APP_OPEN_RE.search(message) and _handle_app_open(message, lang):
        result = _handle_app_open(message, lang)

    elif pc_result is not None:
        result = pc_result

    elif _TRANSLATE_REQ_RE.search(message):
        result = _handle_translate(session, message, lang)
        if result is None and re.search(r"(?i)\btranslate\b", message):
            result = _reply("What would you like me to translate, and into which language?", intent="translate", lang=lang, needs_clarification=True, confidence=0.4)

    elif _DAILY_SUMMARY_RE.search(message):
        result = _handle_daily_summary(session, lang)

    elif _WEATHER_RE.search(message):
        result = _handle_weather(session, message, lang)

    elif _REMIND_CREATE_RE.search(message) or re.search(r"(?i)\bremind\b", message):
        if re.search(r"(?i)\b(list|show|what|any|delete|remove|cancel)\b", message.lower()) and not re.search(r"(?i)\b(remind me|reminder for|set)\b", message.lower()):
            result = _handle_reminder(session, message, lang)
        else:
            result = _handle_reminder(session, message, lang)

    elif _TASK_RE.search(message) or re.search(r"(?i)\b(add|task)\b", message):
        result = _handle_task(session, message, lang)
        if result["intent"] == "task_unknown":
            result = None  # fall through to LLM

    elif _looks_like_grammar_correction(message):
        session["last_topic"] = "language_learning"
        try:
            out = llm.ask(
                f"The user is practicing English. Correct this sentence and give a very brief explanation in {lang if lang in ('en','hi','ta','te','ur','bn') else 'Hinglish'}:\n\n\"{message}\"",
                system="You are an English tutor. Be brief and encouraging.",
            )
            result = _reply(out.strip(), intent="grammar", lang=lang, confidence=0.9)
        except Exception:
            result = _reply("I couldn't process that right now.", intent="grammar", lang=lang, confidence=0.3)

    # document-context questions are routed by endpoint, not here

    if result is None:
        # general QA via LLM
        try:
            history = session["history"][-10:]
            out = _ask_llm(message, lang, history)
            conf = 0.85
            # low-confidence fallback: empty/echo reply
            if not out or out.strip().lower() == message.strip().lower():
                conf = 0.4
            result = _reply(out.strip(), intent="qa", lang=lang, confidence=conf)
        except Exception:
            result = _reply(
                "I'm having trouble reaching the AI service right now. Please try again in a moment.",
                intent="qa", lang=lang, confidence=0.2,
            )

    # 3) record history
    session["history"].append({"role": "user", "content": message})
    session["history"].append({"role": "assistant", "content": result["reply"]})
    # keep history bounded
    if len(session["history"]) > 40:
        session["history"] = session["history"][-40:]
    return result
