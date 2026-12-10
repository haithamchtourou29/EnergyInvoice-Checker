# P33 — EnergyInvoice Checker : Extraction OCR et Détection d'Anomalies de Factures d'Énergie

Projet Web & IA 2026 — soutenance le 12 décembre 2026.

## 1. Objectif

L'application reçoit une facture d'énergie (PDF ou image), en extrait les champs clés par OCR
(fournisseur, n° de facture, date, lignes de consommation, montants HT / TVA / TTC), puis
**vérifie la cohérence financière** de la facture :

- chaque ligne : `quantité × prix unitaire = montant HT de la ligne` ;
- `Σ montants des lignes = total HT déclaré` ;
- `HT + TVA = TTC déclaré`.

Tolérance : **± 0,05** sur chaque comparaison. Toute incohérence produit une alerte
(`INVALID_LINE_TOTAL`, `INVALID_SUBTOTAL`, `INVALID_TOTAL`) et la facture passe au statut
`a_verifier`. Les résultats sont persistés dans PostgreSQL (Neon) et consultables via trois
interfaces web et une API REST documentée.

## 2. Organisation du dépôt

| Dossier | Contenu |
|---------|---------|
| `00_START_HERE/` | Ce README, `🚀 How to Launch the App.txt`, feuille de route (PDF) |
| `01_backend/` | API FastAPI (`app/main.py`), routes `app/api/` (`auth.py`, `documents.py`, `export.py`), pipeline `app/pipeline/`, services `app/services/`, modèles SQLAlchemy `app/models/`, `requirements.txt`, `uploads/` (fichiers déposés, ignoré par git) |
| `02_frontend/` | `index.html` (servi sur `/ui`), `dashboard.html` (`/dashboard`), `split_screen.html` (`/split-screen`) |
| `03_data/` | `generate_energy_dataset.py`, 16 factures dans `energy_invoices/`, vérité terrain `ground_truth/ground_truth.json`, rapport `sample_results/evaluation_report.json` |
| `04_evaluation/` | `metrics/run_evaluation.py` (F1 HT/TVA/TTC, précision des alertes, comparaison à une baseline regex), `benchmark_results/` |
| `05_tests/` | Tests unitaires (`run_all_tests.py`) et scripts de test ciblés |
| `06_docs/` | `ARCHITECTURE.md`, `.env.example_reference`, `PLAN_FINAL_P33.md` |

## 3. Prérequis

- Windows 10/11 (PowerShell) ou Linux/macOS ; projet développé et testé sous Windows avec **Python 3.13**.
- Accès Internet vers une base **PostgreSQL** (Neon) : la variable `DATABASE_URL` est obligatoire.
- Aucun GPU requis : PaddleOCR tourne en local sur CPU. Poppler est **facultatif** :
  sans lui, le rendu PDF se fait avec `pypdfium2`.

## 4. Installation

Depuis la racine du projet (PowerShell) :

```powershell
cd 01_backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --only-binary=:all: -r requirements.txt -c constraints.txt
```

`constraints.txt` fige les versions validées (sinon pip peut redescendre vers des sources
non compilables sous Python 3.13, ex. `pillow-10.3.0.tar.gz` → `KeyError: '__version__'`).

`requirements.txt` contient le socle API (FastAPI, SQLAlchemy/asyncpg, JWT, pandas, pdf2image).
La seconde ligne installe les paquets utilisés par le pipeline OCR, l'export Excel et
le générateur de factures. Versions utilisées en développement : `paddleocr 3.7.0`,
`paddlepaddle 3.3.1`, `pypdfium2 5.11.0`, `fastapi 0.141.1`.

### Configuration `.env`

Copier le modèle puis renseigner les valeurs (ne jamais versionner `.env`) :

```powershell
Copy-Item ..\06_docs\.env.example_reference .env
```

| Variable | Rôle |
|----------|------|
| `DATABASE_URL` | Chaîne de connexion PostgreSQL au format `postgresql+asyncpg://…` (obligatoire) |
| `SECRET_KEY` | Clé de signature des jetons JWT (HS256). Générer : `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DEBUG` | `true` / `false` |
| `PDF_DPI` | Résolution de rendu des PDF (défaut `300`) |
| `PDF_MAX_PAGES` | Nombre de pages rendues (défaut `1`) |
| `POPPLER_PATH` | Facultatif, dossier `bin/` de Poppler sous Windows |
| `KAGGLE_OCR_URL` | Facultatif : OCR distant sur GPU. Vide = PaddleOCR local CPU |

## 5. Lancement

Depuis `01_backend/` (venv activé) :

```powershell
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Au démarrage, PaddleOCR est préchargé en mémoire avant que l'API réponde : attendre le message `Application startup complete`.

| URL | Rôle |
|-----|------|
| http://127.0.0.1:8000/ui | Extraction & contrôle : dépôt d'une facture, choix du moteur, résultat et alertes |
| http://127.0.0.1:8000/dashboard | Dashboard KPI : nombre de factures, taux de validation, anomalies, moteurs |
| http://127.0.0.1:8000/split-screen | Vue côte à côte document / champs, correction manuelle et revalidation |
| http://127.0.0.1:8000/docs | Documentation Swagger de l'API (ReDoc : `/redoc`) |
| http://127.0.0.1:8000/health | Sonde de santé, renvoie `{"status":"ok"}` |

### Routes de l'API

| Méthode | Route | Description |
|---------|-------|-------------|
| POST | `/auth/register` | Création de compte, renvoie un JWT |
| POST | `/auth/login` | Connexion (formulaire OAuth2 `username` / `password`), renvoie un JWT |
| GET | `/auth/me` | Profil de l'utilisateur connecté (401 sans jeton valide) |
| POST | `/documents/upload` | Dépôt + extraction (`file`, `extractor_type` = `ppocr`, valeur par défaut) |
| GET | `/documents/engines/status` | Disponibilité du moteur PP-OCR (local CPU ou distant) |
| GET | `/documents/status/gpu` | Statut OCR distant (compatibilité) |
| GET | `/documents/stats` | KPI du dashboard |
| GET | `/documents/` | Liste des documents de l'utilisateur (authentification requise) |
| GET | `/documents/{document_id}/facture` | Facture extraite |
| PUT | `/documents/{document_id}/facture` | Correction manuelle + revalidation financière |
| GET | `/documents/{document_id}/preview` | Aperçu PNG du document |
| DELETE | `/documents/{document_id}` | Suppression (authentification requise) |
| GET | `/export/{document_id}/csv` · `/excel` · `/json` | Exports de la facture |
| GET | `/ui`, `/dashboard`, `/split-screen` | Interfaces web |
| GET | `/`, `/health` | Informations et santé |

> Seul le moteur PP-OCR existe : `extractor_type` vaut `ppocr` par défaut, toute autre valeur est
> refusée par **HTTP 400** avant tout enregistrement.

## 6. Règles métier clés

- **Moteur unique** : PP-OCR (PaddleOCR) en CPU local ; un moteur inconnu est refusé (HTTP 400).
- **Tolérance ± 0,05** sur les contrôles ligne, Σ lignes vs HT et HT + TVA vs TTC.
- **Persistance** : PostgreSQL hébergé sur Neon (tables `utilisateurs`, `documents`, `factures`,
  `lignes_facture`, `lots_traitement`).
- **Sécurité** : authentification JWT (HS256, validité 24 h). Un document déposé par un utilisateur
  connecté est privé : un autre utilisateur ou un visiteur anonyme reçoit **404** ; les routes
  réservées (`GET /documents/`, `DELETE /documents/{id}`, `GET /auth/me`) renvoient **401** sans jeton.
  Un dépôt anonyme est public. Les secrets restent dans `01_backend/.env`, exclu par `.gitignore`.

## 7. Jeu de données

16 factures générées par `03_data/generate_energy_dataset.py` :

- **8 vectorielles** (ReportLab, `fac_001` à `fac_008`) et **8 scannées** (page dessinée en image
  avec Pillow puis enregistrée en PDF raster, sans couche texte, `fac_009` à `fac_016`) ;
- fournisseurs : STEG, EDF, ENGIE, TotalEnergies, Sonelgaz, SUEZ Eau, SONEDE, Iberdrola ;
- **12 conformes + 4 anomalies** :

| Fichier | Anomalie |
|---------|----------|
| `fac_004_edf_anomalie_ttc.pdf` | TTC erroné : 120 + 24 = 144,00, TTC déclaré 150,00 |
| `fac_008_engie_anomalie_ht.pdf` | HT ≠ somme des lignes : 240,00 vs HT déclaré 265,00 |
| `fac_011_steg_anomalie_ttc.pdf` | TTC erroné (scan) : 250 + 47,50 = 297,50, TTC déclaré 315,00 |
| `fac_016_suez_anomalie_ligne.pdf` | Ligne fausse (scan) : 45 × 2,00 = 90,00, ligne facturée 110,00 |

Régénérer les PDF et `ground_truth.json` (depuis la racine) :

```powershell
python 03_data\generate_energy_dataset.py
```

## 8. Tests

Depuis `05_tests/` :

```powershell
cd 05_tests
$env:PYTHONPATH = "..\01_backend"
python run_all_tests.py          # 17 tests unitaires
python test_phase2_lineage.py    # 9 tests (traçabilité / lineage)
python test_new_validation.py    # scénarios FinancialReconciliator
python test_num_conversion.py    # conversion des nombres
```

## 9. Évaluation

Le serveur doit tourner sur `http://127.0.0.1:8000` (surchargeable avec `EVAL_API_URL`).
Le script dépose les 16 factures avec `extractor_type=ppocr`, compare HT / TVA / TTC à la vérité
terrain (± 0,05), mesure la détection d'anomalies et compare à une baseline regex.

```powershell
cd 04_evaluation\metrics
python run_evaluation.py
```

Résultat écrit dans `03_data/sample_results/evaluation_report.json`.

### Résultats

| Métrique (16/16 factures, `03_data/sample_results/evaluation_report.json`) | Modèle (PaddleOCR + règles) | Baseline regex |
|---|---|---|
| F1 HT (P / R) | **1.00** (1.00 / 1.00) | 0.667 (1.00 / 0.50) |
| F1 TVA (P / R) | **1.00** (1.00 / 1.00) | 0.00 (0.00 / 0.00) |
| F1 TTC (P / R) | **1.00** (1.00 / 1.00) | 0.667 (1.00 / 0.50) |
| **Macro-F1 extraction** | **1.00** | 0.4445 |

| Alertes financières (HT+TVA≠TTC, Σlignes≠HT, qté×PU≠ligne) | Valeur |
|---|---|
| TP / FP / FN / TN | 4 / 0 / 0 / 12 |
| Précision / Rappel / F1 | 1.00 / 1.00 / 1.00 |

Dashboard après évaluation : 16 factures, 12 conformes, 4 à vérifier (75,0 %), ~17 s/facture sur CPU local, score pondéré moyen 100 %. Erreurs : aucune (`error_analysis: []`).

## 10. Pour aller plus loin

Voir `06_docs/ARCHITECTURE.md` pour le schéma du pipeline et le détail de chaque module.
