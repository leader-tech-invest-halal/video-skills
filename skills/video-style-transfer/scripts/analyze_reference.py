#!/usr/bin/env python3
"""
analyze_reference.py - Analyse une vidéo MODÈLE et prépare ce qu'il faut pour écrire une "recette".

Ce qui est MESURÉ ici (fiable) : format, durée, coupes, rythme, mouvement par plan,
estimation de zoom, couleurs/luminosité/saturation, loudness, tempo (BPM approximatif),
alignement des coupes sur les temps forts audio.

Ce qui n'est PAS mesuré (à observer à l'oeil sur les images produites) : style du texte,
police, animations de texte, type exact de transition, effets, stickers.

Dépendances : ffmpeg + ffprobe dans le PATH, python3 + numpy + Pillow.

Usage :
    python3 analyze_reference.py modele.mp4 --out analyse_modele/
"""
import argparse
import json
import math
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw


# --------------------------------------------------------------------------- utils
def run(cmd, capture=True, text=True):
    return subprocess.run(cmd, capture_output=capture, text=text, check=False)


def probe(video):
    r = run(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(video)])
    if r.returncode != 0:
        sys.exit(f"ffprobe a échoué :\n{r.stderr}")
    info = json.loads(r.stdout)
    v = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    a = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    if v is None:
        sys.exit("Aucune piste vidéo trouvée.")
    num, den = (v.get("avg_frame_rate") or v.get("r_frame_rate") or "30/1").split("/")
    fps = float(num) / float(den) if float(den) else 30.0
    w, h = int(v["width"]), int(v["height"])
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = abs(int(sd["rotation"])) % 180
    if rot == 90:
        w, h = h, w
    dur = float(info["format"].get("duration") or v.get("duration") or 0)
    return {
        "width": w, "height": h, "fps": round(fps, 3), "duration": round(dur, 3),
        "has_audio": a is not None, "video_codec": v.get("codec_name"),
        "aspect": f"{w}:{h}",
        "format_hint": "vertical 9:16" if h / w > 1.6 else ("carré" if abs(h / w - 1) < 0.1 else "horizontal"),
    }


def detect_cuts(video, threshold, min_gap=0.25):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video),
             "-vf", f"select='gt(scene,{threshold})',showinfo", "-an", "-f", "null", "-"])
    times = [float(m) for m in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    times.sort()
    out = []
    for t in times:
        if t > 0.1 and (not out or t - out[-1] >= min_gap):
            out.append(round(t, 3))
    return out


def gray_frames(video, fps=10, w=96, h=54):
    r = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video),
         "-vf", f"fps={fps},scale={w}:{h}:flags=area,format=gray", "-f", "rawvideo", "-"],
        capture_output=True)
    arr = np.frombuffer(r.stdout, dtype=np.uint8)
    n = arr.size // (w * h)
    return arr[: n * w * h].reshape(n, h, w).astype(np.float32), fps


def save_frame(video, t, path, width=360):
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(t, 0):.3f}", "-i", str(video),
         "-frames:v", "1", "-vf", f"scale={width}:-2", "-q:v", "3", str(path)])


# --------------------------------------------------------------------------- zoom / motion
def _step_zoom(f_a, f_b):
    """Zoom entre deux images CONSÉCUTIVES (petit pas). >1 = rapprochement. Renvoie (zoom, gain relatif)."""
    h, w = f_a.shape
    base = float(np.mean((f_a - f_b) ** 2)) + 1e-6
    best_s, best = 1.0, base
    im_a = Image.fromarray(f_a.astype(np.uint8))
    for s in np.arange(0.94, 1.10, 0.004):
        if abs(s - 1.0) < 1e-3:
            continue
        sc = max(s, 1.0 / s)
        ch, cw = h / sc, w / sc
        y0, x0 = (h - ch) / 2, (w - cw) / 2
        if s > 1:   # a agrandi (push-in) doit ressembler à b
            cand = np.asarray(im_a.crop((x0, y0, x0 + cw, y0 + ch)).resize((w, h), Image.BILINEAR), dtype=np.float32)
        else:       # pull-out : a rétréci, on compare sur la zone centrale
            small = np.asarray(im_a.resize((max(int(w * s), 2), max(int(h * s), 2)), Image.BILINEAR), dtype=np.float32)
            cand = f_b.copy()
            oy, ox = (h - small.shape[0]) // 2, (w - small.shape[1]) // 2
            cand[oy:oy + small.shape[0], ox:ox + small.shape[1]] = small
        e = float(np.mean((cand - f_b) ** 2))
        if e < best:
            best, best_s = e, float(s)
    return best_s, (base - best) / base


def estimate_zoom(frames):
    """
    Zoom cumulé sur un plan : produit des zooms entre images consécutives (10 images/s).
    Robuste aux grands zooms et aux éléments qui bougent. Renvoie (zoom_total, confiance 0-1).
    confiance = part des pas qui vont dans le même sens (push-in ou pull-out).
    """
    steps = []
    for k in range(len(frames) - 1):
        s, gain = _step_zoom(frames[k], frames[k + 1])
        steps.append(s if gain > 0.08 else 1.0)
    steps = np.array(steps)
    moving = steps[np.abs(steps - 1) > 1e-3]
    if moving.size == 0:
        return 1.0, 0.0
    up, down = int(np.sum(moving > 1)), int(np.sum(moving < 1))
    consistency = max(up, down) / moving.size
    coverage = moving.size / steps.size
    return float(np.prod(steps)), float(consistency * coverage)


# --------------------------------------------------------------------------- audio
def audio_analysis(video, cuts, has_audio, sr=11025):
    if not has_audio:
        return {"has_audio": False}
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(video), "-vn", "-ac", "1",
                        "-ar", str(sr), "-f", "f32le", "-"], capture_output=True)
    x = np.frombuffer(r.stdout, dtype=np.float32)
    out = {"has_audio": True}
    # loudness (EBU R128) via ffmpeg
    e = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(video), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"])
    m = re.findall(r"I:\s+(-?[0-9.]+) LUFS", e.stderr)
    if m:
        out["loudness_lufs"] = float(m[-1])
    p = re.findall(r"Peak:\s+(-?[0-9.]+) dBFS", e.stderr)
    if p:
        out["true_peak_dbfs"] = float(p[-1])
    if x.size < sr:
        return out
    hop = 256
    n = x.size // hop
    env = np.sqrt(np.mean(x[: n * hop].reshape(n, hop) ** 2, axis=1) + 1e-12)
    out["silence_ratio"] = round(float(np.mean(env < 0.01)), 3)
    logE = np.log(env + 1e-6)
    onset = np.maximum(0, np.diff(logE, prepend=logE[0]))
    onset = onset - np.convolve(onset, np.ones(20) / 20, mode="same")
    onset = np.maximum(onset, 0)
    # tempo par autocorrélation (70-180 BPM)
    fr = sr / hop
    ac = np.correlate(onset, onset, mode="full")[onset.size - 1:]
    lo, hi = int(fr * 60 / 180), int(fr * 60 / 70)
    if hi < ac.size and hi > lo:
        lag = lo + int(np.argmax(ac[lo:hi]))
        strength = float(ac[lag] / (ac[0] + 1e-9))
        out["tempo_bpm_estimate"] = round(60.0 * fr / lag, 1)
        out["tempo_confidence"] = round(strength, 3)
    # coupes alignées sur un temps fort ?
    thr = onset.mean() + 1.5 * onset.std()
    peaks = np.array([i for i in range(1, onset.size - 1)
                      if onset[i] > thr and onset[i] >= onset[i - 1] and onset[i] >= onset[i + 1]]) / fr
    if cuts and peaks.size:
        near = sum(1 for c in cuts if np.min(np.abs(peaks - c)) <= 0.08)
        out["cuts_on_audio_peak_ratio"] = round(near / len(cuts), 2)
    out["audio_peaks_count"] = int(peaks.size)
    return out


# --------------------------------------------------------------------------- visuels
def palette_and_stats(frame_paths):
    px, sats = [], []
    for p in frame_paths:
        if not Path(p).exists():
            continue
        im = Image.open(p).convert("RGB").resize((48, 48))
        px.append(np.asarray(im).reshape(-1, 3))
        sats.append(float(np.asarray(im.convert("HSV"))[..., 1].mean()) / 255.0)
    if not px:
        return {}
    allpx = np.concatenate(px)
    big = Image.fromarray(allpx.reshape(-1, 1, 3).astype(np.uint8))
    q = big.quantize(colors=5, method=Image.MEDIANCUT)
    pal = q.getpalette()[:15]
    counts = np.bincount(np.asarray(q).ravel(), minlength=5)
    order = np.argsort(-counts)
    colors = [{"hex": "#%02X%02X%02X" % tuple(pal[i * 3:i * 3 + 3]), "share": round(float(counts[i] / counts.sum()), 2)}
              for i in order]
    gray = allpx.mean(axis=1)
    return {"palette": colors,
            "brightness_mean": round(float(gray.mean()), 1),
            "contrast_std": round(float(gray.std()), 1),
            "saturation_mean": round(float(np.mean(sats)), 3)}


def contact_sheet(items, out_path, cols=4, cell_w=270):
    """items = [(image_path, label)]"""
    if not items:
        return
    ims = []
    for p, label in items:
        if not Path(p).exists():
            continue
        im = Image.open(p).convert("RGB")
        im = im.resize((cell_w, int(im.height * cell_w / im.width)))
        d = ImageDraw.Draw(im)
        d.rectangle([0, 0, 8 * len(label) + 8, 16], fill=(0, 0, 0))
        d.text((4, 2), label, fill=(255, 255, 0))
        ims.append(im)
    if not ims:
        return
    ch = max(i.height for i in ims)
    rows = math.ceil(len(ims) / cols)
    sheet = Image.new("RGB", (cols * cell_w, rows * ch), (20, 20, 20))
    for k, im in enumerate(ims):
        sheet.paste(im, ((k % cols) * cell_w, (k // cols) * ch))
    sheet.save(out_path, quality=88)


def cut_strip(video, t, fps, out_path, n_before=3, n_after=3, width=200):
    """Bande d'images consécutives autour d'une coupe (0f = 1re image du nouveau plan) : sert à identifier la transition."""
    step = 1.0 / fps
    tmp = Path(out_path).with_suffix("")
    imgs = []
    for k in range(-n_before, n_after + 1):
        p = f"{tmp}_{k + n_before}.jpg"
        save_frame(video, t + k * step - 0.25 * step, p, width=width)   # ffmpeg prend la 1re image >= cible : -0.25 image évite le décalage
        imgs.append((p, f"{k:+d}f"))
    contact_sheet(imgs, out_path, cols=len(imgs), cell_w=width)
    for p, _ in imgs:
        Path(p).unlink(missing_ok=True)


# --------------------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("video")
    ap.add_argument("--out", required=True, help="dossier de sortie")
    ap.add_argument("--scene-threshold", type=float, default=0.30,
                    help="sensibilité des coupes (0.2 = très sensible, 0.5 = peu). Défaut 0.30")
    ap.add_argument("--max-cut-strips", type=int, default=14, help="nb max de bandes 'autour d'une coupe'")
    a = ap.parse_args()

    video = Path(a.video).resolve()
    out = Path(a.out)
    (out / "frames").mkdir(parents=True, exist_ok=True)
    (out / "cuts").mkdir(exist_ok=True)

    meta = probe(video)
    cuts = detect_cuts(video, a.scene_threshold)
    bounds = [0.0] + cuts + [meta["duration"]]
    shots = [{"i": i, "start": round(bounds[i], 3), "end": round(bounds[i + 1], 3),
              "dur": round(bounds[i + 1] - bounds[i], 3)} for i in range(len(bounds) - 1)
             if bounds[i + 1] - bounds[i] > 0.05]

    # --- mouvement / zoom / luminosité par plan
    gf, gfps = gray_frames(video)
    for s in shots:
        i0, i1 = int(math.ceil(s["start"] * gfps)) + 1, int(s["end"] * gfps) - 1
        seg = gf[max(i0, 0):max(i1, 0)]
        if len(seg) >= 2:
            s["motion"] = round(float(np.mean(np.abs(np.diff(seg, axis=0)))), 2)
            s["brightness"] = round(float(seg.mean()), 1)
            if len(seg) >= 4:
                z, conf = estimate_zoom(seg)
                s["zoom_estimate"] = round(z, 2) if conf > 0.5 and abs(z - 1) >= 0.05 else 1.0
                s["zoom_confidence"] = round(conf, 2)
        else:
            s["motion"] = None

    # --- images clés
    items_a, items_b, mids = [], [], []
    for s in shots:
        for tag, t in (("a", s["start"] + 0.07), ("b", (s["start"] + s["end"]) / 2), ("c", s["end"] - 0.07)):
            t = min(max(t, s["start"]), max(s["end"] - 0.02, s["start"]))
            p = out / "frames" / f"shot{s['i']:02d}_{tag}.jpg"
            save_frame(video, t, p)
            if tag == "a":
                items_a.append((p, f"#{s['i']} {s['start']:.1f}s"))
            if tag == "b":
                items_b.append((p, f"#{s['i']} mid"))
                mids.append(p)
    for k in range(0, len(items_a), 12):
        contact_sheet(items_a[k:k + 12], out / f"sheet_start_{k // 12 + 1}.jpg")
        contact_sheet(items_b[k:k + 12], out / f"sheet_mid_{k // 12 + 1}.jpg")

    for c in cuts[: a.max_cut_strips]:
        cut_strip(video, c, meta["fps"], out / "cuts" / f"cut_{c:07.3f}s.jpg")

    # --- stats globales
    visual = palette_and_stats(mids)
    audio = audio_analysis(video, cuts, meta["has_audio"])
    durs = [s["dur"] for s in shots]
    rhythm = {
        "shots": len(shots),
        "cuts_per_second": round(len(cuts) / meta["duration"], 2) if meta["duration"] else None,
        "shot_duration_mean": round(float(np.mean(durs)), 2),
        "shot_duration_median": round(float(np.median(durs)), 2),
        "shot_duration_min": round(float(np.min(durs)), 2),
        "shot_duration_max": round(float(np.max(durs)), 2),
        "first_shot_duration": durs[0],
    }
    analysis = {"source": str(video), "meta": meta, "scene_threshold": a.scene_threshold,
                "rhythm": rhythm, "visual": visual, "audio": audio, "shots": shots}
    (out / "analysis.json").write_text(json.dumps(analysis, indent=2, ensure_ascii=False))

    # --- brouillon de recette (partie mesurée remplie ; le reste = TODO à compléter en regardant les images)
    beats = []
    for s in shots:
        z = s.get("zoom_estimate", 1.0) or 1.0
        beats.append({
            "dur": s["dur"],
            "role": "hook" if s["i"] == 0 else "body",
            "zoom": {"from": 1.0, "to": round(z, 2) if z > 1 else 1.0, "ease": "out"} if z > 1.04 else None,
            "transition_in": "cut" if s["i"] == 0 else "TODO_regarder_cuts/",
            "texts": [],
        })
    draft = {
        "name": "TODO_nom_de_la_recette",
        "notes": "Brouillon généré automatiquement. Les champs TODO_* sont à remplir après avoir REGARDÉ les images.",
        "reference": {"file": video.name, "duration": meta["duration"], "format": meta["format_hint"]},
        "canvas": {"width": meta["width"], "height": meta["height"], "fps": round(meta["fps"]) or 30},
        "beats": beats,
        "grade": {"strength": 0.7, "target": {k: visual.get(k) for k in ("brightness_mean", "contrast_std", "saturation_mean")}},
        "captions": {"enabled": False},
        "audio": {"keep_source_voice": True, "loudness_target_lufs": -14,
                  "music": None, "reference_tempo_bpm": audio.get("tempo_bpm_estimate")},
    }
    (out / "recipe.draft.json").write_text(json.dumps(draft, indent=2, ensure_ascii=False))

    # --- résumé lisible
    print(f"\n=== Analyse de {video.name} ===")
    print(f"Format : {meta['width']}x{meta['height']} ({meta['format_hint']}) @ {meta['fps']} fps, {meta['duration']} s")
    print(f"Rythme : {rhythm['shots']} plans, {rhythm['cuts_per_second']} coupes/s, "
          f"plan moyen {rhythm['shot_duration_mean']} s (médiane {rhythm['shot_duration_median']} s), "
          f"1er plan {rhythm['first_shot_duration']} s")
    if visual:
        print(f"Image  : luminosité {visual['brightness_mean']}/255, contraste {visual['contrast_std']}, "
              f"saturation {visual['saturation_mean']}, palette {[c['hex'] for c in visual['palette']]}")
    if audio.get("has_audio"):
        print(f"Audio  : {audio.get('loudness_lufs')} LUFS, tempo ~{audio.get('tempo_bpm_estimate')} BPM "
              f"(confiance {audio.get('tempo_confidence')}), coupes sur temps fort : {audio.get('cuts_on_audio_peak_ratio')}")
    zooms = [s for s in shots if (s.get("zoom_estimate") or 1) > 1.04]
    print(f"Zooms  : {len(zooms)}/{len(shots)} plans avec un push-in détecté")
    print(f"\nÀ REGARDER maintenant (Read sur ces images) :\n  {out}/sheet_start_*.jpg  {out}/sheet_mid_*.jpg  {out}/cuts/*.jpg")
    print(f"Données : {out}/analysis.json\nBrouillon : {out}/recipe.draft.json")


if __name__ == "__main__":
    main()
