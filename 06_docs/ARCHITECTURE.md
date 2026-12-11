# Architecture — P33 EnergyInvoice Checker

Ce document décrit le chemin d'une facture depuis le dépôt jusqu'à l'affichage, module par module.
Tous les chemins sont relatifs à la racine du projet.

## 1. Vue d'ensemble

```
Navigateur (/ui, /dashboard, /split-screen)
        │  HTTP (JSON, multipart, JWT Bearer)
        ▼
FastAPI  01_backend/app/main.py
   ├── app/api/auth.py        /auth/*
   ├── app/api/documents.py   /documents/*
   └── app/api/export.py      /export/*
        │
        ▼
app/services/pipeline_service.py  process_document()
        │  EngineRouter.get_pipeline("ppocr")
        └── app/pipeline/engines/ppocr_pipeline.py  (OCR local + règles)
        │
        ▼
PostgreSQL (Neon) via SQLAlchemy async + asyncpg   app/core/database.py
```

Le serveur est lancé depuis `01_backend/` avec
`python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`.
Au démarrage (`lifespan`), PaddleOCR est préchargé si `KAGGLE_OCR_URL` est vide, ainsi que le
`TableService` : la première requête ne paie pas le chargement du modèle.

## 2. Pipeline PP-OCR (seul moteur d'extraction)

```mermaid
flowchart TD
    A[PDF ou image déposé<br/>POST /documents/upload] --> B[pdf_converter.resolve_image<br/>rendu page 1 à 300 DPI<br/>pdf2image/Poppler si présent, sinon pypdfium2]
    B --> C[paddle_engine.extract_local<br/>redimensionnement côté max 1600 px]
    C --> D[PaddleOCR 3.x CPU<br/>détection limitée à 960 px de côté max<br/>texte + score + polygone]
    D --> E[DataFrameBuilder.build<br/>DataFrame line_id / text / confidence / bbox]
    E --> F[TableService.extract_table<br/>→ TableExtractor heuristique<br/>détection de l'en-tête, filtre pied de tableau sur mots entiers]
    E --> G[InvoiceExtractor + SummaryExtractor<br/>n° facture, date, vendeur, client, IBAN,<br/>HT, TVA, taux, TTC]
    F --> H[TableClassifier<br/>tableau produits vs tableau TVA]
    H --> I[FinancialReconciliator tolérance ±0,05<br/>1. qté × PU = montant ligne<br/>2. Σ lignes = HT<br/>3. HT + TVA = TTC]
    G --> I
    I --> J[WeightedScorer<br/>score pondéré par champ + bonus cohérence]
    J --> K[(PostgreSQL Neon<br/>factures, lignes_facture)]
    K --> L[API REST JSON]
    L --> M1[/ui/]
    L --> M2[/dashboard/]
    L --> M3[/split-screen/]
```

Version texte du même schéma :

```
PDF ─► pdf_converter (300 DPI ; Poppler sinon pypdfium2)
    ─► resize côté max 1600 px
    ─► PaddleOCR (détection plafonnée à 960 px de côté)
    ─► DataFrameBuilder
         ├─► TableExtractor (en-tête, filtre pied de tableau sur mots entiers) ─► TableClassifier
         └─► InvoiceExtractor + SummaryExtractor (en-tête facture, HT/TVA/TTC)
    ─► FinancialReconciliator (lignes, Σ lignes vs HT, HT+TVA vs TTC, ±0,05) + WeightedScorer
    ─► PostgreSQL (Neon) ─► API FastAPI ─► /ui · /dashboard · /split-screen
```

### 2.1 Conversion PDF → image — `01_backend/app/pipeline/pdf_converter.py`

- `resolve_image()` détecte un PDF (extension ou octets `%PDF`) et rend **la première page**
  (`PDF_MAX_PAGES=1`) à **300 DPI** (`PDF_DPI`).
- Essaie `pdf2image` (Poppler, chemin `POPPLER_PATH` facultatif) ; en cas d'échec, repli automatique
  sur **pypdfium2** (`scale = dpi / 72`). Sur le poste de développement, sans Poppler, c'est pypdfium2 qui fait le rendu.
- Le PNG intermédiaire est écrit dans un fichier temporaire de `01_backend/uploads/` puis supprimé
  après l'OCR ; le fichier déposé d'origine est conservé pour l'aperçu (`/documents/{id}/preview`, rendu à 150 DPI).

### 2.2 OCR — `01_backend/app/pipeline/ocr/paddle_engine.py`

- Singleton PaddleOCR thread-safe (`get_ocr_engine()`), sans classification d'orientation ni
  redressement, `cpu_threads=8`, `text_det_limit_side_len=960`, `text_det_limit_type="max"`.
- Avant l'inférence, l'image est réduite à **1600 px** sur son plus grand côté (`cv2.INTER_AREA`).
- Cache en mémoire par hash MD5 de l'image (50 entrées).
- Si `KAGGLE_OCR_URL` est défini, l'OCR est d'abord tenté sur le service distant
  (`remote_ocr_client.py`), avec repli sur le CPU local en cas d'erreur.
- Sortie : liste `{text, confidence, bbox}`.

### 2.3 DataFrame — `01_backend/app/pipeline/dataframe/dataframe_builder.py`

`DataFrameBuilder.build()` transforme la sortie OCR en `pandas.DataFrame`
(`line_id`, `text`, `confidence`, `bbox`) : c'est l'entrée commune des extracteurs.

### 2.4 Tableaux — `01_backend/app/pipeline/tables/`

- `table_service.py` : ordre d'essai PP-Structure (`ppocr_table_extractor.py`, inactif si
  `paddlex[ocr]` n'est pas installé) → détection de grille OpenCV (`vision_table_extractor.py`)
  → **`TableExtractor`** heuristique (`table_extractor.py`) si aucune grille n'est trouvée.
- `TableExtractor` :
  - regroupe les boîtes OCR en lignes par recouvrement vertical (`build_rows`) ;
  - **détecte la ligne d'en-tête** par densité de mots-clés multilingues (description, quantité,
    prix unitaire, montant…) et alignement horizontal (`detect_header_row`) ;
  - affecte chaque cellule à la colonne la plus proche (`map_cells_to_columns`) ;
  - s'arrête au **pied de tableau** (`is_footer_row`) : « total », « montant HT », « net à payer »,
    « page », etc., reconnus **sur mots entiers** (`\b…\b`), pour qu'une désignation comme
    « Pompage Electricite » ne soit pas prise pour un pied à cause de « page ».
- `table_classifier.py` sépare tableau de produits et tableau récapitulatif de TVA.

### 2.5 Extraction des champs — `01_backend/app/pipeline/extraction/`

- `invoice_extractor.py` (`InvoiceExtractor.extract_from_rows`) : numéro, date, IBAN, vendeur,
  client (positions et regex), lignes produits.
- `summary_extractor.py` : montants HT, TVA, taux et TTC du bloc récapitulatif.
- `lineage.py` : chaque champ est un `FieldExtractionResult` (valeur, confiance, moteur source, statut).

### 2.6 Validation et score — `01_backend/app/pipeline/validation/`

- `FinancialReconciliator(tolerance=0.05)` (`__init__.py`, `reconcile_invoice`) :
  1. pour chaque ligne : `|qté × PU − montant| > 0,05` → `INVALID_LINE_TOTAL` ;
  2. `|HT déclaré − Σ lignes| > 0,05` → `INVALID_SUBTOTAL` ;
  3. `|TTC déclaré − (base HT + TVA − remise)| > 0,05` → `INVALID_TOTAL`
     (base = Σ lignes si des lignes sont extraites, sinon HT déclaré) ;
  4. champs critiques manquants → `MISSING_*`.
- `WeightedScorer` (`weighted_scorer.py`) : poids par champ (n° facture 15 %, lignes 20 %,
  date / vendeur / client / IBAN / HT / TTC 10 % chacun, TVA 5 %) et bonus si la cohérence financière est vérifiée.
- Statut final (`ppocr_pipeline.py`) : `valide` si score ≥ 0,90 **et** validation financière non
  échouée, sinon `a_verifier`.
- La correction manuelle (`PUT /documents/{id}/facture`, vue Split-Screen) rejoue les trois
  contrôles avec la même tolérance de 0,05.

## 3. API REST

Routes exposées par l'application (`GET /openapi.json`) :

| Méthode | Route | Auth | Rôle |
|---------|-------|------|------|
| POST | `/auth/register` | — | Inscription, renvoie un JWT |
| POST | `/auth/login` | — | Connexion OAuth2 form (`username`, `password`) |
| GET | `/auth/me` | requise (401) | Profil courant |
| POST | `/documents/upload` | facultative | `file` + `extractor_type` (`ppocr`, défaut) ; 201, 400 (moteur inconnu), 415, 413, 500 |
| GET | `/documents/engines/status` | — | Disponibilité du moteur PP-OCR |
| GET | `/documents/status/gpu` | — | Statut OCR distant (compatibilité) |
| GET | `/documents/stats` | facultative | KPI du dashboard (périmètre selon l'utilisateur) |
| GET | `/documents/` | requise (401) | Documents de l'utilisateur |
| GET | `/documents/{document_id}/facture` | facultative | Facture extraite (404 si non accessible) |
| PUT | `/documents/{document_id}/facture` | facultative | Correction + revalidation |
| GET | `/documents/{document_id}/preview` | facultative | Aperçu PNG |
| DELETE | `/documents/{document_id}` | requise (401) | Suppression (propriétaire seulement) |
| GET | `/export/{document_id}/csv` | facultative | Export CSV des lignes |
| GET | `/export/{document_id}/excel` | facultative | Export Excel (.xlsx) |
| GET | `/export/{document_id}/json` | facultative | Export JSON de la facture |
| GET | `/ui`, `/dashboard`, `/split-screen` | — | Pages HTML de `02_frontend/` |
| GET | `/`, `/health` | — | Infos application, sonde `{"status":"ok"}` |

Swagger : `/docs` ; ReDoc : `/redoc` ; les fichiers de `02_frontend/` sont aussi montés sous `/static`.

## 4. Persistance — PostgreSQL (Neon)

- Connexion : `DATABASE_URL` (`postgresql+asyncpg://…`, SSL requis), moteur async SQLAlchemy avec
  `pool_pre_ping` (`01_backend/app/core/database.py`).
- Tables : `utilisateurs`, `documents`, `factures`, `lignes_facture`, `lots_traitement`
  (`01_backend/app/models/`). Scripts de migration : `01_backend/migration_phase2.sql`,
  `migration_phase3.sql`, appliqués par `apply_migrations.py`.
- Une facture stocke montants, score, statut, avertissements (JSONB), lignée des champs et
  métadonnées de traçabilité (moteur, endpoint, durée, rapport financier).

## 5. Sécurité

- Mots de passe hachés avec `bcrypt` (limite 72 octets), JWT **HS256** signé avec `SECRET_KEY`,
  validité 24 h (`01_backend/app/core/config.py`, `security.py`).
- Cloisonnement : un document déposé par un utilisateur connecté lui appartient. Requête d'un autre
  utilisateur ou d'un anonyme → **404** (on ne révèle pas l'existence du document).
  Routes réservées sans jeton → **401**. Un rôle `admin` voit tout. Un dépôt anonyme est public.
- Secrets uniquement dans `01_backend/.env` (ignoré par git) ; modèle sans valeurs réelles :
  `06_docs/.env.example_reference`.
- Extensions acceptées : `.jpg .jpeg .png .webp .pdf`, taille max 20 Mo.

## 6. Interfaces web — `02_frontend/`

| Page | Styles | Script | URL | Rôle |
|------|--------|--------|-----|------|
| `index.html` | `css/index.css` | `js/index.js` | `/ui` | Connexion, dépôt, extraction PP-OCR, résultats, alertes, exports |
| `dashboard.html` | `css/dashboard.css` | `js/dashboard.js` | `/dashboard` | KPI depuis `GET /documents/stats` |
| `split_screen.html` | `css/split_screen.css` | `js/split_screen.js` | `/split-screen` | Aperçu du document + édition des champs + `PUT /documents/{id}/facture` |

Chaque page HTML ne contient que la structure ; ses styles et sa logique sont chargés depuis
`/static/css/` et `/static/js/`. `js/chart-fallback.js` charge Chart.js depuis le CDN si
`assets/chart.umd.min.js` est absent.

Le jeton JWT est conservé dans `localStorage` (`ocr_jwt`) et envoyé en `Authorization: Bearer`.

## 7. Données, tests et évaluation

- Jeu de données : `03_data/generate_energy_dataset.py` génère 16 factures
  (8 vectorielles ReportLab, 8 scannées raster) et `03_data/ground_truth/ground_truth.json`
  (12 conformes, 4 anomalies : `fac_004`, `fac_008`, `fac_011`, `fac_016`).
- Tests : depuis `05_tests/` avec `$env:PYTHONPATH = "..\01_backend"` :
  `python run_all_tests.py` (16), `python test_phase2_lineage.py` (9),
  `python test_new_validation.py`, `python test_num_conversion.py`.
- Évaluation : `cd 04_evaluation/metrics; python run_evaluation.py` (serveur démarré, `EVAL_API_URL`
  pour changer d'adresse). Dépose les 16 factures en `ppocr`, calcule F1 sur HT / TVA / TTC (± 0,05),
  précision / rappel des alertes et compare à une baseline regex sur le texte PDF.
  Rapport : `03_data/sample_results/evaluation_report.json`.

### Résultats d'évaluation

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
