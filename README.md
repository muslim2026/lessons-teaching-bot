# Lessons teaching bot

A ready Telegram bot (no AI at runtime) that teaches lessons in Arabic. For each lesson part it sends a full written explanation, the same explanation as a voice note, then a short easy quiz (3 questions) to check understanding. Everything is pre-written and packaged with the bot.

## Lesson 1 (included)
"سبق السلف في علم التفسير", from the tafsir course file (chapter 1, question 1, pages 3 to 5). Five parts:
1. Origins: the companions, the successors, the successors' followers
2. Transmission and early writing: Said ibn Jubayr and Mujahid
3. Eight scholars who wrote or dictated tafsir
4. The three stages of tafsir writing
5. The linguists appear, and the three conclusions

## What users see
- `/start`: lesson menu. Pick a lesson, then a part.
- Part: text explanation, voice explanation, then "start quiz".
- Quiz: one question per message with answer buttons, instant feedback with the reason, score at the end, then next part, replay, or retake.
- `/progress`: best score per part. Progress is kept in SQLite.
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
Add `content/lessonN.json` in the same shape as `lesson1.json`, generate scripts, add audio.

## Test
```sh
python -m unittest discover -s tests -v
```
Covers menu, group ignore, quiz flow, wrong answers, double taps, skipped questions, persistence, audio upload and cache, content validity. Live Telegram testing is still pending.
