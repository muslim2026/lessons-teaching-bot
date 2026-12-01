#!/usr/bin/env python3
"""Write the spoken scripts of a lesson to audio_scripts/<id>/ and print a manifest.

usage: make_audio_scripts.py <lesson-id>   (reads content/lessons/<id>.json)
A part longer than MAX_WORDS is split at paragraph boundaries into partN_1.txt, partN_2.txt...
(the TTS generator caps one clip at about 10 MB, i.e. about 350 spoken words).
The bot plays partN.ogg, or partN_1.ogg, partN_2.ogg... in order.
"""
import json, os, sys
MAX_WORDS = 330
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
lid = sys.argv[1] if len(sys.argv) > 1 else "tafsir-1"
lesson = json.load(open(os.path.join(root, "content", "lessons", lid + ".json"), encoding="utf-8"))
out = os.path.join(root, "audio_scripts", lid)
os.makedirs(out, exist_ok=True)
manifest = []
for p in lesson["parts"]:
    paras = ["الجزء %s. %s." % (p["id"], p["title"])] + p["paragraphs"]
    total = sum(len(x.split()) for x in paras)
    k = -(-total // MAX_WORDS)
    def pack(limit):
        chunks, cur, n = [], [], 0
        for para in paras:
            w = len(para.split())
            if cur and n + w > limit:
                chunks.append(cur); cur, n = [], 0
            cur.append(para); n += w
        if cur:
            chunks.append(cur)
        return chunks
    limit = total / k
    chunks = pack(limit)
    while len(chunks) > k and limit < MAX_WORDS:  # balanced: fewest chunks, none above MAX_WORDS
        limit += 5
        chunks = pack(limit)
    for i, ch in enumerate(chunks, 1):
        name = "part%d" % p["id"] if len(chunks) == 1 else "part%d_%d" % (p["id"], i)
        text = "\n\n".join(ch) + "\n"
        open(os.path.join(out, name + ".txt"), "w", encoding="utf-8").write(text)
        manifest.append({"script": "audio_scripts/%s/%s.txt" % (lid, name), "ogg": "audio/%s/%s.ogg" % (lid, name), "words": len(text.split())})
json.dump(manifest, open(os.path.join(out, "manifest.json"), "w"), indent=1)
for m in manifest:
    print(m["script"], m["words"])
