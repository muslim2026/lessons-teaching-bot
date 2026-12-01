# Lessons teaching bot

A ready Telegram bot (no AI at runtime) that teaches lessons in Arabic. For each lesson part it sends a full written explanation, the same explanation as a voice note, then a short easy quiz (3 questions) to check understanding. Everything is pre-written and packaged with the bot.

## Structure (free navigation)
`/start` shows the 7 subjects (sarf, logic, arud, moroc, crit, fr, tafsir). Pick a subject to see all its lessons (65 in total, titles from the platform's quiz boxes), and open any lesson in any order. Inside a lesson, jump to any part. A part is: written explanation, voice explanation, 3-question quiz. Nothing forces an order.

`content/catalog.json` lists subjects and lessons; a lesson with `"file"` set has full content in `content/lessons/<id>.json`, others show a "being prepared" screen. Ready now: `tafsir-1` (سبق السلف وتدوين التفسير, 5 parts, voice included).

## What users see
- Menu, subject page (🎧 ready, 🔜 being prepared, ✅ all parts tested), lesson page, parts.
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
Spoken scripts are in `audio_scripts/<lesson>/partN.txt` (made by `scripts/make_audio_scripts.py`). Voice files live in `audio/<lesson>/partN.ogg` (OGG/Opus; use `scripts/wav_to_ogg.sh` to convert a WAV). If a file is missing the bot sends the text only. The first upload is cached by Telegram file id.

## Add a lesson
Add `content/lessons/<subject>-<n>.json` (same shape as `tafsir-1.json`), set its `file` in `catalog.json`, run `scripts/make_audio_scripts.py <file>`, add `audio/<id>/partN.ogg`.

## Test
```sh
python -m unittest discover -s tests -v
```
Covers menu, group ignore, quiz flow, wrong answers, double taps, skipped questions, persistence, audio upload and cache, content validity. Live Telegram testing is still pending.
