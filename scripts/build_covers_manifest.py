#!/usr/bin/env python3
"""Auto-builds data/covers_manifest.json from assets/covers/* images."""
import os, re, json

COVERS_DIR = "assets/covers"
OUT_JSON = "data/covers_manifest.json"

def norm_key(s):
    s = str(s or "").lower().replace("`", "").replace("'", "").replace('"', "")
    return re.sub(r"[\s\(\)\[\]\-_·•.,:/&×+~!*]+", "", s)

def main():
    manifest = {"artists": {}, "albums": {}, "files": []}
    if not os.path.isdir(COVERS_DIR):
        print("No covers dir found:", COVERS_DIR)
        return
    for fn in sorted(os.listdir(COVERS_DIR)):
        if not fn.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
            continue
        rel = f"{COVERS_DIR}/{fn}"
        manifest["files"].append(rel)
        stem = os.path.splitext(fn)[0]
        stem = re.sub(r"_초선명$", "", stem).strip()
        k = norm_key(stem)
        if k:
            manifest["artists"][k] = rel
            manifest["albums"][k] = rel
        ko = re.sub(r"\s*\([^)]*\).*$", "", stem).strip()
        if ko:
            manifest["artists"][norm_key(ko)] = rel
    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as f:
        json.dump(manifest, f, ensure_ascii=False, indent=2)
    print(f"Rebuilt {OUT_JSON}: {len(manifest['files'])} images")

if __name__ == "__main__":
    main()
