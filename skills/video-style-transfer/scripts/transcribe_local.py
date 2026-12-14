#!/usr/bin/env python3
"""
transcribe_local.py - Transcription mot à mot EN LOCAL (gratuit, sans clé API) avec faster-whisper.
Sortie : JSON {"words":[{"text","start","end"}]} utilisable par apply_recipe.py (--words).

  pip install faster-whisper
  python3 transcribe_local.py ma_video.mp4 --out mots.json [--lang fr] [--model small]

NB : le 1er lancement télécharge le modèle (accès internet nécessaire). Pas testé dans le conteneur de
création (réseau restreint) : à tester sur ta machine avec une vidéo courte.
"""
import argparse, json, sys

ap = argparse.ArgumentParser()
ap.add_argument("video"); ap.add_argument("--out", required=True)
ap.add_argument("--lang", default="fr"); ap.add_argument("--model", default="small")
a = ap.parse_args()
try:
    from faster_whisper import WhisperModel
except ImportError:
    sys.exit("Installe d'abord : pip install faster-whisper")
model = WhisperModel(a.model, compute_type="int8")
segs, _ = model.transcribe(a.video, language=a.lang, word_timestamps=True, vad_filter=True)
words = [{"text": w.word.strip(), "start": round(w.start, 3), "end": round(w.end, 3)}
         for s in segs for w in (s.words or []) if w.word.strip()]
json.dump({"words": words}, open(a.out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
print(f"{len(words)} mots -> {a.out}")
