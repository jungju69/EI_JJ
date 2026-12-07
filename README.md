# EI Studio 2.0 — Epileptogenicity Index (SEEG)

Refonte de `ei_light.py` : même méthode (Bartolomei et al., *Brain* 2008), application modulaire, rapide et visuelle.

## Lancer
```bash
pip install -r requirements.txt
python run.py                # ou : python -m ei_studio fichier.edf
```

## Utilisation (3 onglets dans une seule fenêtre)
1. **Signal & fenêtre** — **slider temporel** sous le tracé (plus besoin de zoomer pour se déplacer), annotations EDF, clic sur un label = BAD, fenêtre `[t0,t1]` par glisser-déposer. Notch 50/60 Hz et montage bipolaire ici.
2. **Analyse EI** — carte ER (log) / UN, traces, Nd auto (vert) / manuels (orange), N0, **slider temporel**. Bouton **Spectrogramme / ER** : affiche ou masque le panneau du bas (masqué par défaut ; s'ouvre tout seul au clic sur un canal en mode *Inspecter*). `Ctrl+Z` / `Ctrl+Y` pour annuler/rétablir.
   - **Gain par canal** : molette de la souris sur le label d'un canal (ou bouton −/+/1× pour le canal sélectionné). Le gain s'affiche à côté du nom (`A3-A4 ×1.5`) ; « Réinit. gains » remet tout à 1. Les gains choisis dans l'onglet Signal sont repris dans l'analyse et sauvegardés dans la session.
   - **Calcul uniquement au clic** : modifier un paramètre (fenêtre, pas, bandes, mode, Bias, Seuil, Decay, fenêtre EI) **ne recalcule rien**. Le bouton **Calculer** est **grisé quand les résultats sont à jour** et s'active dès qu'un paramètre diffère de celui du dernier calcul (si vous rétablissez les valeurs d'origine, il se grise de nouveau). Tant que vous n'avez pas cliqué, les anciens résultats restent affichés, signalés « non actualisé » dans le panneau en direct et par un bandeau dans l'onglet Résultats.
   - **Clic sur Calculer** : relit tous les paramètres, recalcule ER + détection + EI et actualise **dans la foulée** l'onglet Résultats et le panneau **« Résultats EI (en direct) »** (top 10 + N0), sans changer d'onglet. Vos **Nd manuels sont conservés** (« Réinit. Nd manuels » pour les effacer). Un Nd manuel ou un canal BAD modifié met l'EI à jour immédiatement, avec les paramètres du dernier calcul.
   - Un canal exclu (BAD) au moment du calcul puis restauré n'a pas d'ER : « Calculer » s'active pour l'intégrer.
3. **Résultats** — classement EI, tableau triable, **carte par électrode**, exports CSV / marqueurs / **rapport PDF**.

Menu *Fichier* : sessions JSON (EDF, canaux, fenêtre, BAD, paramètres, Nd manuels). Menu *Affichage → Thème* : auto (système) / sombre / clair.

## Ce qui change par rapport à `ei_light.py`
| Sujet | Avant | Maintenant |
|---|---|---|
| Lecture EDF | tout le fichier en float64 en RAM | lecture paresseuse ; aperçu min/max + fenêtre lue à la demande |
| Canaux | 1 lettre seulement (`TP1`, `HIP3` perdus) ; faux positifs scalp | 1–3 lettres + écran de confirmation avec remarques (scalp, doublons, fs) |
| Zoom arrière | sous-échantillonnage par saut (aliasing) | enveloppe min/max (aucun pic perdu) |
| Notch | après découpe (effets de bord), 50 Hz fixe | padding 3 s, 50/60 Hz, SOS zéro-phase |
| ER | `periodogram` en boucle | `sliding_window_view` + rFFT float32 par blocs |
| Page-Hinkley | boucle Python | vectorisé (résultats identiques) |
| Calcul | bloque l'interface | thread + progression + annulation |
| Dessin | 1 `plot()` par canal, tout redessiné | 1 item pour les canaux visibles seulement |
| Édition | pas d'annulation | undo/redo, sessions |
| Thème | clair fixe | auto / sombre / clair |

## Tests
```bash
pytest tests -q                                  # non-régression vs script d'origine + parsing EDF
QT_QPA_PLATFORM=offscreen python tests/e2e_offscreen.py ./captures   # bout-en-bout + captures
QT_QPA_PLATFORM=offscreen python tests/e2e_features.py ./captures    # slider, spectro on/off, gains, mises à jour (vrais événements souris/molette)
python tests/bench.py                            # benchmark
```
`tests/legacy_reference.py` contient les fonctions d'origine : ER, Page-Hinkley et EI nouveaux sont comparés à elles (écart relatif ER < 1e-6).

## Distribution (non testé ici)
```bash
pip install pyinstaller
pyinstaller --noconfirm --windowed --name EIStudio --collect-data pyqtgraph --collect-all pyedflib run.py
```

## Limites
- Outil de recherche, non validé pour un usage diagnostique ; comparer à AnyWave sur vos cas avant tout usage clinique.
- Pas de vue 3D (volontairement exclue).
- Les en-têtes EDF peuvent contenir des données patient : le rapport PDF n'en reprend rien (nom de fichier uniquement).
