# Lessons teaching bot

A ready Telegram bot (no AI at runtime) that teaches lessons in Arabic. For each lesson part it sends a full written explanation, the same explanation as a voice note, then a short easy quiz (3 questions) to check understanding. Everything is pre-written and packaged with the bot.

## Structure (free navigation)
`/start` shows the 7 subjects (sarf, logic, arud, moroc, crit, fr, tafsir). Pick a subject to see all its lessons (65 in total, titles from the platform's quiz boxes), and open any lesson in any order. Inside a lesson, jump to any part. A part is: written explanation, voice explanation, 3-question quiz. Nothing forces an order.

`content/catalog.json` lists subjects and lessons. All 65 lessons are ready: each has full content in `content/lessons/<id>.json` and voice files in `audio/<id>/`.

| Subject | Lessons | Parts | Quiz questions |
|---|---|---|---|
| sarf | 6 | 27 | 81 |
| logic | 9 | 44 | 132 |
| arud | 13 | 69 | 207 |
| moroc | 9 | 60 | 180 |
| crit | 6 | 37 | 111 |
| fr | 10 | 49 | 147 |
| tafsir | 12 | 50 | 150 |
| **Total** | **65** | **336** | **1008** |

397 voice files in total. A long part can have several audio files (`partN_1.ogg`, `partN_2.ogg`, ...), which the bot sends in order.

## What users see
- Menu, subject page (🎧 ready, 🔜 being prepared, ✅ all parts tested), lesson page, parts.
- Navigation inside a lesson: after each part's text and voice, the existing menu (quiz, lesson list) stays, plus «السابق» and «التالي» to move to the previous/next part of the same lesson (the last part shows «إنهاء الدرس» and a completion screen). The bot never jumps to another lesson by itself. Only the user's current position (lesson + part) is stored; the main menu shows «متابعة» to resume it, and it is cleared when the lesson is finished.
- Quiz: one question per message, instant feedback with reason, score, then next part / replay / retake.
- `/progress`: best score per tested part. Progress is kept in SQLite.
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

## Test
```sh
python -m unittest discover -s tests -v
```
26 tests, all passing. They cover menu, group ignore, quiz flow, wrong answers, double taps, skipped questions, persistence, audio upload and cache, content validity.

## Status
- Content: 65/65 lessons with written explanation, voice and quiz.
- Deployed: running live as @Installvviid_bot from commit bdab1f2 (redeployed 2026-12-01). There is no auto-deploy from GitHub: each release is a manual deploy, so a new commit is not live until it is deployed. The hosting trial ends around 2026-12-31.
- Known content notes (from the 2026-12-02 audit, not yet changed): the correct quiz option is the first one in about 95% of questions (options are not shuffled at runtime), and it is also the longest option in about two thirds of them.
