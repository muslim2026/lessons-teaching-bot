#!/usr/bin/env python3
"""Mark a lesson as ready in content/catalog.json (sets its file). usage: register_lesson.py <lesson-id>"""
import json, os, sys
root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
lid = sys.argv[1]
path = os.path.join(root, "content", "catalog.json")
c = json.load(open(path, encoding="utf-8"))
ok = False
for s in c["subjects"]:
    for l in s["lessons"]:
        if l["id"] == lid:
            l["file"] = "lessons/%s.json" % lid
            ok = True
assert ok, "unknown lesson " + lid
json.dump(c, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
