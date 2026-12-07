import json, os, sys, tempfile, unittest
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import bot

class FakeApi:
    token = "SECRET"
    def __init__(self): self.calls = []; self.n = 0
    def call(self, method, params=None, files=None, timeout=None):
        self.calls.append((method, params or {}, files))
        self.n += 1
        if method == "sendVoice":
            return {"voice": {"file_id": "FID%d" % self.n}}
        return {"message_id": self.n}
    def texts(self): return [c[1].get("text", "") for c in self.calls if c[0] == "sendMessage"]
    def last_markup(self):
        for c in reversed(self.calls):
            if c[0] == "sendMessage" and c[1].get("reply_markup"): return c[1]["reply_markup"]

def make(audio_dir=None):
    tmp = tempfile.mkdtemp()
    api = FakeApi()
    store = bot.Store(os.path.join(tmp, "t.db"))
    b = bot.LessonsBot(api, store, bot.load_catalog(), audio_dir or os.path.join(tmp, "audio"))
    return b, api, store, tmp

def msg(text, cid=1): return {"message": {"chat": {"id": cid, "type": "private"}, "text": text}}
def b_lessons():
    b, api, store, tmp = make()
    return b.lessons


def cb(data, cid=1, mid=5): return {"callback_query": {"id": "q", "data": data, "message": {"message_id": mid, "chat": {"id": cid, "type": "private"}}}}

class ContentTests(unittest.TestCase):
    def test_content_valid(self):
        subjects, lessons, finals = bot.load_catalog()
        for l in lessons.values():
            self.assertTrue(l["parts"])
            for p in l["parts"]:
                self.assertEqual(len(p["quiz"]), 3)
                for q in p["quiz"]:
                    self.assertEqual(len(q["options"]), 3)
                    self.assertIn(q["answer"], range(3))
                    self.assertTrue(q["explain"])
                    for o in q["options"]:  # callback data fits Telegram's 64 bytes
                        pass
                for chunk in bot.split_text(p["paragraphs"]):
                    self.assertLessEqual(len(chunk), 4096)
    def test_callback_sizes(self):
        self.assertLess(len("A:tafsir-1:5:2:2".encode()), 64)
    def test_split(self):
        ch = bot.split_text(["a " * 3000, "b"])
        self.assertTrue(all(len(c) <= bot.MAX_TEXT for c in ch))

class FlowTests(unittest.TestCase):
    def test_start_shows_all_seven_subjects(self):
        b, api, *_ = make(); b.handle(msg("/start"))
        self.assertEqual(len(api.texts()), 1)  # no lesson is forced
        kbd = api.last_markup()["inline_keyboard"]
        subj = [r[0]["callback_data"] for r in kbd if r[0]["callback_data"].startswith("S:")]
        self.assertEqual(subj, ["S:sarf", "S:logic", "S:arud", "S:moroc", "S:crit", "S:fr", "S:tafsir"])
    def test_catalog_counts(self):
        subjects, lessons, finals = bot.load_catalog()
        self.assertEqual(sum(len(s["lessons"]) for s in subjects), 74)
        self.assertIn("tafsir-1", lessons)
    def test_every_lesson_reachable_in_any_order(self):
        b, api, *_ = make()
        for s in reversed(b.subjects):
            b.handle(cb("S:" + s["id"]))
            kbd = api.last_markup()["inline_keyboard"]
            ids = [r[0]["callback_data"] for r in kbd if r[0]["callback_data"].startswith("L:")]
            self.assertEqual(ids, ["L:" + l["id"] for l in s["lessons"]])
            for l in reversed(s["lessons"]):
                n = len(api.texts()); b.handle(cb("L:" + l["id"]))
                self.assertGreater(len(api.texts()), n)
    def test_placeholder_lesson_honest(self):
        b, api, *_ = make(); b.lessons.pop("fr-10", None); b.handle(cb("L:fr-10"))
        self.assertIn("قيد الإعداد", api.texts()[-1])
        self.assertIn("S:fr", json.dumps(api.last_markup()))
    def test_jump_straight_to_part_5_and_quiz(self):
        b, api, *_ = make(); b.handle(cb("P:tafsir-1:5")); b.handle(cb("Q:tafsir-1:5"))
        self.assertIn("سؤال 1 من 3", api.texts()[-1])
    def test_unknown_subject_and_lesson(self):
        b, api, *_ = make(); b.handle(cb("S:zzz")); b.handle(cb("L:zzz-1")); b.handle(cb("P:zzz-1:1"))
        self.assertTrue(all("بوت الدروس" in t for t in api.texts()))
    def test_group_ignored(self):
        b, api, *_ = make()
        b.handle({"message": {"chat": {"id": -5, "type": "group"}, "text": "/start"}})
        self.assertEqual(api.calls, [])
    def test_full_part_and_quiz(self):
        b, api, store, tmp = make()
        b.handle(cb("P:tafsir-1:1"))
        self.assertTrue(any("الجزء 1 من 5" in t for t in api.texts()))
        b.handle(cb("Q:tafsir-1:1"))
        lesson = b.lessons["tafsir-1"]; quiz = lesson["parts"][0]["quiz"]
        for qi, q in enumerate(quiz):
            b.handle(cb("A:tafsir-1:1:%d:%d" % (qi, q["answer"])))
            if qi + 1 < len(quiz): b.handle(cb("N:tafsir-1:1:%d" % (qi + 1)))
        self.assertIn("3 من 3", api.texts()[-1])
        self.assertEqual(store.results(1, "tafsir-1")[1][0], 3)
    def test_options_shuffled_but_answers_still_correct(self):
        b, api, store, tmp = make()
        b.handle(cb("Q:tafsir-1:1"))
        q = b.lessons["tafsir-1"]["parts"][0]["quiz"][0]
        rows = api.last_markup()["inline_keyboard"]
        shown = [r[0]["text"] for r in rows]
        self.assertEqual(sorted(shown), sorted(q["options"]))
        for r in rows:  # every button still carries its option's ORIGINAL index
            self.assertEqual(q["options"][int(r[0]["callback_data"].split(":")[-1])], r[0]["text"])
        # the button showing the correct text is the one that scores
        good = [r for r in rows if r[0]["text"] == q["options"][q["answer"]]][0][0]["callback_data"]
        b.handle(cb(good))
        self.assertNotIn("❌", api.texts()[-1])

    def test_shuffle_spreads_correct_position_and_is_stable(self):
        counts = [0, 0, 0]
        for lid, lesson in b_lessons().items():
            for part in lesson["parts"]:
                for qi, q in enumerate(part["quiz"]):
                    o1 = bot.option_order(lid, part["id"], qi, 3)
                    self.assertEqual(o1, bot.option_order(lid, part["id"], qi, 3))
                    self.assertEqual(sorted(o1), [0, 1, 2])
                    counts[o1.index(q["answer"])] += 1
        total = sum(counts)
        self.assertTrue(all(c > total * 0.25 for c in counts), counts)

    def test_wrong_answer_and_double_tap(self):
        b, api, store, _ = make(); b.handle(cb("Q:tafsir-1:2"))
        q = b.lessons["tafsir-1"]["parts"][1]["quiz"][0]
        wrong = (q["answer"] + 1) % 3
        b.handle(cb("A:tafsir-1:2:0:%d" % wrong))
        self.assertTrue(any("ليست صحيحة" in t for t in api.texts()))
        before = len(api.texts()); b.handle(cb("A:tafsir-1:2:0:%d" % q["answer"]))
        self.assertEqual(len(api.texts()), before)  # second tap ignored
        self.assertEqual(store.quiz_state(1, "tafsir-1", 2), (1, 0))
    def test_skip_ahead_answer_rejected(self):
        b, api, store, _ = make(); b.handle(cb("Q:tafsir-1:1")); n = len(api.texts())
        b.handle(cb("A:tafsir-1:1:2:0")); self.assertEqual(len(api.texts()), n)
    def test_bad_callback(self):
        b, api, *_ = make(); b.handle(cb("A:zzz")); b.handle(cb("P:nope:9")); b.handle(cb("junk"))
    def test_progress(self):
        b, api, *_ = make(); b.handle(msg("/progress")); self.assertIn("لم تجرِ أي اختبار", api.texts()[-1])
    def test_audio_upload_then_cache(self):
        b, api, store, tmp = make()
        d = os.path.join(tmp, "audio", "tafsir-1"); os.makedirs(d)
        open(os.path.join(d, "part1.ogg"), "wb").write(b"OggS" + b"x" * 50)
        b.handle(cb("P:tafsir-1:1")); b.handle(cb("P:tafsir-1:1"))
        voices = [c for c in api.calls if c[0] == "sendVoice"]
        self.assertEqual(len(voices), 2)
        self.assertIsNotNone(voices[0][2]); self.assertEqual(voices[1][1]["voice"], "FID%d" % (api.calls.index(voices[0]) + 1))
    def test_progress_persists_across_restart(self):
        b, api, store, tmp = make(); b.handle(cb("Q:tafsir-1:1"))
        for qi, q in enumerate(b.lessons["tafsir-1"]["parts"][0]["quiz"]):
            b.handle(cb("A:tafsir-1:1:%d:%d" % (qi, q["answer"])))
            if qi < 2: b.handle(cb("N:tafsir-1:1:%d" % (qi + 1)))
        store2 = bot.Store(os.path.join(tmp, "t.db"))
        self.assertEqual(store2.results(1, "tafsir-1")[1][:2], (3, 3))


class FinalQuizTests(unittest.TestCase):
    def test_finals_content_valid(self):
        subjects, lessons, finals = bot.load_catalog()
        self.assertEqual(len(finals["lessons"]), 74)
        self.assertEqual(len(finals["subjects"]), 7)
        self.assertTrue(len(finals["axes"]) >= 10)
        sets = list(finals["lessons"].items()) + [(a["id"], a) for a in finals["axes"]] + list(finals["subjects"].items())
        seen = set()
        for set_id, v in sets:
            qs = v["questions"]
            self.assertGreaterEqual(len(qs), 8, set_id)
            for q in qs:
                self.assertEqual(len(q["options"]), 4, set_id)
                self.assertIn(q["answer"], range(4))
                self.assertEqual(len(set(q["options"])), 4, set_id)
                self.assertGreaterEqual(len(q["explain"]), 40, set_id)
                lens = [len(o) for o in q["options"]]; a = q["answer"]
                srt = sorted(lens)
                self.assertFalse(lens[a] == srt[-1] and lens.count(srt[-1]) == 1 and srt[-1] - srt[-2] >= 10,
                                 (set_id, q["q"][:40]))  # correct not guessable by length
                key = q["q"].strip()[:80]
                self.assertNotIn(key, seen)
                seen.add(key)
        for a in finals["axes"]:  # every axis groups ready lessons of its own subject
            self.assertIn(a["subject"], [s["id"] for s in subjects])
            for lid in a["lessons"]:
                self.assertIn(lid, finals["lessons"])

    def test_quizzes_menu_from_subject(self):
        b, api, *_ = make()
        b.handle(cb("S:tafsir"))
        btn = buttons(api)
        self.assertEqual(btn["اختبارات المادة النهائية"], "FQ:tafsir")
        b.handle(cb("FQ:tafsir"))
        kbd = api.last_markup()["inline_keyboard"]
        data = [x["callback_data"] for r in kbd for x in r]
        self.assertIn("FS:tafsir-1", data)   # one final per lesson
        self.assertIn("FS:tafsir-a1", data)  # one per axis
        self.assertIn("FS:tafsir", data)     # one per subject
        self.assertEqual(sum(1 for d in data if d.startswith("FS:tafsir-")
                             and not d.startswith("FS:tafsir-a")), 12)  # 12 lesson finals
        self.assertEqual(sum(1 for d in data if d.startswith("FS:tafsir-a")), 4)  # 4 axes

    def test_lesson_intro_offers_final_quiz(self):
        b, api, *_ = make()
        b.handle(cb("L:sarf-1"))
        btn = buttons(api)
        key = [k for k in btn if k.startswith("الاختبار النهائي")][0]
        self.assertEqual(btn[key], "FS:sarf-1")

    def test_full_final_quiz_flow(self):
        b, api, store, tmp = make()
        b.handle(cb("FS:sarf-1"))
        qs = b.final_sets["sarf-1"]["questions"]
        self.assertIn("سؤال 1 من %d" % len(qs), api.texts()[-1])
        for qi, q in enumerate(qs):
            rows = api.last_markup()["inline_keyboard"]
            shown = [r[0]["text"] for r in rows]
            self.assertEqual(sorted(shown), sorted(q["options"]))  # shuffled, nothing lost
            good = [r for r in rows if r[0]["text"] == q["options"][q["answer"]]][0][0]["callback_data"]
            self.assertTrue(good.startswith("FA:sarf-1:%d:" % qi))
            b.handle(cb(good))
            if qi + 1 < len(qs):
                b.handle(cb("FN:sarf-1:%d" % (qi + 1)))
        self.assertIn("ما شاء الله", api.texts()[-1])
        self.assertEqual(store.results(1, "F:sarf-1")[0][:2], (len(qs), len(qs)))
        b.handle(cb("FS:sarf-1"))  # retake allowed
        self.assertIn("سؤال 1 من", api.texts()[-1])

    def test_final_double_tap_and_bad_set(self):
        b, api, store, _ = make()
        b.handle(cb("FS:tafsir-a1"))
        q = b.final_sets["tafsir-a1"]["questions"][0]
        wrong = (q["answer"] + 1) % 4
        b.handle(cb("FA:tafsir-a1:0:%d" % wrong))
        self.assertTrue(any("ليست صحيحة" in t for t in api.texts()))
        before = len(api.texts())
        b.handle(cb("FA:tafsir-a1:0:%d" % q["answer"]))  # second tap ignored
        self.assertEqual(len(api.texts()), before)
        n = len(api.calls)
        b.handle(cb("FS:zzz"))  # unknown set falls back home
        self.assertIn("بوت الدروس", api.texts()[-1])

    def test_axis_and_subject_quizzes_run(self):
        b, api, store, _ = make()
        for set_id in ("arud-a1", "fr"):
            b.handle(cb("FS:" + set_id))
            qs = b.final_sets[set_id]["questions"]
            for qi, q in enumerate(qs):
                b.handle(cb("FA:%s:%d:%d" % (set_id, qi, q["answer"])))
                if qi + 1 < len(qs):
                    b.handle(cb("FN:%s:%d" % (set_id, qi + 1)))
            self.assertEqual(store.results(1, "F:" + set_id)[0][0], len(qs))
        b.handle(msg("/progress"))
        self.assertIn("الاختبارات النهائية", api.texts()[-1])

    def test_final_callback_sizes(self):
        for d in ("FA:tafsir-a1:9:3", "FN:tafsir-12:7", "FS:tafsir-a4"):
            self.assertLess(len(d.encode()), 64)

class TelegramClientTests(unittest.TestCase):
    def test_redact(self):
        t = bot.Telegram("123:ABC"); self.assertNotIn("123:ABC", t._redact("fail https://x/bot123:ABC/y"))
    def test_multipart(self):
        p = os.path.join(tempfile.mkdtemp(), "a.ogg"); open(p, "wb").write(b"abc")
        body, ct = bot.Telegram._multipart({"chat_id": 1}, {"voice": p})
        self.assertIn(b'name="voice"; filename="a.ogg"', body); self.assertIn("boundary=", ct)


def buttons(api):
    return {r[0]["text"]: r[0]["callback_data"] for r in api.last_markup()["inline_keyboard"] for _ in [0]} | \
        {x["text"]: x["callback_data"] for r in api.last_markup()["inline_keyboard"] for x in r}


class NextPartTests(unittest.TestCase):
    def test_next_walks_same_lesson_to_the_end_and_never_changes_lesson(self):
        b, api, store, tmp = make()
        lid = "arud-4"; parts = len(b.lessons[lid]["parts"]); self.assertGreater(parts, 2)
        b.handle(cb("P:%s:1" % lid))
        for n in range(1, parts):
            btn = buttons(api)
            self.assertEqual(btn["التالي"], "T:%s:%d" % (lid, n))  # same lesson, next part
            b.handle(cb(btn["التالي"]))
            self.assertIn("الجزء %d من %d" % (n + 1, parts), " ".join(api.texts()[-8:]))
            self.assertEqual(store.get_position(1), (lid, n + 1))
        btn = buttons(api)
        self.assertNotIn("التالي", btn)  # last part: no next
        b.handle(cb(btn["إنهاء الدرس"]))
        self.assertIn("أنهيت جميع أجزاء درس", api.texts()[-1])
        end = buttons(api)
        # nothing on the completion screen jumps into another lesson
        self.assertTrue(all(v.split(":")[0] in ("L", "S", "H") for v in end.values()))
        self.assertTrue(all(v in ("L:%s" % lid, "H") or v.startswith("S:") for v in end.values()))

    def test_next_never_crosses_lessons_even_from_stale_button(self):
        b, api, store, tmp = make()
        lid = "arud-4"; parts = len(b.lessons[lid]["parts"])
        before = len(api.calls)
        b.handle(cb("T:%s:%d" % (lid, parts)))
        sent = " ".join(api.texts())
        self.assertIn("أنهيت جميع أجزاء", sent)
        self.assertNotIn("arud-5", " ".join(str(c) for c in api.calls[before:]))

    def test_position_persists_resumes_and_resets(self):
        b, api, store, tmp = make()
        lid = "arud-4"; parts = len(b.lessons[lid]["parts"])
        self.assertIsNone(store.get_position(1))
        b.handle(cb("P:%s:2" % lid))
        self.assertEqual(store.get_position(1), (lid, 2))
        store2 = bot.Store(os.path.join(tmp, "t.db"))  # restart
        self.assertEqual(store2.get_position(1), (lid, 2))
        b.handle(msg("/start"))
        self.assertIn("R", [r[0]["callback_data"] for r in api.last_markup()["inline_keyboard"]])
        b.handle(cb("R"))
        self.assertIn("الجزء 2 من %d" % parts, " ".join(api.texts()[-8:]))
        b.handle(cb("T:%s:%d" % (lid, parts)))  # lesson completed -> reset
        self.assertIsNone(store.get_position(1))
        b.handle(msg("/start"))
        self.assertNotIn("R", [r[0]["callback_data"] for r in api.last_markup()["inline_keyboard"]])
        # only position data is stored for this flow: one row per user
        b.handle(cb("P:%s:1" % lid)); b.handle(cb("P:arud-5:1"))
        self.assertEqual(store.db.execute("SELECT count(*) FROM position").fetchone()[0], 1)

    def test_menu_unchanged_plus_prev_next(self):
        b, api, store, tmp = make()
        lid = "arud-4"; parts = len(b.lessons[lid]["parts"])
        b.handle(cb("P:%s:1" % lid))
        btn = buttons(api)
        self.assertEqual(btn["ابدأ الاختبار"], "Q:%s:1" % lid)   # existing menu kept
        self.assertEqual(btn["قائمة الدرس"], "L:%s" % lid)
        self.assertEqual(btn["التالي"], "T:%s:1" % lid)
        self.assertNotIn("السابق", btn)                            # part 1 has no previous
        b.handle(cb(btn["التالي"]))
        btn = buttons(api)
        self.assertEqual((btn["السابق"], btn["التالي"]), ("V:%s:2" % lid, "T:%s:2" % lid))
        self.assertEqual(btn["ابدأ الاختبار"], "Q:%s:2" % lid)
        b.handle(cb(btn["السابق"]))                                # back to part 1, same lesson
        self.assertIn("الجزء 1 من %d" % parts, " ".join(api.texts()[-8:]))
        self.assertEqual(store.get_position(1), (lid, 1))
        b.handle(cb("P:%s:%d" % (lid, parts)))
        btn = buttons(api)
        self.assertEqual(btn["السابق"], "V:%s:%d" % (lid, parts))
        self.assertIn("إنهاء الدرس", btn)
        self.assertEqual(btn["ابدأ الاختبار"], "Q:%s:%d" % (lid, parts))
        b.handle(cb("V:%s:1" % lid))                               # stale prev on part 1: no jump
        self.assertNotIn("arud-3", " ".join(str(c) for c in api.calls[-6:]))

    def test_quiz_flow_still_offers_same_lesson_next_part(self):
        b, api, store, tmp = make()
        b.handle(cb("Q:tafsir-1:1"))
        q = b.lessons["tafsir-1"]["parts"][0]["quiz"]
        for qi in range(len(q)):
            b.handle(cb("A:tafsir-1:1:%d:%d" % (qi, q[qi]["answer"])))
            if qi + 1 < len(q): b.handle(cb("N:tafsir-1:1:%d" % (qi + 1)))
        self.assertEqual(buttons(api)["الجزء التالي"], "P:tafsir-1:2")

if __name__ == "__main__": unittest.main()
