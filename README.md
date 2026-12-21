# 🧠 Brain Teaser Bot

Génération **100 % autonome** de vidéos verticales (9:16, 1080×1920) style *3Blue1Brown* sur des **brain teasers d'entretiens Quant & Tech** (probabilités, combinatoire, logique, algorithmique).

Chaque jour à 6h00 UTC, GitHub Actions exécute le pipeline complet et produit un Short prêt à être téléchargé et publié.

## ⚙️ Comment ça fonctionne ?

```text
GitHub Actions (cron quotidien)
   │
   ▼
1. history.json      → Évite de répéter un sujet déjà traité
   │
   ▼
2. API Gemini        → Choisit une énigme inédite et génère
                       verify.py + narration + scene.py
   │
   ▼
3. Boucle de contrôle (3 essais max avec auto-correction)
   ├── SymPy / Monte-Carlo : vérifie mathématiquement la solution
   └── Manim CE            : anime la vidéo en 9:16 (1080×1920)
   │
   ▼
4. Edge-TTS + FFmpeg → Génère la voix off et assemble final_short.mp4
   │
   ▼
5. Artifacts GitHub  → Stocke la vidéo finale (`daily-short`)

## 🎬 Vidéos déjà générées

<!-- VIDEOS_START -->
- Le Paradoxe du Pile ou Face Répété
- Le Dernier Passager de l'Avion
- Le Paradoxe des Échecs Synchrones — probabilités, entretiens, quant
- Le Probleme des 100 Portes de l'Entretien Tech — logique, algorithmique, entretiens, mathematiques
- Le Paradoxe des Chaussons de Danse
- Le Paradoxe des Chaussons de Danse
<!-- VIDEOS_END -->