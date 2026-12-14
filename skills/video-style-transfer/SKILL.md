---
name: video-style-transfer
description: Copier le style de montage d'une vidéo modèle (Reel Instagram, TikTok, Short...) et l'appliquer aux vidéos de l'utilisateur. Analyse le modèle (coupes, rythme, zooms, transitions, texte, sous-titres, couleurs, son), en tire une "recette" réutilisable, puis la rend sur les images de l'utilisateur en s'adaptant à chaque vidéo. À utiliser pour "fais la même animation que cette vidéo", "reproduis ce montage", "applique ce style à ma vidéo", "garde cette recette pour mes prochaines vidéos".
---

# Video Style Transfer — copier un modèle, l'adapter à chaque vidéo

Principe : on ne **clone pas** la vidéo modèle, on en extrait une **recette** (rythme + effets + habillage),
puis on la rejoue sur **les images de l'utilisateur**. La recette est sauvegardée et réutilisable.

L'utilisateur est étudiant en communication digitale, pas développeur : explique en français simple, étape par étape,
sans jargon inutile. Distingue toujours ce qui est **mesuré** (🔬), **observé à l'œil** (👁) et **supposé** (❓).

## Ce dont tu as besoin

| Entrée | Remarque |
|---|---|
| **Vidéo modèle** (fichier .mp4/.mov) | Si c'est un Reel Instagram : l'utilisateur doit fournir le fichier. Ne tente pas de contourner une protection. |
| **Vidéo(s) de l'utilisateur** | Une ou plusieurs. Plusieurs = plans alternés (type B-roll / montage). |
| **Textes à placer** | Hook, CTA, titres... (variables `{{hook}}`, `{{cta}}` dans la recette). |
| *(option)* **Transcription mot à mot** | Pour les sous-titres animés et pour couper entre les mots (jamais au milieu). |
| *(option)* **Musique** | Seulement un fichier dont l'utilisateur a les droits. |

Outils : `ffmpeg`/`ffprobe`, `python3` avec `numpy` et `Pillow`. Vérifie avec `ffmpeg -version` avant de commencer.
Les scripts sont dans `scripts/` à côté de ce fichier.

## Limites honnêtes (à dire à l'utilisateur)

- **Copié** : structure, rythme, zooms, transitions simples, position/style/animation du texte, sous-titres, étalonnage approximatif, tempo.
- **Pas copié** : la musique, les visages, les logos, les images de l'auteur du modèle (droits d'auteur). On reproduit une **technique de montage**, pas le contenu.
- **Approximatif** : police exacte (substituée par la plus proche), effets 3D/particules/typographie cinétique complexe (voir « Au-delà de ffmpeg »).
- Le zoom estimé est un ordre de grandeur (±10-25 % mesuré en test), pas une valeur exacte.

## Étape 1 — Analyser le modèle

```bash
python3 scripts/analyze_reference.py modele.mp4 --out analyse_modele/
```

Produit : `analysis.json` (🔬 mesures), `sheet_start_*.jpg` / `sheet_mid_*.jpg` (planches de contact par plan),
`cuts/cut_*.jpg` (7 images consécutives autour de chaque coupe, de −3f à +3f), `recipe.draft.json` (brouillon).

Si le nombre de plans paraît faux (trop/pas assez), relance avec `--scene-threshold 0.2` (plus sensible) ou `0.45` (moins).

## Étape 2 — REGARDER (obligatoire)

Les mesures ne disent ni le style du texte ni le type de transition. **Ouvre les images avec Read** :

1. `sheet_start_*.jpg` et `sheet_mid_*.jpg` : structure globale, cadrage, texte à l'écran, sous-titres, palette.
2. `cuts/cut_*.jpg` : une bande de 7 images (-3f…+3f) par coupe. Identifie la transition :
   - changement net entre -1f et 0f (0f = 1re image du nouveau plan) → **cut** ;
   - image blanche/claire au milieu → **flash** ; noire → **dip_black** ;
   - mélange progressif → **fade/dissolve** ;
   - image qui glisse → **slide_left/right/up** ; zoom brusque → **zoom**.
3. Pour un détail (police, ombre, contour, position), extrais une image plein format :
   `ffmpeg -ss 2.3 -i modele.mp4 -frames:v 1 -q:v 2 detail.jpg`

Ne devine pas. Si tu ne distingues pas quelque chose, dis-le et note ❓.

## Étape 3 — Écrire la recette

Copie `recipe.draft.json` → `recipes/<nom>.json` et remplace tous les `TODO_*`.
Le format complet est dans `references/recipe-schema.md`. Exemple prêt à adapter : `recipes/example-punchy-reel.json`.

Pour chaque plan (`beats[]`) : durée, zoom, transition d'entrée, textes (position, taille, animation, couleur, contour, fond).
Au global : `grade` (étalonnage), `captions` (sous-titres), `audio`.

**Rends la recette réutilisable** : mets les textes en variables (`{{hook}}`, `{{cta}}`), garde le rythme et les effets,
pas le contenu. C'est ce qui permet de l'appliquer à n'importe quelle vidéo.

## Étape 4 — Confirmer avec l'utilisateur AVANT de rendre

Présente la recette en 6-8 lignes en français (format, nombre de plans, rythme, transitions, texte, sous-titres, son),
liste ce qui ne sera pas reproduit à l'identique, et demande : les textes (`hook`, `cta`...), la musique (droits ?),
la durée visée. Attends sa validation.

## Étape 5 — Appliquer à SES vidéos

```bash
python3 scripts/apply_recipe.py --recipe recipes/<nom>.json --source ma_video.mp4 --out resultat.mp4 \
    --var hook="Ton texte d'accroche" --var cta="Abonne-toi" \
    [--words mots.json] [--music fond.mp3] [--sfx whoosh.wav] [--duration 15] [--preview]
```

Ce qui s'adapte automatiquement à chaque vidéo :
- **Format** : tes images sont recadrées au format de la recette (ex. 16:9 → 9:16).
- **Couleurs** : si la recette a `grade.target`, l'image est rapprochée du modèle *en tenant compte de l'état de ta vidéo* (plus ou moins de contraste/saturation selon le cas, borné).
- **Durée** : `--duration 15` étire/compresse tous les plans proportionnellement.
- **Parole** : avec `--words`, les coupes sont **calées sur les silences entre mots** (jamais au milieu d'un mot), les sous-titres suivent.
- **Plusieurs vidéos** : `--source a.mp4 b.mp4 c.mp4` alterne les sources plan par plan.
- `--mode spread` répartit les plans sur toute la source (montage de moments) ; `continuous` (défaut) fait défiler la source dans l'ordre (parole).
- `--preview` : rendu rapide en 540 px pour valider avant le rendu final.

Transcription mot à mot : soit le JSON de `skills/video-use` (ElevenLabs Scribe, clé API requise), soit
`python3 scripts/transcribe_local.py ma_video.mp4 --out mots.json` (Whisper local, gratuit, nécessite `pip install faster-whisper`).

## Étape 6 — Vérifier avant de montrer

1. `ffprobe` : durée et résolution attendues.
2. `python3 scripts/compare.py modele.mp4 resultat.mp4 --recipe recipes/<nom>.json --out comparaison.jpg` puis **ouvre l'image** :
   modèle en haut, résultat en bas, mêmes instants. Cherche : texte coupé/illisible, sous-titres cachés, zoom trop fort, coupe au mauvais moment.
3. **Mesure le son** (tu ne peux pas l'écouter) : `ffmpeg -i resultat.mp4 -af ebur128=peak=true -f null -`.
   Cible Instagram/TikTok ≈ −14 LUFS, pic < −1 dBFS. La normalisation en une passe est imprécise sur les clips très courts
   (écart de 2-3 LU observé en test) : si l'écart dépasse 2 LU, ajuste `audio.loudness_target_lufs` dans la recette (ex. −16 si le rendu est trop fort), re-rends et re-mesure.
4. Maximum **3 boucles** corriger → re-rendre → re-vérifier, puis dis clairement ce qui reste imparfait.

## Étape 7 — Sauvegarder

Garde `recipes/<nom>.json` + une note (source du modèle, date, ce qui est approximatif). Prochaine fois :
« applique la recette `<nom>` à cette vidéo » → étapes 5 et 6 seulement.

## Au-delà de ffmpeg (motion design avancé)

`apply_recipe.py` couvre le montage « Reel » courant. Pour ce qui dépasse (typographie cinétique, 3D, particules, UI animée,
transitions guidées par le mouvement), génère une **animation HTML → vidéo** puis superpose-la :
- règles de mouvement et transitions : `../motion-doctrine`, `../cut-the-curve`, `../seam-craft` ;
- calques animés sur talking-head : `../hyperframes-video-beats` ;
- montage de formats courts complet : `../short-form-edit` ; coupes de silences/erreurs : `../cut-silences`, `../cut-mistakes` ;
- montage conversationnel avec transcription : `../video-use`.

Ces skills s'appuient sur HyperFrames (`npx hyperframes`, Node 22+). Avant de l'utiliser, dis à l'utilisateur que certaines
fonctions d'HyperFrames sont payantes (« Pro ») et que l'outil peut envoyer des statistiques d'usage : demande son accord.

## Règles dures (production)

1. Sous-titres posés **en dernier** dans la chaîne de filtres (sinon cachés par les overlays) — déjà fait par `apply_recipe.py`.
2. **Un seul encodage** : ne pas ré-encoder des plans intermédiaires.
3. Fondu audio de 30 ms à chaque coupe (anti-clic) — déjà fait.
4. Ne jamais couper au milieu d'un mot ; garder les mots entiers.
5. Zones de sécurité : texte à ≥ 18 % du bas et loin des bords (interface Reels/TikTok) — `position: "bottom"` en tient compte.
6. Écrire les sorties dans un dossier de travail, jamais dans le dossier du skill.
7. Ne jamais réutiliser musique, visages, logos ou images d'un tiers sans droits.
