#!/bin/sh
# Convert generated WAV (or any audio) into Telegram voice format (OGG/Opus, mono).
# usage: scripts/wav_to_ogg.sh part1.wav audio/tafsir-1/part1.ogg
ffmpeg -y -i "$1" -ac 1 -ar 48000 -c:a libopus -b:a 32k -application voip "$2"
