"""Cat faces for /theater's chat view: the game's head icons and which breed wears which.

A cat's chat prompt names its breed (`- **品种**: 蓝猫`), not its skin. The Unity project has both halves:
DataTables/Datas/Pet/NewPetTemplate.csv maps breed (品种名, in Chinese) to skin (皮肤前缀), Localization/newpettemplatetable.csv and runtime.csv give the
breed's other spellings (English, zh-TW…: the prompt is written in the player's language),
Resources/FirstCatAdoptionCatalog.json the first adoption's breeds (their own names, label keys in runtime.csv), and
CatIcon/head/<skin>_head.png is the face. This writes theater_static/cat/<skin>.webp (96 px) and
theater_static/cat/breeds.json ({breed name: skin}); run it again when the game adds breeds.

    python deploy/build_cat_heads.py --unity D:/UnityProject/pawfishing
"""
import argparse
import csv
import json
from pathlib import Path

from PIL import Image

OUT = Path(__file__).resolve().parent.parent / "theater_static" / "cat"
SIZE = 96


def rows(file):
    with open(file, encoding="utf-8-sig", newline="") as f:
        return [r for r in csv.reader(f) if r and not r[0].startswith("##")]


def breeds(unity):
    """{breed name in any language: skin}."""
    table = {}
    for r in rows(unity / "DataTables/Datas/Pet/NewPetTemplate.csv"):
        if len(r) > 12 and r[2].strip() and r[12].strip():
            table[r[2].strip()] = r[12].strip()
    out = dict(table)

    def add(names, skin):
        for name in names:
            name = name.strip()
            if name and out.setdefault(name, skin) != skin:
                out[name] = None   # one name, two skins: leave it out

    # the same breed's other languages: localization rows whose zh-CN text is a breed name
    runtime = rows(unity / "DataTables/RuntimeLocalization/runtime.csv")
    for r in rows(unity / "DataTables/Datas/Localization/newpettemplatetable.csv") + runtime:
        if len(r) > 5 and r[4].strip() in table:
            add(r[5:], table[r[4].strip()])
    # the first adoption's breeds (布偶猫, 狸花猫…) have names of their own: their label keys in runtime.csv
    catalog = json.loads((unity / "PawFishing/Assets/Resources/FirstCatAdoptionCatalog.json").read_text(encoding="utf-8-sig"))
    labels = {b["labelKey"]: b["skin"] for b in catalog.get("breeds", []) if b.get("labelKey") and b.get("skin")}
    for r in runtime:
        if len(r) > 5 and r[1] in labels:
            add(r[4:], labels[r[1]])
    return {k: v for k, v in sorted(out.items()) if v}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--unity", required=True, type=Path)
    a = ap.parse_args()
    heads = a.unity / "PawFishing/Assets/Bundle/Textures/UserInterface/Icons/CatIcon/head"
    table = breeds(a.unity)
    OUT.mkdir(parents=True, exist_ok=True)
    made = set()
    for skin in sorted(set(table.values())):
        src = heads / f"{skin}_head.png"
        if not src.is_file():
            print("no head icon for skin", skin)
            continue
        im = Image.open(src).convert("RGBA")
        im.thumbnail((SIZE, SIZE), Image.LANCZOS)
        im.save(OUT / f"{skin}.webp", "WEBP", quality=88, method=6)
        made.add(skin)
    table = {k: v for k, v in table.items() if v in made}
    (OUT / "breeds.json").write_text(json.dumps(table, ensure_ascii=False, indent=0, sort_keys=True), encoding="utf-8")
    print(f"{len(made)} faces, {len(table)} breed names -> {OUT}")


if __name__ == "__main__":
    main()
