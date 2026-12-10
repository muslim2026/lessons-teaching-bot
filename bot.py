#!/usr/bin/env python3
"""Lessons teaching bot: a ready (non-AI) Telegram bot.

It walks a learner through lessons part by part. For every part it sends a full
written explanation, the voice explanation, then a short easy quiz. All content is
pre-written in content/*.json and audio/ files. Nothing is generated at runtime.

Only the Python standard library is used. Long polling, one process only.
Environment: BOT_TOKEN (required), DATA_DIR (default ./data).
"""
import glob
import json
import logging
import mimetypes
import os
import random
import signal
import sqlite3
import sys
import time
import urllib.error
import urllib.request
import uuid

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONTENT_DIR = os.path.join(BASE_DIR, "content")
AUDIO_DIR = os.path.join(BASE_DIR, "audio")
MAX_TEXT = 3800

log = logging.getLogger("lessons-teaching-bot")


# ---------------------------------------------------------------- content
def load_catalog(content_dir=CONTENT_DIR):
    """Return (subjects, lessons, finals). subjects: list from catalog.json with each lesson's
    'ready' flag; lessons: dict id -> full lesson content for authored lessons; finals:
    optional final-quiz sets merged from content/finals/*.json (one file per subject,
    each {'lessons':{}, 'axes':[], 'subjects':{}}; kept small so the web editor can manage them)."""
    with open(os.path.join(content_dir, "catalog.json"), encoding="utf-8") as f:
        subjects = json.load(f)["subjects"]
    lessons = {}
    for s in subjects:
        for l in s["lessons"]:
            l["ready"] = False
            if l.get("file"):
                with open(os.path.join(content_dir, l["file"]), encoding="utf-8") as f:
                    lessons[l["id"]] = json.load(f)
                l["ready"] = True
    finals = {"lessons": {}, "axes": [], "subjects": {}}
    finals_dir = os.path.join(content_dir, "finals")
    if os.path.isdir(finals_dir):
        for name in sorted(os.listdir(finals_dir)):
            if not name.endswith(".json"):
                continue
            with open(os.path.join(finals_dir, name), encoding="utf-8") as f:
                fq = json.load(f)
            finals["lessons"].update(fq.get("lessons", {}))
            finals["axes"].extend(fq.get("axes", []))
            finals["subjects"].update(fq.get("subjects", {}))
    return subjects, lessons, finals


def split_text(paragraphs, limit=MAX_TEXT):
    """Group paragraphs into messages under the Telegram size limit."""
    chunks, cur = [], ""
    for p in paragraphs:
        while len(p) > limit:  # a single very long paragraph
            cut = p.rfind(" ", 0, limit)
            cut = cut if cut > 0 else limit
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(p[:cut])
            p = p[cut:].lstrip()
        add = p if not cur else cur + "\n\n" + p
        if len(add) > limit:
            chunks.append(cur)
            cur = p
        else:
            cur = add
    if cur:
        chunks.append(cur)
    return chunks


# ---------------------------------------------------------------- storage
class Store:
    def __init__(self, path):
        d = os.path.dirname(path)
        if d:
            os.makedirs(d, exist_ok=True)
        self.db = sqlite3.connect(path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(
            """
            CREATE TABLE IF NOT EXISTS users(
              user_id INTEGER PRIMARY KEY, first_seen REAL, last_seen REAL);
            CREATE TABLE IF NOT EXISTS quiz_state(
              user_id INTEGER, lesson TEXT, part INTEGER,
              attempt INTEGER, next_q INTEGER, score INTEGER,
              PRIMARY KEY(user_id, lesson, part));
            CREATE TABLE IF NOT EXISTS results(
              user_id INTEGER, lesson TEXT, part INTEGER,
              best INTEGER, total INTEGER, attempts INTEGER,
              PRIMARY KEY(user_id, lesson, part));
            CREATE TABLE IF NOT EXISTS position(
              user_id INTEGER PRIMARY KEY, lesson TEXT, part INTEGER);
            CREATE TABLE IF NOT EXISTS audio_cache(
              key TEXT PRIMARY KEY, file_id TEXT);
            """
        )
        self.db.commit()

    def touch_user(self, uid):
        now = time.time()
        self.db.execute(
            "INSERT INTO users(user_id, first_seen, last_seen) VALUES(?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET last_seen=excluded.last_seen",
            (uid, now, now),
        )
        self.db.commit()

    def start_quiz(self, uid, lesson, part):
        row = self.db.execute(
            "SELECT attempt FROM quiz_state WHERE user_id=? AND lesson=? AND part=?",
            (uid, lesson, part),
        ).fetchone()
        attempt = (row[0] + 1) if row else 1
        self.db.execute(
            "INSERT OR REPLACE INTO quiz_state VALUES(?,?,?,?,?,?)",
            (uid, lesson, part, attempt, 0, 0),
        )
        self.db.commit()

    def quiz_state(self, uid, lesson, part):
        row = self.db.execute(
            "SELECT next_q, score FROM quiz_state WHERE user_id=? AND lesson=? AND part=?",
            (uid, lesson, part),
        ).fetchone()
        return row

    def record_answer(self, uid, lesson, part, correct):
        self.db.execute(
            "UPDATE quiz_state SET next_q=next_q+1, score=score+? "
            "WHERE user_id=? AND lesson=? AND part=?",
            (1 if correct else 0, uid, lesson, part),
        )
        self.db.commit()

    def finish_quiz(self, uid, lesson, part, score, total):
        row = self.db.execute(
            "SELECT best, attempts FROM results WHERE user_id=? AND lesson=? AND part=?",
            (uid, lesson, part),
        ).fetchone()
        if row:
            best = max(row[0], score)
            self.db.execute(
                "UPDATE results SET best=?, total=?, attempts=? "
                "WHERE user_id=? AND lesson=? AND part=?",
                (best, total, row[1] + 1, uid, lesson, part),
            )
        else:
            self.db.execute(
                "INSERT INTO results VALUES(?,?,?,?,?,?)",
                (uid, lesson, part, score, total, 1),
            )
        self.db.commit()

    def results(self, uid, lesson):
        rows = self.db.execute(
            "SELECT part, best, total, attempts FROM results "
            "WHERE user_id=? AND lesson=? ORDER BY part",
            (uid, lesson),
        ).fetchall()
        return {r[0]: r[1:] for r in rows}

    def set_position(self, uid, lesson, part):
        self.db.execute("INSERT OR REPLACE INTO position VALUES(?,?,?)", (uid, lesson, part))
        self.db.commit()

    def get_position(self, uid):
        return self.db.execute("SELECT lesson, part FROM position WHERE user_id=?", (uid,)).fetchone()

    def clear_position(self, uid):
        self.db.execute("DELETE FROM position WHERE user_id=?", (uid,))
        self.db.commit()

    def get_file_id(self, key):
        r = self.db.execute("SELECT file_id FROM audio_cache WHERE key=?", (key,)).fetchone()
        return r[0] if r else None

    def set_file_id(self, key, file_id):
        self.db.execute("INSERT OR REPLACE INTO audio_cache VALUES(?,?)", (key, file_id))
        self.db.commit()


# ---------------------------------------------------------------- telegram
class TelegramError(Exception):
    pass


class Telegram:
    def __init__(self, token, timeout=60):
        self.token = token
        self.base = "https://api.telegram.org/bot%s/" % token
        self.timeout = timeout

    def _redact(self, text):
        return str(text).replace(self.token, "<token>")

    def call(self, method, params=None, files=None, timeout=None):
        params = params or {}
        if files:
            body, ctype = self._multipart(params, files)
        else:
            body = json.dumps(params).encode("utf-8")
            ctype = "application/json"
        req = urllib.request.Request(self.base + method, data=body, headers={"Content-Type": ctype})
        try:
            with urllib.request.urlopen(req, timeout=timeout or self.timeout) as r:
                data = json.loads(r.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            try:
                data = json.loads(e.read().decode("utf-8"))
            except Exception:
                raise TelegramError("%s: HTTP %s" % (method, e.code))
        except Exception as e:
            raise TelegramError("%s: %s" % (method, self._redact(e)))
        if not data.get("ok"):
            raise TelegramError("%s: %s" % (method, data.get("description", "error")))
        return data["result"]

    @staticmethod
    def _multipart(params, files):
        boundary = uuid.uuid4().hex
        parts = []
        for k, v in params.items():
            if not isinstance(v, str):
                v = json.dumps(v)
            parts.append(
                ("--%s\r\nContent-Disposition: form-data; name=\"%s\"\r\n\r\n%s\r\n" % (boundary, k, v)).encode("utf-8")
            )
        for k, path in files.items():
            name = os.path.basename(path)
            ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
            with open(path, "rb") as f:
                data = f.read()
            parts.append(
                ("--%s\r\nContent-Disposition: form-data; name=\"%s\"; filename=\"%s\"\r\nContent-Type: %s\r\n\r\n"
                 % (boundary, k, name, ctype)).encode("utf-8") + data + b"\r\n"
            )
        parts.append(("--%s--\r\n" % boundary).encode("utf-8"))
        return b"".join(parts), "multipart/form-data; boundary=%s" % boundary


# ---------------------------------------------------------------- bot logic
def kb(rows):
    return {"inline_keyboard": [[{"text": t, "callback_data": d} for (t, d) in row] for row in rows]}


def option_order(lid, n, qi, count):
    """Display order of a question's options: a stable shuffle seeded by the question id."""
    order = list(range(count))
    random.Random("%s:%d:%d" % (lid, n, qi)).shuffle(order)
    return order


class LessonsBot:
    def __init__(self, api, store, catalog, audio_dir=AUDIO_DIR):
        self.api = api
        self.store = store
        self.subjects, self.lessons, self.finals = catalog
        self.subject_by_id = {s["id"]: s for s in self.subjects}
        self.subject_of = {l["id"]: s["id"] for s in self.subjects for l in s["lessons"]}
        self.audio_dir = audio_dir
        # Final-quiz sets, keyed by one id space: lesson ids ("sarf-1"), axis ids
        # ("sarf-a1"), subject ids ("sarf"). Each entry: {"title", "questions", "sid"}.
        self.final_sets = {}
        for lid, v in self.finals["lessons"].items():
            self.final_sets[lid] = {"title": v["title"], "questions": v["questions"],
                                    "sid": self.subject_of.get(lid, "")}
        for ax in self.finals["axes"]:
            self.final_sets[ax["id"]] = {"title": ax["title"], "questions": ax["questions"],
                                         "sid": ax["subject"]}
        for sid, v in self.finals["subjects"].items():
            self.final_sets[sid] = {"title": v["title"], "questions": v["questions"], "sid": sid}

    # -- helpers
    def send(self, chat_id, text, markup=None):
        p = {"chat_id": chat_id, "text": text}
        if markup:
            p["reply_markup"] = markup
        return self.api.call("sendMessage", p)

    def lesson_of(self, lid):
        return self.lessons.get(lid)

    def part_of(self, lesson, n):
        for p in lesson["parts"]:
            if p["id"] == n:
                return p
        return None

    def audio_files(self, lesson_id, part_id):
        base = os.path.join(self.audio_dir, lesson_id)
        files = glob.glob(os.path.join(base, "part%d.ogg" % part_id))
        files += sorted(glob.glob(os.path.join(base, "part%d_*.ogg" % part_id)))
        return files

    # -- screens
    def home(self, chat_id):
        rows = []
        for s in self.subjects:
            ready = sum(1 for l in s["lessons"] if l["ready"])
            rows.append([("%s (%d دروس)" % (s["name"], len(s["lessons"])), "S:%s" % s["id"])])
        pos = self.store.get_position(chat_id)
        if pos and self.lesson_of(pos[0]) and self.part_of(self.lesson_of(pos[0]), pos[1]):
            rows.insert(0, [("متابعة: %s، الجزء %d" % (self.lesson_of(pos[0])["title"], pos[1]), "R")])
        rows.append([("تقدمي", "PR")])
        self.send(
            chat_id,
            "أهلًا بك في بوت الدروس.\n\nاختر المادة، ثم اختر أي درس تريده وبأي ترتيب. كل درس مقسم إلى أجزاء: شرح مكتوب كامل، وشرح صوتي، ثم اختبار بسيط للتأكد من الفهم.\n\nالمواد:",
            kb(rows),
        )

    def subject_menu(self, chat_id, sid):
        s = self.subject_by_id.get(sid)
        if not s:
            return self.home(chat_id)
        rows = []
        for l in s["lessons"]:
            res = self.store.results(chat_id, l["id"]) if l["ready"] else {}
            mark = "🎧 " if l["ready"] else "🔜 "
            if l["ready"] and len(res) == len(self.lessons[l["id"]]["parts"]):
                mark = "✅ "
            rows.append([("%s%d. %s" % (mark, l["n"], l["title"]), "L:%s" % l["id"])])
        if any(l["id"] in self.final_sets for l in s["lessons"]):
            rows.append([("اختبارات المادة النهائية", "FQ:%s" % sid)])
        rows.append([("المواد", "H")])
        ready = sum(1 for l in s["lessons"] if l["ready"])
        self.send(
            chat_id,
            "%s\n\n%s\n\nعدد الدروس: %d. الجاهز الآن بالشرح الكامل والصوت والاختبار: %d (🎧). الباقي (🔜) قيد الإعداد.\n\nاختر أي درس:" % (
                s["name"], s["short"], len(s["lessons"]), ready),
            kb(rows),
        )

    def lesson_intro(self, chat_id, lid):
        sid = self.subject_of.get(lid)
        if not sid:
            return self.home(chat_id)
        s = self.subject_by_id[sid]
        lesson = self.lesson_of(lid)
        if not lesson:
            meta = next(l for l in s["lessons"] if l["id"] == lid)
            self.send(
                chat_id,
                "%s\nالدرس %d: %s\n\nشرح هذا الدرس (النص الكامل والصوت والاختبار) قيد الإعداد ولم يُضف بعد. يمكنك اختيار درس آخر من المادة." % (s["name"], meta["n"], meta["title"]),
                kb([[("دروس المادة", "S:%s" % sid)], [("المواد", "H")]]),
            )
            return
        res = self.store.results(chat_id, lid)
        rows = []
        for p in lesson["parts"]:
            mark = ""
            if p["id"] in res:
                mark = " ✅ (%d/%d)" % (res[p["id"]][0], res[p["id"]][1])
            rows.append([("%d. %s%s" % (p["id"], p["title"], mark), "P:%s:%d" % (lid, p["id"]))])
        rows.append([("دروس المادة", "S:%s" % sid), ("المواد", "H")])
        if lid in self.final_sets:
            res_f = self.store.results(chat_id, "F:" + lid)
            mark_f = ""
            if 0 in res_f:
                mark_f = " ✅ (%d/%d)" % (res_f[0][0], res_f[0][1])
            rows.insert(-1, [("الاختبار النهائي للدرس%s" % mark_f, "FS:%s" % lid)])
        self.send(chat_id, "%s\n%s\n\n%s\n\nالمصدر: %s\n\nاختر الجزء الذي تريده:" % (
            s["name"], lesson["title"], lesson["intro"], lesson["source"]), kb(rows))

    def show_part(self, chat_id, lid, n):
        lesson = self.lesson_of(lid)
        part = self.part_of(lesson, n) if lesson else None
        if not part:
            return self.home(chat_id)
        self.store.set_position(chat_id, lid, n)
        self.send(chat_id, "%s\nالجزء %d من %d\n%s" % (lesson["title"], n, len(lesson["parts"]), part["title"]))
        for chunk in split_text(part["paragraphs"]):
            self.send(chat_id, chunk)
        files = self.audio_files(lid, n)
        if files:
            self.send(chat_id, "الشرح الصوتي لهذا الجزء:")
            for path in files:
                self.send_voice(chat_id, path)
        self.send(
            chat_id,
            "إذا انتهيت من القراءة أو الاستماع، ابدأ الاختبار البسيط (%d أسئلة)." % len(part["quiz"]),
            kb(self.part_buttons(lid, n)),
        )

    def part_buttons(self, lid, n):
        """The original menu (start quiz, lesson list) unchanged, plus «السابق»/«التالي»
        for the previous/next PART of the same lesson."""
        lesson = self.lesson_of(lid)
        rows = [[("ابدأ الاختبار", "Q:%s:%d" % (lid, n))]]
        nav = []
        if self.part_of(lesson, n - 1):
            nav.append(("السابق", "V:%s:%d" % (lid, n)))
        nav.append(("التالي" if self.part_of(lesson, n + 1) else "إنهاء الدرس", "T:%s:%d" % (lid, n)))
        rows.append(nav)
        rows.append([("قائمة الدرس", "L:%s" % lid)])
        return rows

    def prev_part(self, chat_id, lid, n):
        """«السابق»: the previous part of the SAME lesson (part 1 has none)."""
        lesson = self.lesson_of(lid)
        if not lesson or not self.part_of(lesson, n - 1):
            return self.home(chat_id)
        self.show_part(chat_id, lid, n - 1)

    def next_part(self, chat_id, lid, n):
        """«التالي»: the next part of the SAME lesson; after the last part, lesson completion.
        Never moves to another lesson."""
        lesson = self.lesson_of(lid)
        if not lesson or not self.part_of(lesson, n):
            return self.home(chat_id)
        if self.part_of(lesson, n + 1):
            return self.show_part(chat_id, lid, n + 1)
        self.store.clear_position(chat_id)
        self.send(
            chat_id,
            "أنهيت جميع أجزاء درس «%s». بارك الله فيك.\n\nيمكنك العودة إلى قائمة الدرس أو اختيار درس آخر من المادة." % lesson["title"],
            kb([[("قائمة الدرس", "L:%s" % lid), ("دروس المادة", "S:%s" % self.subject_of[lid])],
                [("المواد", "H")]]),
        )

    # -- final quizzes (one per lesson, one per axis, one per subject)
    def final_quizzes_menu(self, chat_id, sid):
        """The quizzes menu of one subject: a final quiz per lesson, one per axis
        (where lessons group naturally), and one comprehensive quiz for the subject."""
        s = self.subject_by_id.get(sid)
        if not s:
            return self.home(chat_id)
        rows = []
        for ax in self.finals["axes"]:
            if ax["subject"] == sid:
                rows.append([("محور: %s" % ax["title"], "FS:%s" % ax["id"])])
        for l in s["lessons"]:
            if l["id"] in self.final_sets:
                mark = ""
                res = self.store.results(chat_id, "F:" + l["id"])
                if 0 in res:
                    mark = " ✅ (%d/%d)" % (res[0][0], res[0][1])
                rows.append([("نهائي الدرس %d: %s%s" % (l["n"], l["title"], mark), "FS:%s" % l["id"])])
        if sid in self.final_sets:
            rows.append([("الاختبار الشامل للمادة", "FS:%s" % sid)])
        rows.append([("دروس المادة", "S:%s" % sid), ("المواد", "H")])
        self.send(
            chat_id,
            "%s\nالاختبارات النهائية\n\nهذه اختبارات اختيارية أعمّ وأشمل من اختبارات الأجزاء: لكل درس اختبار نهائي، ولكل محور يجمع دروسًا متقاربة اختبار، وللمادة كلها اختبار شامل. اختر ما تريد:" % s["name"],
            kb(rows),
        )

    def final_set(self, set_id):
        return self.final_sets.get(set_id)

    def ask_final(self, chat_id, set_id, qi):
        fs = self.final_set(set_id)
        q = fs["questions"][qi]
        rows = [[(q["options"][oi], "FA:%s:%d:%d" % (set_id, qi, oi))]
                for oi in option_order("F:" + set_id, 0, qi, len(q["options"]))]
        self.send(chat_id, "%s\nسؤال %d من %d\n\n%s" % (fs["title"], qi + 1, len(fs["questions"]), q["q"]), kb(rows))

    def start_final(self, chat_id, set_id):
        fs = self.final_set(set_id)
        if not fs:
            return self.home(chat_id)
        self.store.start_quiz(chat_id, "F:" + set_id, 0)
        self.ask_final(chat_id, set_id, 0)

    def answer_final(self, chat_id, message_id, set_id, qi, oi):
        fs = self.final_set(set_id)
        st = self.store.quiz_state(chat_id, "F:" + set_id, 0)
        if not fs or st is None or st[0] != qi or qi >= len(fs["questions"]):
            return "هذا السؤال أُجيب عليه من قبل"
        q = fs["questions"][qi]
        correct = oi == q["answer"]
        self.store.record_answer(chat_id, "F:" + set_id, 0, correct)
        try:
            self.api.call("editMessageReplyMarkup",
                          {"chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}})
        except TelegramError:
            pass
        if correct:
            head = "✅ إجابة صحيحة."
        else:
            head = "❌ ليست صحيحة. الإجابة الصحيحة: %s" % q["options"][q["answer"]]
        total = len(fs["questions"])
        if qi + 1 < total:
            nxt = kb([[("السؤال التالي", "FN:%s:%d" % (set_id, qi + 1))]])
            self.send(chat_id, "%s\n\n%s" % (head, q["explain"]), nxt)
        else:
            self.send(chat_id, "%s\n\n%s" % (head, q["explain"]))
            self.finish_final(chat_id, set_id)
        return None

    def finish_final(self, chat_id, set_id):
        fs = self.final_set(set_id)
        score = self.store.quiz_state(chat_id, "F:" + set_id, 0)[1]
        total = len(fs["questions"])
        self.store.finish_quiz(chat_id, "F:" + set_id, 0, score, total)
        if score == total:
            msg = "ما شاء الله، نتيجتك %d من %d في «%s»." % (score, total, fs["title"])
        elif score >= total * 2 // 3:
            msg = "نتيجتك %d من %d في «%s». جيد، وراجع ما أخطأت فيه." % (score, total, fs["title"])
        else:
            msg = "نتيجتك %d من %d في «%s». الأفضل أن تراجع الدروس ثم تعيد الاختبار." % (score, total, fs["title"])
        sid = fs["sid"]
        rows = [[("أعد الاختبار", "FS:%s" % set_id)]]
        if sid:
            rows.append([("اختبارات المادة", "FQ:%s" % sid), ("دروس المادة", "S:%s" % sid)])
        rows.append([("المواد", "H")])
        self.send(chat_id, msg, kb(rows))

    def resume(self, chat_id):
        pos = self.store.get_position(chat_id)
        if not pos or not self.lesson_of(pos[0]) or not self.part_of(self.lesson_of(pos[0]), pos[1]):
            return self.home(chat_id)
        self.show_part(chat_id, pos[0], pos[1])

    def send_voice(self, chat_id, path):
        key = "%s:%d" % (os.path.relpath(path, self.audio_dir), os.path.getsize(path))
        fid = self.store.get_file_id(key)
        try:
            if fid:
                self.api.call("sendVoice", {"chat_id": chat_id, "voice": fid})
                return
        except TelegramError:
            pass
        res = self.api.call("sendVoice", {"chat_id": chat_id}, files={"voice": path}, timeout=180)
        try:
            self.store.set_file_id(key, res["voice"]["file_id"])
        except Exception:
            pass

    def ask(self, chat_id, lid, n, qi):
        lesson = self.lesson_of(lid)
        part = self.part_of(lesson, n)
        q = part["quiz"][qi]
        # Options are shown in a fixed shuffled order (stable per question, so a
        # re-sent question looks the same). Buttons still carry the ORIGINAL option
        # index, so answer checking is unchanged.
        rows = [[(q["options"][oi], "A:%s:%d:%d:%d" % (lid, n, qi, oi))]
                for oi in option_order(lid, n, qi, len(q["options"]))]
        self.send(chat_id, "سؤال %d من %d\n\n%s" % (qi + 1, len(part["quiz"]), q["q"]), kb(rows))

    def start_quiz(self, chat_id, lid, n):
        self.store.start_quiz(chat_id, lid, n)
        self.ask(chat_id, lid, n, 0)

    def answer(self, chat_id, message_id, lid, n, qi, oi):
        lesson = self.lesson_of(lid)
        part = self.part_of(lesson, n) if lesson else None
        st = self.store.quiz_state(chat_id, lid, n)
        if not part or st is None or st[0] != qi or qi >= len(part["quiz"]):
            return "هذا السؤال أُجيب عليه من قبل"
        q = part["quiz"][qi]
        correct = oi == q["answer"]
        self.store.record_answer(chat_id, lid, n, correct)
        try:
            self.api.call("editMessageReplyMarkup",
                          {"chat_id": chat_id, "message_id": message_id, "reply_markup": {"inline_keyboard": []}})
        except TelegramError:
            pass
        if correct:
            head = "✅ إجابة صحيحة."
        else:
            head = "❌ ليست صحيحة. الإجابة الصحيحة: %s" % q["options"][q["answer"]]
        total = len(part["quiz"])
        if qi + 1 < total:
            nxt = kb([[("السؤال التالي", "N:%s:%d:%d" % (lid, n, qi + 1))]])
            self.send(chat_id, "%s\n\n%s" % (head, q["explain"]), nxt)
        else:
            self.send(chat_id, "%s\n\n%s" % (head, q["explain"]))
            self.finish(chat_id, lid, n)
        return None

    def finish(self, chat_id, lid, n):
        lesson = self.lesson_of(lid)
        part = self.part_of(lesson, n)
        score = self.store.quiz_state(chat_id, lid, n)[1]
        total = len(part["quiz"])
        self.store.finish_quiz(chat_id, lid, n, score, total)
        if score == total:
            msg = "ما شاء الله، نتيجتك %d من %d. فهمت هذا الجزء." % (score, total)
        elif score >= 2:
            msg = "نتيجتك %d من %d. جيد، لكن راجع الأسئلة التي أخطأت فيها قبل أن تكمل." % (score, total)
        else:
            msg = "نتيجتك %d من %d. الأفضل أن تعيد قراءة الجزء أو الاستماع إليه ثم تعيد الاختبار." % (score, total)
        rows = []
        nxt = self.part_of(lesson, n + 1)
        if nxt:
            rows.append([("الجزء التالي", "P:%s:%d" % (lid, n + 1))])
        else:
            msg += "\n\nأنهيت جميع أجزاء هذا الدرس. بارك الله فيك."
            self.store.clear_position(chat_id)
        rows.append([("أعد الشرح", "P:%s:%d" % (lid, n)), ("أعد الاختبار", "Q:%s:%d" % (lid, n))])
        rows.append([("قائمة الدرس", "L:%s" % lid), ("دروس المادة", "S:%s" % self.subject_of[lid])])
        rows.append([("المواد", "H")])
        self.send(chat_id, msg, kb(rows))

    def progress(self, chat_id):
        lines = ["تقدمك:"]
        any_res = False
        for sub in self.subjects:
            for l in sub["lessons"]:
                if not l["ready"]:
                    continue
                res = self.store.results(chat_id, l["id"])
                if not res:
                    continue
                any_res = True
                lines.append("\n%s، الدرس %d: %s" % (sub["name"], l["n"], l["title"]))
                for p in self.lessons[l["id"]]["parts"]:
                    if p["id"] in res:
                        best, total, attempts = res[p["id"]]
                        lines.append("الجزء %d: أفضل نتيجة %d من %d (محاولات: %d)" % (p["id"], best, total, attempts))
                    else:
                        lines.append("الجزء %d: لم تختبر بعد" % p["id"])
        for sub in self.subjects:
            shown_head = False
            for set_id, fs in sorted(self.final_sets.items()):
                if fs["sid"] != sub["id"]:
                    continue
                res = self.store.results(chat_id, "F:" + set_id)
                if 0 not in res:
                    continue
                if not shown_head:
                    lines.append("\n%s، الاختبارات النهائية:" % sub["name"])
                    shown_head = True
                any_res = True
                best, total, attempts = res[0]
                lines.append("%s: أفضل نتيجة %d من %d (محاولات: %d)" % (fs["title"], best, total, attempts))
        if not any_res:
            lines.append("\nلم تجرِ أي اختبار بعد.")
        self.send(chat_id, "\n".join(lines), kb([[("المواد", "H")]]))

    # -- dispatch
    def handle(self, update):
        if "callback_query" in update:
            return self.handle_callback(update["callback_query"])
        msg = update.get("message")
        if not msg or msg.get("chat", {}).get("type") != "private":
            return  # private chats only
        chat_id = msg["chat"]["id"]
        self.store.touch_user(chat_id)
        text = (msg.get("text") or "").strip()
        cmd = text.split()[0].split("@")[0].lower() if text.startswith("/") else ""
        if cmd in ("/start", "/lessons", "/menu", "/subjects"):
            self.home(chat_id)
        elif cmd == "/progress":
            self.progress(chat_id)
        elif cmd == "/help":
            self.send(chat_id, "الأوامر:\n/start أو /subjects: قائمة المواد\n/progress: تقدمك ونتائج الاختبارات\n\nاضغط على الأزرار تحت الرسائل للتنقل بين الأجزاء والاختبارات.")
        else:
            self.send(chat_id, "اضغط /start لعرض المواد.")

    def handle_callback(self, cq):
        data = cq.get("data", "")
        msg = cq.get("message") or {}
        chat = msg.get("chat") or {}
        if chat.get("type") != "private":
            return
        chat_id = chat["id"]
        self.store.touch_user(chat_id)
        notice = None
        try:
            f = data.split(":")
            k = f[0]
            if k == "H":
                self.home(chat_id)
            elif k == "PR":
                self.progress(chat_id)
            elif k == "S":
                self.subject_menu(chat_id, f[1])
            elif k == "L":
                self.lesson_intro(chat_id, f[1])
            elif k == "P":
                self.show_part(chat_id, f[1], int(f[2]))
            elif k == "T":
                self.next_part(chat_id, f[1], int(f[2]))
            elif k == "V":
                self.prev_part(chat_id, f[1], int(f[2]))
            elif k == "R":
                self.resume(chat_id)
            elif k == "Q":
                self.start_quiz(chat_id, f[1], int(f[2]))
            elif k == "N":
                self.ask(chat_id, f[1], int(f[2]), int(f[3]))
            elif k == "A":
                notice = self.answer(chat_id, msg.get("message_id"), f[1], int(f[2]), int(f[3]), int(f[4]))
            elif k == "FQ":
                self.final_quizzes_menu(chat_id, f[1])
            elif k == "FS":
                self.start_final(chat_id, f[1])
            elif k == "FN":
                self.ask_final(chat_id, f[1], int(f[2]))
            elif k == "FA":
                notice = self.answer_final(chat_id, msg.get("message_id"), f[1], int(f[2]), int(f[3]))
        except (IndexError, ValueError, KeyError):
            notice = "خيار غير صالح"
        try:
            p = {"callback_query_id": cq["id"]}
            if notice:
                p["text"] = notice
            self.api.call("answerCallbackQuery", p)
        except TelegramError:
            pass


# ---------------------------------------------------------------- runner
def run(token, data_dir):
    api = Telegram(token)
    me = api.call("getMe")
    log.info("Started as @%s", me.get("username"))
    api.call("deleteWebhook", {"drop_pending_updates": False})
    store = Store(os.path.join(data_dir, "teaching-bot.sqlite3"))
    bot = LessonsBot(api, store, load_catalog())
    stop = {"v": False}

    def _stop(*_):
        stop["v"] = True

    signal.signal(signal.SIGTERM, _stop)
    signal.signal(signal.SIGINT, _stop)
    offset, backoff = None, 1
    recent_ids: set[int] = set()
    recent_order: list[int] = []
    while not stop["v"]:
        try:
            params = {"timeout": 50, "allowed_updates": ["message", "callback_query"]}
            if offset is not None:
                params["offset"] = offset
            updates = api.call("getUpdates", params, timeout=70)
            backoff = 1
        except TelegramError as e:
            log.warning("polling error: %s", e)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)
            continue
        for u in updates:
            uid = u["update_id"]
            if uid in recent_ids:
                offset = uid + 1
                continue
            try:
                bot.handle(u)
            except Exception as e:
                # Do not advance the offset: Telegram redelivers this update, so a
                # failed handler cannot silently drop a user's message.
                log.error("handler error: %s", api._redact(e))
                break
            recent_ids.add(uid)
            recent_order.append(uid)
            if len(recent_order) > 2000:
                recent_ids.discard(recent_order.pop(0))
            offset = uid + 1


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    token = os.environ.get("BOT_TOKEN", "").strip()
    if not token:
        sys.exit("BOT_TOKEN is not set")
    run(token, os.environ.get("DATA_DIR", os.path.join(BASE_DIR, "data")))


if __name__ == "__main__":
    main()
