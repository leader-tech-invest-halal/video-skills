# Format d'une recette (`recipe.json`)

Tous les champs sont optionnels sauf `canvas` et `beats`. Les durées sont en secondes.

```jsonc
{
  "name": "ma-recette",
  "notes": "d'où vient le modèle, ce qui est approximatif",
  "canvas": { "width": 1080, "height": 1920, "fps": 30 },     // format de sortie (9:16 = 1080x1920)
  "font_file": "/chemin/vers/Police-Bold.ttf",                 // optionnel : sinon police "bold" trouvée sur la machine

  "beats": [                                                   // 1 entrée = 1 plan du modèle
    {
      "dur": 1.2,                                              // durée du plan dans la vidéo finale
      "speed": 1.0,                                            // 0.5 = ralenti, 2 = accéléré
      "zoom": { "from": 1.0, "to": 1.15, "ease": "out" },      // push-in (to>from) ; ease : linear|in|out|inout
      "transition_in": "cut",                                  // transition ENTRE le plan précédent et celui-ci
      "transition_dur": 0.2,                                   // optionnel (défauts : flash 0.12, fade 0.25)
      "texts": [
        {
          "content": "{{hook}}",                               // {{variable}} remplie via --var hook="..."
          "position": "center",                                // top | upper_third | center | lower_third | bottom
          "size": 0.07,                                        // fraction de la hauteur de l'image
          "color": "#FFFFFF", "uppercase": true,
          "stroke": 0.08, "stroke_color": "#000000",           // contour (fraction de la taille)
          "box": "#000000",                                    // fond derrière le texte (optionnel)
          "anim": "pop",                                       // fade | pop | slide_up | none
          "start": 0.05, "end": null,                          // null = jusqu'à la fin du plan
          "font": "bold"                                       // bold | regular | serif
        }
      ]
    }
  ],

  "grade": {
    "strength": 0.7,                                           // 0 = rien, 1 = pleine adaptation
    "target": { "brightness_mean": 130, "contrast_std": 57, "saturation_mean": 0.45 },
                                                               // mesures du modèle : l'image de l'utilisateur est rapprochée de cette cible
    "brightness": 0.0, "contrast": 1.0, "saturation": 1.0, "gamma": 1.0,   // réglages fixes en plus
    "warmth": 0.0,                                             // >0 plus chaud, <0 plus froid
    "vignette": false, "grain": 0
  },

  "captions": {                                                // exige --words mots.json
    "enabled": true,
    "style": "karaoke",                                        // karaoke (mot surligné) | block
    "position": "lower_third",                                 // bottom | lower_third | center | top
    "size": 0.05, "color": "#FFFFFF", "highlight": "#FFD400",
    "uppercase": true, "words_per_line": 3
  },

  "audio": {
    "keep_source_voice": true,
    "loudness_target_lufs": -14,
    "music": { "volume": 0.2, "duck": true },                  // fichier donné par --music ; duck = baisse sous la voix
    "reference_tempo_bpm": 120                                 // info : tempo du modèle (pour choisir une musique)
  }
}
```

## Transitions disponibles
`cut`, `fade`, `dissolve`, `flash`, `dip_black`, `slide_left`, `slide_right`, `slide_up`, `slide_down`, `wipe`, `zoom`, `pixelize`, `circle`.
Une valeur inconnue est remplacée par `cut` avec un avertissement.

## Conseils
- Garde les **textes en variables** pour réutiliser la recette.
- `grade.target` vient de `analysis.json` (`visual.*`) : c'est ce qui rend l'étalonnage adaptatif.
- Une recette = un style. Fais-en une par modèle (ex. `reel-punchy`, `tuto-calme`, `story-minimal`).
