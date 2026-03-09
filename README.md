# PDFForge v2.0

Application Flask de conversion et d'extraction PDF haute performance.

## Installation

```bash
pip install -r requirements.txt
playwright install chromium
```

## Lancement

```bash
python app.py
# → http://localhost:5000
```

## Fonctionnalités

### Conversion HTML/URL → PDF
- **URL vers PDF** avec Playwright (Chromium headless)
- **Fichier HTML local** vers PDF
- Options avancées : format (A4/A3/Letter/Legal), marges, orientation, échelle
- Suppression automatique des popups/banners cookies
- Attente configurable pour les SPA (React, Vue…)
- Contrôle du viewport

### Extraction PDF → données
| Mode | Librairie | Sortie |
|------|-----------|--------|
| Texte | pdfplumber | texte par page + texte complet |
| Tableaux | pdfplumber | structure ligne/colonne |
| Images | PyMuPDF | fichiers PNG/JPEG extraits |
| Liens | PyMuPDF | URLs par page |
| Métadonnées | pdfplumber | auteur, titre, créateur, date… |
| Structure/TOC | PyMuPDF | table des matières, tailles des pages |

### Formats d'export
- **JSON** — données structurées complètes
- **TXT** — lecture humaine formatée
- **CSV** — tableaux uniquement
- **ZIP** — tout inclus (JSON + TXT + CSV + images)

### Aperçu instantané
Avant extraction, l'interface affiche un aperçu du PDF uploadé :
métadonnées, nombre de pages, images, table des matières, début du texte.

## Routes API

| Route | Méthode | Description |
|-------|---------|-------------|
| `GET /` | GET | Interface principale |
| `/convert` | POST | Conversion HTML/URL → PDF |
| `/extract` | POST | Extraction PDF → données |
| `/preview` | POST | Aperçu rapide d'un PDF |
