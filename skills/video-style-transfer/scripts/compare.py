#!/usr/bin/env python3
"""
compare.py - Planche "modèle (haut) vs résultat (bas)" aux mêmes instants, pour vérifier visuellement.
Par défaut : 2 instants par plan de la recette (début+0.15s et milieu), sinon --times 0.5,1.2,...

  python3 compare.py modele.mp4 resultat.mp4 --out comparaison.jpg [--recipe recette.json | --times 0.5,2]
"""
import argparse, json, subprocess, tempfile
from pathlib import Path
from PIL import Image, ImageDraw

ap = argparse.ArgumentParser()
ap.add_argument("ref"); ap.add_argument("result"); ap.add_argument("--out", required=True)
ap.add_argument("--recipe"); ap.add_argument("--times"); ap.add_argument("--cell", type=int, default=200)
a = ap.parse_args()

if a.times:
    times = [float(t) for t in a.times.split(",")]
elif a.recipe:
    t, times = 0.0, []
    for b in json.load(open(a.recipe))["beats"]:
        times += [t + min(0.15, b["dur"] / 3), t + b["dur"] / 2]
        t += b["dur"]
else:
    raise SystemExit("donne --recipe ou --times")

def frame(video, t):
    f = tempfile.NamedTemporaryFile(suffix=".jpg", delete=False).name
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t:.3f}", "-i", video,
                    "-frames:v", "1", "-vf", f"scale={a.cell}:-2", f], check=False)
    return Image.open(f).convert("RGB") if Path(f).stat().st_size else Image.new("RGB", (a.cell, a.cell))

cols = min(len(times), 8)
rows_imgs = []
for k in range(0, len(times), cols):
    chunk = times[k:k + cols]
    top = [frame(a.ref, t) for t in chunk]; bot = [frame(a.result, t) for t in chunk]
    h = max(i.height for i in top + bot)
    row = Image.new("RGB", (cols * a.cell, 2 * h + 6), (15, 15, 15))
    for j, (x, y, t) in enumerate(zip(top, bot, chunk)):
        row.paste(x, (j * a.cell, 0)); row.paste(y, (j * a.cell, h + 6))
        ImageDraw.Draw(row).text((j * a.cell + 4, 2), f"{t:.2f}s", fill=(255, 255, 0))
    rows_imgs.append(row)
H = sum(r.height for r in rows_imgs) + 8 * (len(rows_imgs) - 1)
sheet = Image.new("RGB", (rows_imgs[0].width, H), (60, 60, 60)); y = 0
for r in rows_imgs:
    sheet.paste(r, (0, y)); y += r.height + 8
sheet.save(a.out, quality=88); print("écrit", a.out)
