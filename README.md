# EnergyInvoice Checker

**Extraction OCR et détection d'anomalies sur les factures d'énergie**

![Python](https://img.shields.io/badge/Python-3.13-3776AB?logo=python&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-0.141-009688?logo=fastapi&logoColor=white)
![PaddleOCR](https://img.shields.io/badge/PaddleOCR-3.7-0062B0)
![PostgreSQL](https://img.shields.io/badge/PostgreSQL-Neon-4169E1?logo=postgresql&logoColor=white)
![Macro-F1](https://img.shields.io/badge/Macro--F1-1.00-2EA44F)

Projet P33 — Projet Web & IA, 2IDSD · Soutenance le 12 décembre 2026

---

## Sommaire

1. [Présentation](#1-présentation)
2. [Aperçu](#2-aperçu)
3. [Architecture](#3-architecture)
4. [Démarrage rapide](#4-démarrage-rapide)
5. [Configuration](#5-configuration)
6. [Interfaces et API](#6-interfaces-et-api)
7. [Règles métier](#7-règles-métier)
8. [Jeu de données](#8-jeu-de-données) · [Factures réelles STEG](#factures-réelles-steg)
9. [Tests](#9-tests)
10. [Évaluation et résultats](#10-évaluation-et-résultats)
11. [Limites connues](#11-limites-connues)
12. [Structure du dépôt](#12-structure-du-dépôt)
13. [Documentation complémentaire](#13-documentation-complémentaire)

---

## 1. Présentation

EnergyInvoice Checker reçoit une facture d'énergie (PDF vectoriel, PDF scanné ou image), en extrait
les champs clés par OCR puis **contrôle sa cohérence financière**.

**Champs extraits** : fournisseur, numéro de facture, date, client, IBAN, lignes de consommation,
montants HT, TVA et TTC.

**Contrôles appliqués** (tolérance ± 0,05) :

| Contrôle | Règle | Alerte |
|----------|-------|--------|
| Ligne | `quantité × prix unitaire = montant de la ligne` | `INVALID_LINE_TOTAL` |
| Sous-total | `Σ montants des lignes = total HT déclaré` | `INVALID_SUBTOTAL` |
| Total | `HT + TVA = TTC déclaré` | `INVALID_TOTAL` |

Une facture qui échoue à un contrôle passe au statut « À vérifier ». Chaque alerte est affichée en
français (« La TVA indiquée (17,091 DT) diffère du calcul (16,236 DT), écart de 0,855 DT. ») ; le code
technique reste disponible en infobulle. Les résultats sont stockés dans PostgreSQL et consultables
via trois interfaces web et une API REST documentée (Swagger).

**Points clés**

- OCR **100 % local sur CPU** : aucun GPU ni service payant requis.
- Correction manuelle des champs dans une vue côte à côte, avec revalidation immédiate.
- Authentification JWT, documents privés par utilisateur.
- Export de chaque facture en CSV, Excel et JSON.

## 2. Aperçu

| Facture conforme | Anomalie détectée (TTC erroné) |
|:---:|:---:|
| ![Facture conforme](06_docs/captures/ui_fac001_conforme.png) | ![Anomalie TTC](06_docs/captures/ui_fac004_anomalie.png) |

| Vue côte à côte (split-screen) | Dashboard KPI |
|:---:|:---:|
| ![Split-screen](06_docs/captures/split_fac_016_anomalie.png) | ![Dashboard](06_docs/captures/dashboard.png) |

## 3. Architecture

En bref :

1. Un PDF STEG est lu par sa couche texte (pypdfium2) ; les autres documents sont rendus en image
   puis lus par PaddleOCR sur CPU.
2. Les extracteurs reconstituent l'en-tête, les lignes et les totaux (gabarit dédié pour la STEG).
3. Les contrôles recalculent lignes, sous-total, TVA, TTC et, pour la STEG, les rubriques (6) à (19).
4. Un score de confiance combine qualité de lecture et contrôles conformes.
5. Le résultat est enregistré dans PostgreSQL (Neon) et exposé par l'API FastAPI.
6. Trois pages web l'affichent : import (/ui), tableau de bord, correction côte à côte.

```mermaid
flowchart LR
    A[PDF / image] --> B[Rendu 300 DPI<br/>Poppler ou pypdfium2]
    B --> C[PaddleOCR<br/>CPU local]
    C --> D[Extraction<br/>en-tête, tableau, totaux]
    D --> E[FinancialReconciliator<br/>contrôles ± 0,05]
    E --> F[WeightedScorer]
    F --> G[(PostgreSQL<br/>Neon)]
    G --> H[API REST FastAPI]
    H --> I[/ui · /dashboard · /split-screen/]
```

| Couche | Technologies |
|--------|--------------|
| Backend | FastAPI, SQLAlchemy (async) + asyncpg, JWT (HS256) |
| OCR | PaddleOCR 3.7 / PaddlePaddle 3.3 (CPU), pypdfium2, pdf2image |
| Données | PostgreSQL hébergé sur Neon, pandas |
| Frontend | HTML / CSS / JavaScript, servis par FastAPI |

Le détail module par module est décrit dans [`06_docs/ARCHITECTURE.md`](06_docs/ARCHITECTURE.md).

## 4. Démarrage rapide

### Prérequis

- **Python 3.13** (développé et testé sous Windows 10/11 ; compatible Linux/macOS).
- Une base **PostgreSQL** accessible (Neon en développement).
- Poppler est **facultatif** : sans lui, le rendu PDF passe par `pypdfium2`.

### Installation

Depuis la racine du projet (PowerShell) :

```powershell
cd 01_backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --only-binary=:all: -r requirements.txt -c constraints.txt
```

> `constraints.txt` fige les versions validées. Sans lui, pip peut redescendre vers des sources
> non compilables sous Python 3.13 (ex. `pillow-10.3.0.tar.gz` → `KeyError: '__version__'`).

### Lancement

```powershell
Copy-Item ..\06_docs\.env.example_reference .env   # puis renseigner les valeurs (voir §5)
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

PaddleOCR est préchargé au démarrage : l'application est prête lorsque le message
`Application startup complete` s'affiche. Ouvrir ensuite <http://127.0.0.1:8000/ui>.

Un guide pas à pas est disponible dans [`06_docs/🚀 How to Launch the App.txt`](06_docs/).

## 5. Configuration

Les variables sont lues depuis `01_backend/.env`, exclu du dépôt par `.gitignore`.

| Variable | Obligatoire | Rôle |
|----------|:-----------:|------|
| `DATABASE_URL` | Oui | Connexion PostgreSQL, format `postgresql+asyncpg://…` |
| `SECRET_KEY` | Oui | Clé de signature des JWT. Générer : `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DEBUG` | Non | `true` / `false` |
| `PDF_DPI` | Non | Résolution de rendu des PDF (défaut `300`) |
| `PDF_MAX_PAGES` | Non | Nombre de pages rendues (défaut `1`) |
| `POPPLER_PATH` | Non | Dossier `bin/` de Poppler sous Windows |
| `KAGGLE_OCR_URL` | Non | URL d'un OCR distant sur GPU. Vide = PaddleOCR local sur CPU |

## 6. Interfaces et API

### Interfaces web

| URL | Rôle |
|-----|------|
| [`/ui`](http://127.0.0.1:8000/ui) | Dépôt d'une facture, champs extraits et alertes |
| [`/dashboard`](http://127.0.0.1:8000/dashboard) | KPI : volume, taux de validation, anomalies, répartition par fournisseur |
| [`/split-screen`](http://127.0.0.1:8000/split-screen) | Document et champs côte à côte, correction manuelle et revalidation |
| [`/docs`](http://127.0.0.1:8000/docs) | Documentation Swagger (ReDoc : `/redoc`) |
| [`/health`](http://127.0.0.1:8000/health) | Sonde de santé, renvoie `{"status":"ok"}` |

### Routes REST

| Méthode | Route | Description | Auth |
|---------|-------|-------------|:----:|
| `POST` | `/auth/register` | Création de compte, renvoie un JWT | |
| `POST` | `/auth/login` | Connexion (formulaire OAuth2), renvoie un JWT | |
| `GET` | `/auth/me` | Profil de l'utilisateur connecté | ✔ |
| `POST` | `/documents/upload` | Dépôt et extraction (`file`, `extractor_type=ppocr`) | ◐ |
| `GET` | `/documents/` | Documents de l'utilisateur | ✔ |
| `GET` | `/documents/{id}/facture` | Facture extraite | ○ |
| `PUT` | `/documents/{id}/facture` | Correction manuelle et revalidation financière | ○ |
| `GET` | `/documents/{id}/preview` | Aperçu PNG du document | ○ |
| `DELETE` | `/documents/{id}` | Suppression | ✔ |
| `GET` | `/documents/stats` | KPI du dashboard | ◐ |
| `GET` | `/documents/engines/status` | Disponibilité du moteur PP-OCR | |
| `GET` | `/export/{id}/csv` · `/excel` · `/json` | Export de la facture | ○ |

✔ jeton obligatoire (401 sans jeton) · ○ jeton requis si le document est privé (404 sinon) ·
◐ jeton facultatif : avec jeton, le document est rattaché au compte et les KPI portent sur ses factures

> `extractor_type` vaut `ppocr` par défaut ; toute autre valeur est refusée en **HTTP 400** avant
> tout enregistrement. La route `/documents/status/gpu` est conservée pour compatibilité.

## 7. Règles métier

- **Moteur unique** : PP-OCR (PaddleOCR) exécuté localement sur CPU.
- **Tolérance ± 0,05** sur les trois contrôles financiers.
- **Persistance** : tables `utilisateurs`, `documents`, `factures`, `lignes_facture`, `lots_traitement`.
- **Sécurité** :
  - JWT HS256, validité 24 h ;
  - un document déposé par un utilisateur connecté est privé : tout autre utilisateur, ou un
    visiteur anonyme, reçoit **404** ;
  - un dépôt anonyme est public ;
  - aucun secret n'est versionné.

## 8. Jeu de données

16 factures générées par [`03_data/generate_energy_dataset.py`](03_data/generate_energy_dataset.py),
avec leur vérité terrain dans `03_data/ground_truth/ground_truth.json`.

| Type | Fichiers | Description |
|------|----------|-------------|
| Vectorielles | `fac_001` → `fac_008` | PDF générés avec ReportLab |
| Scannées | `fac_009` → `fac_016` | Page rendue en image (Pillow) puis enregistrée en PDF raster, sans couche texte |

**Fournisseurs** : STEG, EDF, ENGIE, TotalEnergies, Sonelgaz, SUEZ Eau, SONEDE, Iberdrola.
**Répartition** : 12 factures conformes, 4 anomalies.

| Fichier | Anomalie injectée |
|---------|-------------------|
| `fac_004_edf_anomalie_ttc.pdf` | TTC erroné : 120,00 + 24,00 = 144,00, TTC déclaré 150,00 |
| `fac_008_engie_anomalie_ht.pdf` | HT ≠ Σ lignes : 240,00, HT déclaré 265,00 |
| `fac_011_steg_anomalie_ttc.pdf` | TTC erroné (scan) : 250,00 + 47,50 = 297,50, TTC déclaré 315,00 |
| `fac_016_suez_anomalie_ligne.pdf` | Ligne fausse (scan) : 45 × 2,00 = 90,00, ligne facturée 110,00 |

Régénération (depuis la racine) :

```powershell
python 03_data\generate_energy_dataset.py
```

### Factures réelles STEG

Les factures téléchargées depuis l'espace client STEG (`espace.steg.com.tn`) sont des PDF avec
couche texte, dont la mise en page (index de compteur, redevances fixes, rubriques numérotées,
taxes multiples, texte bilingue français / arabe) est très différente des factures synthétiques.
Elles sont reconnues automatiquement et lues directement dans la couche texte
(`01_backend/app/pipeline/extraction/steg_extractor.py`), sans OCR : extraction exacte en moins
d'une seconde. Tout autre document suit le pipeline PP-OCR.

| Donnée STEG | Champ extrait |
|-------------|---------------|
| Lignes de consommation (kWh × P.U.) et redevances fixes (mois × puissance × P.U.) | Lignes, avec taux de TVA |
| Rubriques « Services » (ex. Prosol) | Ligne de service |
| Total Consommation & Services — rubrique (14) | Sous-total HT |
| TOTAL TAXES — rubrique (15) : TVA (10) + contributions (6)–(9) | TVA & taxes |
| MONTANT TOTAL — rubrique (16) | Total TTC |

Les trois contrôles financiers s'appliquent à l'identique. Exemple réel :
882 × 0,341 = 300,762 ; 300,762 + 9,800 + 314,510 = 625,072 (HT) ; 625,072 + 54,909 = 679,981 (TTC).

**Formulaire STEG complet (`/split-screen`).** Pour une facture STEG, le formulaire générique
est remplacé par tous les champs de la facture, libellés en français et en arabe :
en-tête (district, référence, n° dépannage, type, période), tableau Consommation & Services
avec ses colonnes exactes (Puissance / Débit, Nbre de mois, index, Quantité (1), Moyenne (2),
P.U. (3), Montant HT (4), TVA %) et lignes dynamiques, section photovoltaïque (PROSOL Elec),
gaz, services, taxes (6)–(15), montants (16)–(19), bulletin CCP. Chaque contrôle en échec
place un badge rouge à côté du champ concerné.

- **Images (photo, scan)** : le même gabarit est appliqué aux positions des mots renvoyées
  par PaddleOCR (`steg_layout.py`) ; les colonnes sont repérées par leurs en-têtes.
- **Contrôles** (`steg_layout.form_controls`, `steg_rules.py`, tolérance 0,01) : quantité =
  nouveau − ancien (somme des tranches), moyenne = qté / mois, HT = qté × P.U., (11) à (16),
  (19) = partie entière de (16) + (17) + (18), montant CCP = (19), référence CCP, dates,
  bilan photovoltaïque, échéancier des services.
- **Taxes (6)–(9)** : Total = Qté × P.U. imprimés sur la facture (millimes ÷ 1000), jamais un
  taux fixe. La ligne compteur récapitulative et ses tranches (TRANCHE1/2/3) ne sont jamais
  additionnées.
- **Facture intermédiaire / estimative** : index non relevé, « qté = nouveau − ancien » non vérifiable.
  **FTE au prorata** (mention « التناسب », art. 51 LF 2024, ou Qté vide) : non vérifiable (gris).
  **Redevances fixes** (élec et gaz) : HT = Puissance / Débit × Nbre de mois × P.U. ; TVA vide → 19 %.
  **Score** : score d'extraction × contrôles conformes / contrôles vérifiables (jamais 100 % avec anomalie).
- **Revalidation sans OCR** des factures déjà en base : `01_backend/maintenance/revalider_steg.py`
  (`--sauvegarde DOSSIER`, simulation par défaut, `--appliquer`).
- **Stockage** : `factures.document_consensus → financial_report.steg.donnees` (JSONB) ;
  les factures existantes ne sont pas modifiées.
- **Libellés photovoltaïques** configurables : `01_backend/app/config/steg_pv.json`.

## 9. Tests

```powershell
cd 05_tests
$env:PYTHONPATH = "..\01_backend"
python run_all_tests.py          # 44 tests unitaires (dont 28 sur les factures STEG)
python test_phase2_lineage.py    # 9 tests de traçabilité (lineage)
python test_new_validation.py    # scénarios du FinancialReconciliator
python test_num_conversion.py    # conversion des nombres
```

## 10. Évaluation et résultats

Le script dépose les 16 factures sur l'API, compare HT / TVA / TTC à la vérité terrain (± 0,05),
mesure la détection d'anomalies et se compare à une baseline regex. Le serveur doit être lancé
(URL surchargeable via `EVAL_API_URL`).

```powershell
cd 04_evaluation\metrics
python run_evaluation.py
```

Rapport généré : `03_data/sample_results/evaluation_report.json`.

### Extraction des montants (16/16 factures)

| Champ | PaddleOCR + règles — F1 (P / R) | Baseline regex — F1 (P / R) |
|-------|:-------------------------------:|:---------------------------:|
| HT | **1.00** (1.00 / 1.00) | 0.667 (1.00 / 0.50) |
| TVA | **1.00** (1.00 / 1.00) | 0.00 (0.00 / 0.00) |
| TTC | **1.00** (1.00 / 1.00) | 0.667 (1.00 / 0.50) |
| **Macro-F1** | **1.00** | 0.445 |

### Détection des anomalies financières

| TP | FP | FN | TN | Précision | Rappel | F1 |
|:--:|:--:|:--:|:--:|:---------:|:------:|:--:|
| 4 | 0 | 0 | 12 | 1.00 | 1.00 | 1.00 |

**Synthèse** : 12 factures conformes, 4 à vérifier, score pondéré moyen de 100 %, aucune erreur
d'extraction, environ 17 s par facture sur CPU.

## 11. Limites connues

- **Temps de traitement** : un PDF STEG avec couche texte est lu en moins d'une seconde ; les PDF
  du jeu de test passent par l'OCR (environ 17 s) ; une photo ou un scan STEG prend **1 à 4 minutes**
  sur CPU (221 s mesurées).
- **Texte arabe** : PaddleOCR est utilisé avec le modèle latin. Les mentions en arabe (par exemple
  « التناسب », FTE au prorata) ne sont lues que dans la couche texte des PDF, pas sur les images.
  Sur une image, une FTE sans quantité imprimée est donc marquée « non vérifiable ».
- **Factures intermédiaires / estimatives** : l'index n'est pas relevé, le contrôle
  « quantité = nouvel index − ancien index » est marqué non vérifiable.
- **Qualité d'image** : une photo floue, de travers ou mal éclairée fait chuter la lecture des
  montants ; l'application demande alors de reprendre la photo à plat ou d'importer le PDF.
- **Gabarit** : la mise en page détaillée n'est reconnue que pour la STEG ; les autres fournisseurs
  passent par l'extraction générique (en-tête, tableau, totaux).

## 12. Structure du dépôt

```
.
├── 01_backend/      API FastAPI : routes (app/api), pipeline OCR (app/pipeline),
│                    services, modèles SQLAlchemy, requirements.txt, constraints.txt
├── 02_frontend/     Pages HTML (index.html → /ui, dashboard.html, split_screen.html),
│                    styles dans css/, scripts dans js/ (format.js : formats et messages), Chart.js
├── 03_data/         Générateur, 16 factures, vérité terrain, rapport d'évaluation
├── 04_evaluation/   Script de métriques (F1, alertes, baseline regex), benchmarks
├── 05_tests/        Tests unitaires et scénarios ciblés
├── 06_docs/         Architecture, plan, support de soutenance, captures, guide de lancement
└── README.md
```

## 13. Documentation complémentaire

| Document | Contenu |
|----------|---------|
| [`06_docs/ARCHITECTURE.md`](06_docs/ARCHITECTURE.md) | Pipeline détaillé, rôle de chaque module |
| [`06_docs/SUPPORT_SOUTENANCE.md`](06_docs/SUPPORT_SOUTENANCE.md) | Support de la soutenance |
| [`06_docs/Feuille_de_Route_Binome_P33.pdf`](06_docs/Feuille_de_Route_Binome_P33.pdf) | Feuille de route du binôme |
