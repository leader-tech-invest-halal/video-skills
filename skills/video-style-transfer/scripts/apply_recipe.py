#!/usr/bin/env python3
"""
apply_recipe.py - Applique une RECETTE (recipe.json) à TES vidéos avec ffmpeg.

Gère : rythme des plans, zooms (push-in/pull-out), vitesse, transitions (cut, fondu, flash, glissé...),
étalonnage qui s'ADAPTE à tes images, textes animés (fade / pop / slide_up), sous-titres mot par mot,
musique avec ducking, sons sur les coupes, normalisation du volume.
Tout est rendu en UN SEUL encodage ; les sous-titres sont posés en dernier (sinon les overlays les cachent).

Ce que ffmpeg ne sait pas faire (3D, particules, typographie cinétique élaborée...) :
voir SKILL.md, section "Au-delà de ffmpeg".

Usage :
  python3 apply_recipe.py --recipe recette.json --source mes_images.mp4 --out resultat.mp4 \
      --var hook="Tu fais cette erreur ?" --var cta="Abonne-toi" [--words mots.json] [--music son.mp3]
"""
import argparse
import glob
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

import numpy as np
from PIL import Image

XFADE = {"fade": "fade", "dissolve": "dissolve", "flash": "fadewhite", "dip_black": "fadeblack",
         "slide_left": "slideleft", "slide_right": "slideright", "slide_up": "slideup",
         "slide_down": "slidedown", "wipe": "wipeleft", "zoom": "zoomin", "pixelize": "pixelize",
         "circle": "circleopen"}
DEFAULT_TRANSITION_DUR = {"flash": 0.12, "fade": 0.25, "dissolve": 0.25, "dip_black": 0.3}
EASES = {  # p dans [0,1] -> expression ffmpeg
    "linear": "({p})",
    "in": "pow({p},2)",
    "out": "(1-pow(1-({p}),2))",
    "inout": "(({p})*({p})*(3-2*({p})))",
}
FONT_CANDIDATES = {
    "bold": ["Montserrat-ExtraBold", "Montserrat-Bold", "Inter-Bold", "Poppins-Bold", "Arial Bold", "Arialbd",
             "Helvetica-Bold", "HelveticaNeue-Bold", "Impact", "LiberationSans-Bold", "NotoSans-Bold", "DejaVuSans-Bold"],
    "regular": ["Inter-Regular", "Arial", "Helvetica", "LiberationSans-Regular", "NotoSans-Regular", "DejaVuSans"],
    "serif": ["Georgia", "TimesNewRoman", "LiberationSerif-Regular", "DejaVuSerif"],
}
FONT_DIRS = ["/usr/share/fonts", "/usr/local/share/fonts", os.path.expanduser("~/.fonts"),
             os.path.expanduser("~/Library/Fonts"), "/Library/Fonts", "/System/Library/Fonts",
             "/System/Library/Fonts/Supplemental", "C:/Windows/Fonts"]


def sh(cmd, check=True):
    r = subprocess.run(cmd, capture_output=True, text=True)
    if check and r.returncode != 0:
        sys.exit("Commande échouée :\n  " + " ".join(map(str, cmd[:12])) + " ...\n" + r.stderr[-2500:])
    return r


def probe(path):
    r = sh(["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)])
    j = json.loads(r.stdout)
    v = next(s for s in j["streams"] if s["codec_type"] == "video")
    return {"duration": float(j["format"]["duration"]), "has_audio": any(s["codec_type"] == "audio" for s in j["streams"]),
            "w": int(v["width"]), "h": int(v["height"])}


def find_font(kind="bold", explicit=None):
    if explicit and Path(explicit).exists():
        return explicit
    files = []
    for d in FONT_DIRS:
        files += glob.glob(os.path.join(d, "**", "*.[to]tf"), recursive=True)
    norm = lambda s: re.sub(r"[^a-z0-9]", "", s.lower())
    for name in FONT_CANDIDATES.get(kind, FONT_CANDIDATES["bold"]):
        for f in files:
            if norm(name) == norm(Path(f).stem):
                return f
    for f in files:
        if norm(Path(f).stem).endswith("bold") and kind == "bold":
            return f
    if files:
        return files[0]
    sys.exit("Aucune police trouvée : donne un fichier .ttf via recipe.font_file")


def hex_to_ff(c, default="white"):
    return default if not c else c.replace("#", "0x")


def hex_to_ass(c, alpha="00"):
    c = (c or "#FFFFFF").lstrip("#")
    r, g, b = c[0:2], c[2:4], c[4:6]
    return f"&H{alpha}{b}{g}{r}".upper()


# ------------------------------------------------------------------ étalonnage adaptatif
def source_stats(path, dur, n=6):
    vals, sats = [], []
    for k in range(n):
        t = dur * (k + 0.5) / n
        r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(path),
                            "-frames:v", "1", "-vf", "scale=96:-2", "-f", "image2pipe", "-vcodec", "png", "-"],
                           capture_output=True)
        if r.returncode == 0 and r.stdout:
            import io
            im = Image.open(io.BytesIO(r.stdout)).convert("RGB")
            a = np.asarray(im, dtype=np.float32)
            vals.append(a.mean(axis=2).ravel())
            sats.append(float(np.asarray(im.convert("HSV"))[..., 1].mean()) / 255.0)
    if not vals:
        return None
    g = np.concatenate(vals)
    return {"brightness_mean": float(g.mean()), "contrast_std": float(g.std()), "saturation_mean": float(np.mean(sats))}


def grade_filter(grade, src_stats):
    """Renvoie une chaîne de filtres ffmpeg, ou ''. Si grade.target existe -> on rapproche l'image source de la cible."""
    if not grade:
        return ""
    clamp = lambda x, lo, hi: max(lo, min(hi, x))
    strength = float(grade.get("strength", 0.7))
    b, c, s, g = float(grade.get("brightness", 0.0)), float(grade.get("contrast", 1.0)), \
        float(grade.get("saturation", 1.0)), float(grade.get("gamma", 1.0))
    tgt = grade.get("target") or {}
    if tgt.get("brightness_mean") is not None and src_stats:
        b += clamp((tgt["brightness_mean"] - src_stats["brightness_mean"]) / 255.0 * 0.8, -0.15, 0.15) * strength
        c *= 1 + (clamp(tgt["contrast_std"] / max(src_stats["contrast_std"], 1), 0.8, 1.35) - 1) * strength
        s *= 1 + (clamp(tgt["saturation_mean"] / max(src_stats["saturation_mean"], 0.02), 0.7, 1.5) - 1) * strength
    parts = [f"eq=brightness={b:.3f}:contrast={c:.3f}:saturation={s:.3f}:gamma={g:.3f}"]
    warm = float(grade.get("warmth", 0.0))
    if abs(warm) > 1e-3:
        parts.append(f"colorbalance=rs={warm * 0.12:.3f}:bs={-warm * 0.12:.3f}")
    if grade.get("vignette"):
        parts.append("vignette=PI/5")
    if grade.get("grain"):
        parts.append(f"noise=alls={int(grade['grain'])}:allf=t")
    return ",".join(parts)


# ------------------------------------------------------------------ textes
POS_Y = {"top": "h*0.14", "center": "(h-text_h)/2", "upper_third": "h*0.30",
         "lower_third": "h*0.62", "bottom": "h*0.70"}  # 'bottom' évite l'interface Reels/TikTok


def render_texts(texts, beat_dur, W, H, font, variables, tmpdir, tag):
    chain = []
    for k, t in enumerate(texts or []):
        content = t.get("content", "")
        missing = re.findall(r"\{\{(\w+)\}\}", content)
        content = re.sub(r"\{\{(\w+)\}\}", lambda m: variables.get(m.group(1), "\0"), content)
        if "\0" in content:
            print(f"  ! texte ignoré (variable manquante {missing}) -> utilise --var nom=valeur")
            continue
        if t.get("uppercase"):
            content = content.upper()
        size = max(int(float(t.get("size", 0.06)) * H), 12)
        maxc = max(int(W * 0.84 / (0.56 * size)), 6)
        def balanced(line):
            n = max(math.ceil(len(line) / maxc), 1)
            return textwrap.fill(line, math.ceil(len(line) / n) + 2, break_long_words=False)
        content = "\n".join(balanced(line) for line in content.split("\n"))
        tf = Path(tmpdir) / f"txt_{tag}_{k}.txt"
        tf.write_text(content, encoding="utf-8")
        s = float(t.get("start", 0.0))
        e = t.get("end")
        e = beat_dur if e in (None, "end") else min(float(e), beat_dur)
        ff = find_font(t.get("font", "bold"), t.get("font_file") or font)
        anim = t.get("anim", "fade")
        fs, y_expr, alpha = str(size), POS_Y.get(t.get("position", "center"), POS_Y["center"]), "1"
        if anim == "fade":
            alpha = f"min(1,max(0,(t-{s})/0.2))*min(1,max(0,({e}-t)/0.15))"
        elif anim == "pop":
            p = f"min(1,max(0,(t-{s})/0.22))"
            fs = f"{size}*(0.55+0.45*(1-pow(1-{p},3))+0.10*sin({p}*PI))"
            alpha = f"min(1,max(0,(t-{s})/0.06))"
        elif anim == "slide_up":
            p = f"min(1,max(0,(t-{s})/0.3))"
            y_expr = f"({y_expr})+(1-(1-pow(1-{p},3)))*h*0.04"
            alpha = f"{p}"
        args = [f"textfile='{tf.as_posix()}'", f"fontfile='{ff}'", f"fontsize='{fs}'",
                f"fontcolor={hex_to_ff(t.get('color'), 'white')}", f"alpha='{alpha}'",
                "x=(w-text_w)/2", f"y='{y_expr}'", f"enable='between(t,{s},{e})'", "line_spacing=8", "text_align=C"]
        if t.get("stroke", 0):
            args += [f"borderw={int(float(t['stroke']) * size)}", f"bordercolor={hex_to_ff(t.get('stroke_color'), 'black')}"]
        if t.get("shadow", True):
            args += ["shadowx=2", "shadowy=2", "shadowcolor=black@0.6"]
        if t.get("box"):
            args += ["box=1", f"boxcolor={hex_to_ff(t['box'])}@0.75", f"boxborderw={int(size * 0.35)}"]
        chain.append("drawtext=" + ":".join(args))
    return ",".join(chain)


# ------------------------------------------------------------------ sous-titres
def load_words(path):
    j = json.load(open(path, encoding="utf-8"))
    words = j["words"] if isinstance(j, dict) else j
    out = []
    for w in words:
        if w.get("type", "word") not in ("word", None):
            continue  # ElevenLabs : on ignore spacing / audio_event
        txt = (w.get("text") or w.get("word") or "").strip()
        if txt:
            out.append({"text": txt, "start": float(w["start"]), "end": float(w["end"])})
    return out


def remap_words(words, windows):
    """windows: (src_start, src_end, out_start, speed). Convertit le temps source -> temps de sortie."""
    out = []
    for w in words:
        for (ss, se, os_, sp) in windows:
            mid = (w["start"] + w["end"]) / 2
            if ss <= mid < se:
                st = os_ + max(w["start"] - ss, 0) / sp
                out.append({"text": w["text"], "start": st, "end": max(os_ + (min(w["end"], se) - ss) / sp, st + 0.05)})
                break
    return out


def build_ass(words, cap, W, H, font_name, path):
    size = int(float(cap.get("size", 0.055)) * H)
    base, hi = cap.get("color", "#FFFFFF"), cap.get("highlight", "#FFD400")
    margin_v = int(H * {"bottom": 0.18, "lower_third": 0.30, "center": 0.47, "top": 0.80}.get(cap.get("position", "lower_third"), 0.30))
    per = int(cap.get("words_per_line", 3))
    style = cap.get("style", "karaoke")
    hdr = (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 2\n\n[V4+ Styles]\n"
           "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,Bold,Italic,Underline,"
           "StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,Alignment,MarginL,MarginR,MarginV,Encoding\n"
           f"Style: Cap,{font_name},{size},{hex_to_ass(base)},{hex_to_ass(base)},&H00000000,&H80000000,-1,0,0,0,100,100,0,0,1,"
           f"{max(2, size // 12)},0,2,{int(W * 0.06)},{int(W * 0.06)},{margin_v},1\n\n[Events]\n"
           "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text\n")
    ts = lambda t: f"{int(t // 3600)}:{int(t % 3600 // 60):02d}:{t % 60:05.2f}"
    txt = (lambda x: x.upper()) if cap.get("uppercase", True) else (lambda x: x)
    lines = []
    for i in range(0, len(words), per):
        chunk = words[i:i + per]
        for j, w in enumerate(chunk):
            end = chunk[j + 1]["start"] if j + 1 < len(chunk) else w["end"] + 0.15
            if style == "karaoke":
                body = " ".join((f"{{\\c{hex_to_ass(hi)}}}{txt(x['text'])}{{\\c{hex_to_ass(base)}}}" if m == j else txt(x["text"]))
                                for m, x in enumerate(chunk))
            else:
                body = " ".join(txt(x["text"]) for x in chunk)
                if j > 0:
                    continue
                end = chunk[-1]["end"] + 0.1
            lines.append(f"Dialogue: 0,{ts(w['start'])},{ts(end)},Cap,,0,0,0,,{body}")
    Path(path).write_text(hdr + "\n".join(lines) + "\n", encoding="utf-8")


# ------------------------------------------------------------------ programme principal
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recipe", required=True)
    ap.add_argument("--source", nargs="+", required=True, help="tes vidéos (plusieurs = alternées plan par plan)")
    ap.add_argument("--out", required=True)
    ap.add_argument("--var", action="append", default=[], help="nom=valeur pour les {{nom}} des textes")
    ap.add_argument("--words", help="transcription mot à mot (JSON) de la 1re source, pour les sous-titres")
    ap.add_argument("--music", help="fichier audio de fond (dont tu as les droits)")
    ap.add_argument("--sfx", help="petit son placé sur chaque coupe")
    ap.add_argument("--duration", type=float, help="durée totale cible : étire/compresse tous les plans proportionnellement")
    ap.add_argument("--mode", choices=["continuous", "spread"], default="continuous",
                    help="continuous = la source défile dans l'ordre (parole continue) ; spread = plans répartis sur toute la source")
    ap.add_argument("--start", type=float, default=0.0, help="point de départ dans la source (s)")
    ap.add_argument("--snap", type=float, default=0.45,
                    help="avec --words : tolérance (s) pour caler une coupe sur le silence le plus proche entre deux mots")
    ap.add_argument("--fps", type=int); ap.add_argument("--preview", action="store_true", help="rendu rapide, 540 px de large")
    ap.add_argument("--keep-filter-script", action="store_true")
    a = ap.parse_args()

    R = json.load(open(a.recipe, encoding="utf-8"))
    variables = dict(v.split("=", 1) for v in a.var)
    cv = R.get("canvas", {"width": 1080, "height": 1920, "fps": 30})
    W, H, FPS = cv["width"], cv["height"], a.fps or cv.get("fps", 30)
    if a.preview:
        H, W = int(H * 540 / W) // 2 * 2, 540
    sources = [probe(s) for s in a.source]
    beats = R["beats"]
    # --- durées (avec mise à l'échelle optionnelle)
    durs = [float(b["dur"]) for b in beats]
    if a.duration:
        k = a.duration / sum(durs)
        durs = [d * k for d in durs]
    trans = []
    for i, b in enumerate(beats):
        t = b.get("transition_in", "cut")
        trans.append(("cut", 0.0) if i == 0 or t not in XFADE else
                     (t, min(float(b.get("transition_dur", DEFAULT_TRANSITION_DUR.get(t, 0.2))), durs[i - 1] * 0.45, durs[i] * 0.45)))
    for i, b in enumerate(beats):
        if b.get("transition_in", "cut") not in ("cut",) + tuple(XFADE) and i > 0:
            print(f"  ! transition inconnue '{b['transition_in']}' au plan {i} -> cut (valeurs : cut, {', '.join(XFADE)})")

    # --- fenêtres de source pour chaque plan
    cursors = [a.start if len(sources) == 1 else 0.0] * len(sources)
    windows, inputs = [], []
    out_t = 0.0
    gaps = []   # milieux des silences entre mots de la source 0 (points de coupe "propres")
    ideal_end = a.start      # fin "idéale" du plan courant (rythme du modèle) : évite que l'erreur s'accumule
    orig_durs = list(durs)
    if a.words and a.mode == "continuous" and len(sources) == 1:
        ws = load_words(a.words)
        gaps = [(ws[k]["end"] + ws[k + 1]["start"]) / 2 for k in range(len(ws) - 1)]
    for i, b in enumerate(beats):
        si = i % len(sources)
        src = sources[si]
        speed = float(b.get("speed", 1.0))
        ext = trans[i + 1][1] if i + 1 < len(beats) else 0.0          # queue consommée par la transition suivante
        ideal_end += orig_durs[i] * speed
        if gaps and i + 1 < len(beats) and ideal_end < src["duration"]:
            proposed = ideal_end
            near = min(gaps, key=lambda g_: abs(g_ - proposed))
            if abs(near - proposed) <= a.snap and near - cursors[0] >= 0.35 * speed:
                durs[i] = (near - cursors[0]) / speed     # on ne coupe jamais au milieu d'un mot
        need = (durs[i] + ext) * speed
        if a.mode == "spread" and len(beats) > 1:
            ss = (src["duration"] - need) * (i // len(sources)) / max((len(beats) - 1) // len(sources), 1)
        else:
            ss = cursors[si]
            if ss + need > src["duration"]:      # fin de source : on reboucle au début
                ss = 0.0
        ss = max(0.0, min(ss, max(src["duration"] - need, 0)))
        cursors[si] = ss + durs[i] * speed
        windows.append({"src": si, "ss": ss, "need": need, "speed": speed, "out": out_t, "dur": durs[i], "ext": ext})
        out_t += durs[i]
    total = out_t

    # --- étalonnage adaptatif (par source)
    stats = [source_stats(a.source[i], sources[i]["duration"]) if R.get("grade", {}).get("target") else None
             for i in range(len(sources))]
    font = R.get("font_file")
    tmpdir = tempfile.mkdtemp(prefix="recipe_")

    # --- graphe de filtres
    ff_inputs, g = [], []
    for i, w in enumerate(windows):
        ff_inputs += ["-ss", f"{w['ss']:.3f}", "-t", f"{w['need']:.3f}", "-i", str(a.source[w["src"]])]
        b = beats[i]
        L = w["dur"] + w["ext"]            # durée réelle du clip (avec queue)
        sp = w["speed"]
        zm = b.get("zoom")
        v = [f"setpts=(PTS-STARTPTS)/{sp}", f"fps={FPS}"]
        if b.get("framing") == "contain_blur":
            pass  # géré plus bas via split
        v += [f"scale={W}:{H}:force_original_aspect_ratio=increase", f"crop={W}:{H}", "setsar=1"]
        if zm and abs(float(zm.get("to", 1)) - float(zm.get("from", 1))) > 1e-3:
            z0, z1 = float(zm.get("from", 1.0)), float(zm.get("to", 1.0))
            p = f"min(t/{max(w['dur'], 0.05):.3f},1)"
            e = EASES.get(zm.get("ease", "out"), EASES["out"]).format(p=p)
            Z = f"({z0}+({z1}-{z0})*{e})"
            v += [f"scale=w='trunc({W}*{Z}/2)*2':h='trunc({H}*{Z}/2)*2':eval=frame:flags=bicubic",
                  f"crop={W}:{H}:'(in_w-{W})/2':'(in_h-{H})/2'"]
        gf = grade_filter(R.get("grade"), stats[w["src"]])
        if gf:
            v.append(gf)
        tx = render_texts(b.get("texts"), w["dur"], W, H, font, variables, tmpdir, str(i))
        if tx:
            v.append(tx)
        v += ["format=yuv420p", f"fps={FPS}", f"settb=1/{FPS}"]
        g.append(f"[{i}:v]" + ",".join(v) + f"[v{i}]")
        # audio du plan
        if sources[w["src"]]["has_audio"]:
            at = [f"asetpts=PTS-STARTPTS"]
            if abs(sp - 1) > 1e-3:
                at.append(f"atempo={sp}")
            at += ["aresample=48000", "aformat=sample_fmts=fltp:channel_layouts=stereo",
                   f"afade=t=in:st=0:d=0.03", f"afade=t=out:st={max(L - 0.03, 0):.3f}:d=0.03", f"atrim=0:{L:.3f}"]
            g.append(f"[{i}:a]" + ",".join(at) + f"[a{i}]")
        else:
            g.append(f"anullsrc=r=48000:cl=stereo,atrim=0:{L:.3f}[a{i}]")

    # --- assemblage : cut = concat, autre = xfade / acrossfade
    accv, acca, acc_len = "v0", "a0", windows[0]["dur"] + windows[0]["ext"]
    for i in range(1, len(windows)):
        L = windows[i]["dur"] + windows[i]["ext"]
        name, d = trans[i]
        if name == "cut":
            g.append(f"[{accv}][v{i}]concat=n=2:v=1:a=0,fps={FPS},settb=1/{FPS}[cv{i}]")
            g.append(f"[{acca}][a{i}]concat=n=2:v=0:a=1[ca{i}]")
            acc_len += L
        else:
            g.append(f"[{accv}][v{i}]xfade=transition={XFADE[name]}:duration={d:.3f}:offset={acc_len - d:.3f},fps={FPS},settb=1/{FPS}[cv{i}]")
            g.append(f"[{acca}][a{i}]acrossfade=d={d:.3f}[ca{i}]")
            acc_len += L - d
        accv, acca = f"cv{i}", f"ca{i}"

    # --- sous-titres (EN DERNIER sur la vidéo)
    cap = R.get("captions") or {}
    last_v = accv
    if cap.get("enabled") and a.words:
        wl = [(w["ss"], w["ss"] + w["dur"] * w["speed"], w["out"], w["speed"]) for w in windows if w["src"] == 0]
        words = remap_words(load_words(a.words), wl)
        if words:
            ass = Path(tmpdir) / "captions.ass"
            fam = Path(find_font(cap.get("font", "bold"), cap.get("font_file"))).stem.replace("-", " ")
            build_ass(words, cap, W, H, fam, ass)
            fdir = str(Path(find_font(cap.get("font", "bold"), cap.get("font_file"))).parent)
            g.append(f"[{last_v}]ass='{ass.as_posix()}':fontsdir='{fdir}'[vcap]")
            last_v = "vcap"
        else:
            print("  ! --words fourni mais aucun mot ne tombe dans les plans retenus : pas de sous-titres.")
    elif cap.get("enabled") and not a.words:
        print("  ! la recette demande des sous-titres mais --words n'est pas fourni : ignorés.")

    # --- audio : voix + musique (ducking) + sfx + loudness
    au = R.get("audio", {})
    n_in = len(windows)
    extra = []
    voice = acca
    if not au.get("keep_source_voice", True):
        g.append(f"[{acca}]volume=0[voice]"); voice = "voice"
    mix = [voice]
    if a.music:
        ff_inputs += ["-stream_loop", "-1", "-i", a.music]
        mi = n_in
        mv = float((au.get("music") or {}).get("volume", 0.22))
        g.append(f"[{mi}:a]atrim=0:{total:.3f},asetpts=PTS-STARTPTS,aresample=48000,aformat=channel_layouts=stereo,"
                 f"volume={mv},afade=t=in:d=0.5,afade=t=out:st={max(total - 1.2, 0):.2f}:d=1.2[mus]")
        if (au.get("music") or {}).get("duck", True) and au.get("keep_source_voice", True):
            g.append(f"[{voice}]asplit=2[vo1][vo2]")
            g.append("[mus][vo2]sidechaincompress=threshold=0.04:ratio=8:attack=20:release=350[musd]")
            mix = ["vo1", "musd"]
        else:
            mix = [voice, "mus"]
    if a.sfx:
        ff_inputs += ["-i", a.sfx]
        si = n_in + (1 if a.music else 0)
        cut_times = [w["out"] for w in windows[1:]]
        if cut_times:
            labs = "".join(f"[s{k}]" for k in range(len(cut_times)))
            g.append(f"[{si}:a]aresample=48000,aformat=channel_layouts=stereo,volume=0.6,asplit={len(cut_times)}{labs}")
            for k, t in enumerate(cut_times):
                g.append(f"[s{k}]adelay={int(t * 1000)}|{int(t * 1000)}[sd{k}]")
            mix += [f"sd{k}" for k in range(len(cut_times))]
    if len(mix) > 1:
        g.append("".join(f"[{m}]" for m in mix) + f"amix=inputs={len(mix)}:normalize=0:duration=first[amix]")
        a_last = "amix"
    else:
        a_last = mix[0]
    lufs = au.get("loudness_target_lufs", -14)
    g.append(f"[{a_last}]loudnorm=I={lufs}:TP=-1.5:LRA=11[aout]")

    script = Path(tmpdir) / "graph.txt"
    script.write_text(";\n".join(g))
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + ff_inputs + \
          ["-filter_complex_script", str(script), "-map", f"[{last_v}]", "-map", "[aout]",
           "-t", f"{total:.3f}", "-c:v", "libx264", "-preset", "veryfast" if a.preview else "medium",
           "-crf", "23" if a.preview else "18", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "192k",
           "-movflags", "+faststart", str(a.out)]
    print(f"Rendu : {len(beats)} plans, {total:.1f} s, {W}x{H}@{FPS} -> {a.out}")
    sh(cmd)
    if a.keep_filter_script:
        print("graphe :", script)
    info = probe(a.out)
    print(f"OK  durée {info['duration']:.2f}s (attendu {total:.2f}s), {info['w']}x{info['h']}")


if __name__ == "__main__":
    main()
