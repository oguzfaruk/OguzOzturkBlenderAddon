"""Addon'u paketler ve Blender eklenti deposu için index.json üretir.

    python build.py              -> dist/toolkit-<version>.zip + dist/index.json
    python build.py --patch 42   -> version'ın son hanesini 42 yapar (CI kullanır)

Blender sadece version büyüdüğünde güncelleme gösterir; CI her push'ta
patch'i run numarasıyla değiştirdiği için elle version artırmaya gerek yok.
"""

import argparse
import hashlib
import json
import pathlib
import re
import tomllib
import zipfile

ROOT = pathlib.Path(__file__).resolve().parent
SRC = ROOT / "toolkit"
DIST = ROOT / "dist"

# index.json'a manifest'ten kopyalanacak alanlar (varsa)
INDEX_KEYS = (
    "schema_version", "id", "name", "version", "tagline", "maintainer", "type",
    "license", "blender_version_min", "blender_version_max", "website",
    "permissions", "tags", "platforms",
)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--patch", type=int, help="version'ın patch hanesini değiştir")
    args = ap.parse_args()

    manifest_text = (SRC / "blender_manifest.toml").read_text("utf-8")
    if args.patch is not None:
        manifest_text = re.sub(
            r'^(version\s*=\s*"\d+\.\d+\.)\d+(")',
            rf"\g<1>{args.patch}\g<2>",
            manifest_text,
            count=1,
            flags=re.M,
        )
    manifest = tomllib.loads(manifest_text)

    DIST.mkdir(exist_ok=True)
    for old in DIST.iterdir():
        old.unlink()

    zip_name = f"{manifest['id']}-{manifest['version']}.zip"
    zip_path = DIST / zip_name
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for p in sorted(SRC.rglob("*")):
            if not p.is_file() or "__pycache__" in p.parts or p.suffix == ".pyc":
                continue
            rel = p.relative_to(SRC).as_posix()
            if rel == "blender_manifest.toml":
                z.writestr(rel, manifest_text)
            else:
                z.write(p, rel)

    data = zip_path.read_bytes()
    entry = {k: manifest[k] for k in INDEX_KEYS if k in manifest}
    entry.update(
        archive_url=f"./{zip_name}",
        archive_size=len(data),
        archive_hash="sha256:" + hashlib.sha256(data).hexdigest(),
    )
    index = {"version": "v1", "blocklist": [], "data": [entry]}
    (DIST / "index.json").write_text(json.dumps(index, indent=2, ensure_ascii=False), "utf-8")

    print(f"Hazir: {zip_path.name} (v{manifest['version']})")


if __name__ == "__main__":
    main()
