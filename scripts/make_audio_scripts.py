#!/usr/bin/env python3
"""Write the spoken script of every part (the exact text read aloud) to audio_scripts/."""
import json, os, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
lesson = json.load(open(os.path.join(root, "content", "lessons", sys.argv[1] if len(sys.argv) > 1 else "tafsir-1.json"), encoding="utf-8"))
out = os.path.join(root, "audio_scripts", lesson["id"])
os.makedirs(out, exist_ok=True)
for p in lesson["parts"]:
    text = "الجزء %s. %s.\n\n" % (p["id"], p["title"]) + "\n\n".join(p["paragraphs"])
    open(os.path.join(out, "part%d.txt" % p["id"]), "w", encoding="utf-8").write(text + "\n")
    print(p["id"], len(text.split()), "words")
