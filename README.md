# Lessons teaching bot

A ready Telegram bot (no AI at runtime) that teaches lessons in Arabic. For each lesson part it sends a full written explanation, the same explanation as a voice note, then a short easy quiz (3 questions) to check understanding. Everything is pre-written and packaged with the bot.

## Structure (free navigation)
`/start` shows the 7 subjects (sarf, logic, arud, moroc, crit, fr, tafsir). Pick a subject to see all its lessons (74 in total, titles from the platform's quiz boxes), and open any lesson in any order. Inside a lesson, jump to any part. A part is: written explanation, voice explanation, 3-question quiz. Nothing forces an order.

`content/catalog.json` lists subjects and lessons. All 74 lessons are ready: each has full content in `content/lessons/<id>.json` and voice files in `audio/<id>/`.

| Subject | Lessons | Parts | Quiz questions |
|---|---|---|---|
| sarf | 6 | 27 | 81 |
| logic | 9 | 44 | 132 |
| arud | 13 | 69 | 207 |
| moroc | 10 | 64 | 192 |
| crit | 6 | 37 | 111 |
| fr | 18 | 73 | 219 |
| tafsir | 12 | 50 | 150 |
| **Total** | **74** | **364** | **1092** |

425 voice files in total. A long part can have several audio files (`partN_1.ogg`, `partN_2.ogg`, ...), which the bot sends in order.

## What users see
- Menu, subject page (🎧 ready, 🔜 being prepared, ✅ all parts tested), lesson page, parts.
- Navigation inside a lesson: after each part's text and voice, the existing menu (quiz, lesson list) stays, plus «السابق» and «التالي» to move to the previous/next part of the same lesson (the last part shows «إنهاء الدرس» and a completion screen). The bot never jumps to another lesson by itself. Only the user's current position (lesson + part) is stored; the main menu shows «متابعة» to resume it, and it is cleared when the lesson is finished.
- Quiz: one question per message, instant feedback with reason, score, then next part / replay / retake.
- Final quizzes (optional, harder): each subject page has «اختبارات المادة النهائية» with one final quiz per lesson (8-15 questions), one per axis (a group of related lessons), and one comprehensive quiz per subject. Each lesson page also offers its own final quiz. Same engine as part quizzes: shuffled options, instant feedback with the explanation, best score kept.
- `/progress`: best score per tested part and per final quiz. Progress is kept in SQLite.
- Works in private chats only.

## Run
Python 3.10+, standard library only.
```sh
export BOT_TOKEN='token from a secret store'
export DATA_DIR=./data
python bot.py
```
One process only (long polling). Never commit the token. Keep `DATA_DIR` on durable storage.

## Audio
Spoken scripts for tafsir-1 are in `audio_scripts/tafsir-1/partN.txt` (made by `scripts/make_audio_scripts.py`); the other lessons' audio was produced directly from the lesson JSON. Voice files live in `audio/<lesson>/partN.ogg` (OGG/Opus; use `scripts/wav_to_ogg.sh` to convert a WAV). If a file is missing the bot sends the text only. The first upload is cached by Telegram file id.

## Add a lesson
Add `content/lessons/<subject>-<n>.json` (same shape as `tafsir-1.json`), set its `file` in `catalog.json`, run `scripts/make_audio_scripts.py <file>`, add `audio/<id>/partN.ogg`.

## Final quizzes
`content/finals/<subject>.json` (7 files, 914 questions total) hold the optional final quizzes, one file per subject, each with:
- `lessons`: one final quiz per lesson, keyed by lesson id (8-15 questions each).
- `axes`: one quiz per axis. Axes group lessons that belong together (20 total): sarf-a1/a2, logic-a1/a2, arud-a1/a2, moroc-a1/a2/a3, crit-a1/a2, fr-a1 (الأسماء والمحددات 1-4), fr-a2 (الصفات والضمائر 5-8), fr-a3 (النصوص والرأي 9-10), fr-a4 (الإضافات 11-18), moroc-a4 (الموشحات، الدرس 10), tafsir-a1 (النشأة واللغة والشاهد 1-4), tafsir-a2 (الوجوه والطبري 5-8), tafsir-a3 (الرماني 9-10), tafsir-a4 (مسائل نافع 11-12).
- `subjects`: one comprehensive quiz per subject (~15 questions).

Question shape: `{"q", "options": [4], "answer": int, "explain": str}`. Authoring rules (enforced by tests): 4 distinct length-balanced options (the correct one is never the uniquely longest by 10+ chars nor the uniquely shortest by 12+), an explanation of 40+ chars that also covers the wrong options, and no repeated questions across sets. Rule-subject questions (sarf, logic, arud, fr) are applied, and every answer is verified against the lesson sources.

## Test
```sh
python -m unittest discover -s tests -v
```
33 tests, all passing. They cover menu, group ignore, quiz flow, wrong answers, double taps, skipped questions, persistence, audio upload and cache, content validity, and the final quizzes (content rules, menus, full flow, retakes, progress).

## Status
- Content: 65/65 lessons with written explanation, voice and quiz. Final quizzes: 806 questions (65 lesson finals, 18 axis quizzes, 7 subject quizzes).
- Deployed: running live as @Installvviid_bot from commit bdab1f2 (redeployed 2026-12-01). There is no auto-deploy from GitHub: each release is a manual deploy, so a new commit is not live until it is deployed. The hosting trial ends around 2026-12-31.
- Known content notes (from the 2026-12-02 audit, not yet changed): the correct quiz option is the first one in about 95% of questions (options are not shuffled at runtime), and it is also the longest option in about two thirds of them.
