# video-skills — montage, coupes et motion design avec Claude

Boîte à outils pour dire à Claude : « voici une vidéo modèle, fais la même animation sur ma vidéo ».

## Ce qu'il y a dedans

| Skill | Origine | Licence | Rôle |
|---|---|---|---|
| **video-style-transfer** | **Créé pour toi** (ce dossier) | — | Analyse une vidéo modèle → recette réutilisable → l'applique à tes vidéos (rythme, zooms, transitions, texte animé, sous-titres, couleurs, son) |
| **video-use** | [browser-use/video-use](https://github.com/browser-use/video-use) | MIT | Montage par conversation : coupes sur transcription, étalonnage, sous-titres, animations |
| **cut-silences**, **cut-mistakes** | [nateherkai/herk-edit-kit](https://github.com/nateherkai/herk-edit-kit) | MIT | Supprimer silences, bégaiements, faux départs d'une vidéo face caméra |
| **short-form-edit** | herk-edit-kit | MIT | Reel / Short complet : accroche, B-roll, sous-titres, sons |
| **hyperframes-video-beats** | herk-edit-kit | MIT | Calques animés (bandeaux, plein écran) synchronisés à la parole |
| **motion-doctrine**, **cut-the-curve**, **seam-craft** | [heygen-com/hyperframes](https://github.com/heygen-com/hyperframes) | Apache-2.0 | Règles de motion design : transitions fluides, enchaînements |

Les licences sont dans `licenses/`. Les fichiers tiers sont copiés **sans modification**.

## Pourquoi un skill créé sur mesure ?

Aucun skill GitHub trouvé ne fait « appliquer le style d'une vidéo modèle à MES images » gratuitement :
- `reverse-any-video` (HyperFrames) **reconstruit la vidéo originale** (un clone, pas une adaptation) et exige **HyperFrames Pro (payant)** ;
- `video-use` et `herk-edit-kit` sont excellents pour **couper et monter tes rushes**, mais ne lisent pas un modèle.

`video-style-transfer` comble ce vide. Il est testé sur des vidéos synthétiques (coupes retrouvées au bon instant,
sous-titres mot par mot, transitions, textes animés, musique avec ducking), **pas encore sur un vrai Reel** : fais un premier essai
avec une vidéo courte et signale ce qui ne va pas, la recette s'améliorera.

## Installation

```bash
bash install.sh        # copie les skills dans ~/.claude/skills
```

Prérequis : `ffmpeg` (inclut `ffprobe`), `python3` avec `pip install numpy pillow`. Node 22+ seulement pour HyperFrames.

## Utilisation (exemple)

Dans Claude Code, dans un dossier contenant `modele.mp4` et `ma_video.mp4` :

> Utilise video-style-transfer : analyse `modele.mp4`, montre-moi la recette, puis applique-la à `ma_video.mp4`. Hook : « Tu fais cette erreur ? ».

## Points d'attention

- **Confidentialité** : `video-use` et `cut-silences` envoient l'**audio** à ElevenLabs pour la transcription (clé API nécessaire).
  Alternative locale gratuite : `skills/video-style-transfer/scripts/transcribe_local.py` (Whisper).
- **HyperFrames** : certaines fonctions sont payantes et l'outil peut envoyer des statistiques d'usage. Les skills inclus ici ne l'imposent pas.
- **Droits d'auteur** : copie une *technique de montage*, jamais la musique, les visages ou les images d'un tiers.
- **Remotion** (alternative React, officiel : [remotion-dev/skills](https://github.com/remotion-dev/skills)) n'est pas inclus : licence payante pour les entreprises de plus de 3 personnes. Gratuit pour un usage individuel.
