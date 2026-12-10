Tu es mon ingénieur principal Full-Stack & IA sous Windows (PowerShell 5.1 — utilise `;` au lieu de `&&`, pas de commandes POSIX comme `head`/`rm -rf`).
Nous sommes à 3 jours de la soutenance académique (12 décembre 2026) du projet :
**P33 — "EnergyInvoice Checker : Extraction OCR et Détection d'Anomalies de Factures d'Énergie"**

Critères d'évaluation du jury (barème 20 pts) :
- Frontend (UI claire `/ui`, `/dashboard`, `/split-screen`) : 4 pts
- Fetch / JS asynchrone sans erreur & réactif : 3 pts
- Backend FastAPI + persistance PostgreSQL (Neon) + sécurité : 3 pts
- IA / Pipeline OCR + Métriques exigées (F1-Score HT/TVA/TTC vs Baseline Regex + Précision/Rappel des alertes `HT+TVA != TTC` et lignes) : 6 pts
- Qualité logicielle (tests, code propre, pas de secrets, docs) : 2 pts
- Soutenance & Démo live sur `http://127.0.0.1:8000` : 2 pts

Je veux que TU termines tout de A à Z jusqu'à ce que :
1) Tous les tests unitaires & d'intégration passent à 100%,
2) L'évaluation officielle tourne sur les 16/16 factures sans aucun timeout ni skip,
3) La base PostgreSQL et le dossier `uploads/` soient propres pour une démo impeccable,
4) Toutes les routes API + les 3 interfaces web (`/ui`, `/dashboard`, `/split-screen`) soient testées et validées en conditions réelles (y compris dans un vrai navigateur / Playwright si disponible ou Chrome/Edge headless),
5) Les fichiers de documentation et le support complet des slides + script de démo orale (3 minutes) soient générés et vérifiés.

================================================================================
1. CARTOGRAPHIE EXACTE DU REPO (ÉTAT ACTUEL)
================================================================================
Racine : `P33_EnergyInvoice_Checker`
- `00_START_HERE/`
  - `README.md`, `🚀 How to Launch the App.txt`, `Feuille_de_Route_Binome_P33.pdf`
- `01_backend/`
  - `app/main.py` : FastAPI, CORS, `/static`, `/ui`, `/dashboard`, `/split-screen`, `/docs`, `/health`, `/`
  - `app/core/config.py` : `Settings` (`APP_NAME` exact P33, `DATABASE_URL`, `SECRET_KEY` chargés depuis `.env`)
  - `app/models/document.py`, `extraction.py`, `user.py` : modèles SQLAlchemy async (`Document.facture` en cascade delete-orphan)
  - `app/api/auth.py` : `/auth/register` (JSON `nom`, `email`, `password`, `role`), `/auth/login` (`OAuth2PasswordRequestForm` : form `username`, `password`), `/auth/me`
  - `app/api/documents.py` :
    * `GET /documents/engines/status`
    * `POST /documents/upload` (form-data : `file`, `extractor_type` = `"ppocr"` — seul moteur ; toute autre valeur -> HTTP `400` sans rien enregistrer)
    * `GET /documents/stats` (KPIs réels PostgreSQL + répartition moteurs + liste de toutes les factures, plafond 100)
    * `GET /documents/` (`_require_user` -> HTTP `401` si non connecté)
    * `GET /documents/{document_id}/facture` (`selectinload(Facture.lignes)` + `_get_accessible_doc`)
    * `PUT /documents/{document_id}/facture` (`FactureUpdateRequest` : sauvegarde depuis Split-Screen + revalidation mathématique complète sur lignes, somme lignes vs HT, et HT+TVA vs TTC)
    * `GET /documents/{document_id}/preview` (rend PNG à 150 DPI via `convert_pdf_to_image_bytes` si PDF, sinon image brute)
    * `DELETE /documents/{document_id}` (supprime fichier sur disque + enregistrement DB en cascade)
  - `app/api/export.py` : `GET /export/{document_id}/csv|excel|json` (helper `_get_exportable_facture`, isolation sécurité documents privés -> 404 si non connecté)
  - `app/pipeline/` :
    * `pdf_converter.py` (`_render_with_pypdfium2`, `convert_pdf_to_image_bytes`, `is_pdf`)
    * `ocr/paddle_engine.py` (`PaddleOCREngine`, cache MD5)
    * `extraction/lineage.py` (`DocumentLineage` avec `.items`, `.seller`, `.invoice_number`, `.subtotal`, `.tax`, `.total`, etc.)
    * `extraction/invoice_extractor.py` (`extract_seller` : inclut fallback en-tête `"<Fournisseur> - FACTURE..."` avant l'heuristique haut-gauche)
    * `tables/table_extractor.py` (`is_footer_row` : stoppe avant `"Montant HT:"`, `"Montant Net HT:"`, `"TVA (...):"`, `"Net a payer TTC:"`, etc.)
    * `validation/__init__.py` (`FinancialReconciliator`) & `weighted_scorer.py`
    * `engines/ppocr_pipeline.py`
- `02_frontend/`
  - `index.html` (`/ui`), `dashboard.html` (`/dashboard`), `split_screen.html` (`/split-screen`)
  - Vieux fichiers stubs quasi-vides sur disque (29–34 octets) : `result.html`, `css/style.css`, `js/auth.js`, `js/dashboard.js`, `js/result.js`, `js/upload.js`
- `03_data/`
  - `generate_energy_dataset.py` : génère 16 factures PDF d'énergie dans `energy_invoices/` (8 vectorielles ReportLab + 8 scannées Pillow : STEG, EDF, ENGIE, TotalEnergies, Sonelgaz, SUEZ Eau, SONEDE, Iberdrola ; 12 conformes + 4 anomalies : `fac_004` TTC erroné, `fac_008` HT≠somme lignes, `fac_011` TTC erroné scan, `fac_016` ligne 45*2!=110 scan)
  - `ground_truth/ground_truth.json` (`{"_description": ..., "factures": [...]}`)
  - `sample_results/evaluation_report.json`
- `04_evaluation/`
  - `metrics/run_evaluation.py` (`EVAL_API_URL`, timeout 240s + retry, calcule F1 HT/TVA/TTC + Precision/Recall/F1 alertes vs Baseline Regex)
  - `benchmark_results/` (anciens scripts)
- `05_tests/`
  - `run_all_tests.py` (exécute `test_devis_format`, `test_regression_suite`, `test_summary_extractor`, `test_table_classifier`, `test_weighted_scorer`)
  - Tests autonomes : `test_phase2_lineage.py`, `test_new_validation.py`, `test_num_conversion.py`
  - Anciens tests manuels : `test_api_upload.py`, `test_pipeline_run.py`, `test_real_image.py`, `test_totals.py`, `test_validation.py`
- `06_docs/` : `ARCHITECTURE.md`, `Feuille_de_Route_Binome_P33.pdf`, `.env.example_reference`

================================================================================
2. PLAN D'EXÉCUTION STRICT (EXÉCUTE CHAQUE PHASE DANS L'ORDRE)
================================================================================

### PHASE 1 — RÉPARER LE TEST CASSÉ & VÉRIFIER LES TESTS UNITAIRES
1. Ouvre `05_tests/test_regression_suite.py` (lignes 150-182) et `01_backend/app/pipeline/extraction/lineage.py`.
   - BUG CONNU : ligne 178 fait `self.assertEqual(len(lin.table["rows"]), 1)` -> `AttributeError: 'DocumentLineage' object has no attribute 'table'`.
   - CORRECTION : Sur `DocumentLineage`, l'attribut est `lin.items`. Corrige pour vérifier `len(lin.items) == 1` ET appelle aussi `TableExtractor().extract(df)` directement pour vérifier `len(table.rows) == 1` (garantissant que `"Montant Net HT: 99.00"`, `"TVA (19%): 18.81"` et `"Net a payer TTC: 117.81"` sont bien exclus du tableau).
2. Exécute depuis `05_tests/` (avec `$env:PYTHONPATH = "..\01_backend"`):
   - `python run_all_tests.py` -> DOIT passer **17/17 OK** (exit code 0)
   - `python test_phase2_lineage.py` -> DOIT passer **9/9 PASS**
   - `python test_new_validation.py` -> DOIT passer **5/5 PASS**
   - `python test_num_conversion.py` -> DOIT passer **ALL TESTS PASSED**

### PHASE 2 — INVESTIGUER & CORRIGER LES DERNIERS DÉTAILS PIPELINE
3. Dans `01_backend/app/pipeline/pdf_converter.py`, fonction `_render_with_pypdfium2()` (~lignes 66-76) :
   - Ajoute `try ... finally: doc.close()` autour de `pdfium.PdfDocument(src)` pour fermer proprement le handle PDF à chaque rendu.
4. Enquête sur **deux anomalies observées lors du dernier run OCR** :
   a) **`fac_011_steg_anomalie_ttc.pdf`** : dans un log serveur précédent, cette facture scannée avait retourné `Lignes items : 0` et `Confiance : 80.00%` (tout en détectant heureusement `statut: a_verifier` grâce au TTC erroné). Exécute un script diagnostic rapide (sans modifier encore) sur `03_data/energy_invoices/fac_011_steg_anomalie_ttc.pdf` via `convert_pdf_to_image_bytes` -> `PaddleOCREngine` -> `DataFrameBuilder` -> `TableExtractor` -> `InvoiceExtractor` :
      - Affiche les lignes OCR brutes et ce que `detect_header_row()` et `build_rows()` ont vu.
      - Si le header du tableau ou les 2 lignes ont été ratées à cause d'un détail OCR ou de géométrie, corrige proprement sans régresser aucun test existant ni `fac_001..fac_016`.
   b) **Temps CPU sur les PDFs scannés (`fac_005..fac_015`)** : dans le log précédent, certains PDFs avaient pris 102–119s sur CPU alors que `fac_016` a pris 2.19s et `fac_001` 26-29s. Vérifie pourquoi : est-ce dû à la résolution géante quand `render_scan_pdf` sauvegarde un PNG 1150x920 en PDF 72 DPI qui est ensuite re-rendu à 300 DPI (~4790x3830 px !), ou à un réglage de `PaddleOCREngine` ?
      - Mesure les dimensions en pixels des images générées pour `fac_001` (vectoriel) vs `fac_010`/`fac_011` (scan).
      - Si les scans font ~4800px de large à 300 DPI, regarde si un plafonnement raisonnable côté `paddle_engine.py` (ex: downscale propre uniquement si max_dim > 2200px avant PaddleOCR) ou une optimisation simple garde une précision **100.0%** tout en faisant chuter le temps par facture pour la démo live ! Teste IMPÉRATIVEMENT avant/après sur les factures scannées pour ne pas perdre 1% de F1.
5. Vérifie si `ppocr_pipeline.py` ou `pipeline_service.py` laisse des fichiers temporaires `01_backend/uploads/tmp*.png` sur disque après traitement d'un PDF. Si oui, assure un nettoyage propre du fichier temporaire PNG de travail dans un `finally` (en gardant bien sûr le fichier uploadé d'origine référencé par `Document.chemin_fichier`, utilisé ensuite par `/documents/{id}/preview` !).

### PHASE 3 — NETTOYAGE DU REPO, TESTS ANCIENS & PROPRETÉ BASE DE DONNÉES DÉMO
6. Inspecte :
   - Les fichiers à la racine : `test_invoice.png`, `invoice_result.json` (vérifie si `05_tests/test_api_upload.py` ou `test_pipeline_run.py` en dépendent ; si non, déplace/supprime proprement).
   - Les stubs vides dans `02_frontend/` (`result.html`, `css/style.css`, `js/auth.js`, `js/dashboard.js`, `js/result.js`, `js/upload.js`) : vérifie qu'ils ne sont référencés nulle part et supprime ces coquilles vides si confirmé inutilisées.
   - Les anciens scripts dans `05_tests/` (`test_real_image.py`, `test_totals.py`, `test_validation.py`, `test_api_upload.py`, `test_pipeline_run.py`) : mets à jour les chemins obsolètes `C:\Users\LENOVO\Desktop\Projects\ProjetStageETE_1_année\...` et port `8010` pour pointer vers `03_data/energy_invoices/fac_001_steg_vec.pdf` (ou un fichier réel du repo) et `http://127.0.0.1:8000` si pertinent.
7. Nettoyage de la base PostgreSQL Neon & du dossier `01_backend/uploads/` pour la soutenance :
   - Actuellement la table `factures`/`documents` contient ~107 anciens enregistrements de dev/tests (souvent avec `vendeur=NULL` et vieux statuts, tirant les KPIs du Dashboard vers le bas).
   - Écris et exécute un petit script propre (ou via SQLAlchemy async) qui purge les anciens documents de test de la DB + supprime les fichiers orphelins dans `01_backend/uploads/` (sans toucher aux comptes utilisateurs existants si tu veux les garder, sinon recrée un compte démo connu ex. `demo@energyinvoice.tn`), afin que le Dashboard reparte sur un historique 100% propre avant de relancer l'évaluation 16/16 !

### PHASE 4 — SERVEUR PORT 8000 + ÉVALUATION OFFICIELLE COMPLÈTE 16/16
8. Vérifie qu'aucun processus n'occupe le port 8000 (`Get-NetTCPConnection -LocalPort 8000`), puis démarre un serveur FastAPI propre sur `http://127.0.0.1:8000` depuis `01_backend/` (`python -m uvicorn app.main:app --host 127.0.0.1 --port 8000`).
9. Vérifie `GET http://127.0.0.1:8000/health` -> `200 {"status":"ok"}`, puis exécute :
   `cd 04_evaluation/metrics`
   `python run_evaluation.py` (défaut `http://127.0.0.1:8000`)
10. Contrôle `03_data/sample_results/evaluation_report.json` et exige :
   - `"nb_factures": 16` (TOUTES les 16 factures évaluées, zéro timeout, zéro erreur)
   - `"macro_f1_extraction": 1.0` (100% sur `montant_ht`, `montant_tva`, `montant_ttc` vs Baseline Regex nettement inférieure)
   - `"alert_precision": 1.0`, `"alert_recall": 1.0`, `"alert_f1": 1.0`
   - `TP = 4, FP = 0, FN = 0, TN = 12`, `"error_analysis": []`
   - Vérifie via `GET http://127.0.0.1:8000/documents/stats` que :
     * `total_factures` == `16`, `valides` == `12`, `anomalies` == `4`, `taux_validation` == `75.0` (exactement le reflet du dataset P33 !!)
     * Toutes les factures dans `recent` ont un vrai fournisseur dans `vendeur` (`STEG`, `EDF`, `ENGIE`, `TotalEnergies`, `Sonelgaz`, `SUEZ Eau`, `SONEDE`, `Iberdrola` — AUCUN `"Fournisseur non identifié"`)
     * Les factures valides ont `nb_anomalies == 0` et `score_confiance == 100.0`.

### PHASE 5 — TESTS END-TO-END API + VÉRIFICATION NAVIGATEUR RÉELLE (`/ui`, `/dashboard`, `/split-screen`)
11. Exécute une batterie E2E complète contre `http://127.0.0.1:8000` (sans laisser de documents poubelles en base à la fin) :
   - Auth : `/auth/register`, `/auth/login`, `/auth/me`
   - `GET /documents/engines/status`
   - `POST /documents/upload` avec un `extractor_type` inconnu -> DOIT renvoyer **400** sans créer de document
   - Sécurité sans token : `GET /documents/` -> **401** ; `GET/PUT/DELETE /documents/{private_id}` et `GET /export/{private_id}/csv|excel|json` -> **404**
   - Upload PDF + Image avec token -> **201**, `GET /documents/{id}/preview` -> **200** `image/png`
   - `PUT /documents/{id}/facture` : vérifier détection anomalie ligne + subtotal + total -> `a_verifier`, puis correction -> `valide`, puis `DELETE /documents/{id}` -> **204**
   - Exports CSV, Excel `.xlsx` et JSON -> **200**.
12. Vérifie les 3 pages HTML dans un vrai navigateur (Playwright si dispo, sinon Chrome/Edge headless / DevTools ou script DOM réel vérifiant tous les appels réseau et la console JS) sur `http://127.0.0.1:8000` :
   - **`/ui`** :
     * Tester le bouton `"Continuer en mode Démo (sans compte)"` et le login JWT
     * Tester l'upload d'une facture conforme (`fac_001_steg_vec.pdf`) -> vérifier affichage vendeur `STEG`, HT/TVA/TTC, 2 lignes, panneau vert `#anomalyAlertBox.ok`, lien `/split-screen?doc_id=...`, et téléchargement CSV/Excel/JSON
     * Tester l'upload d'une facture anormale (`fac_004_edf_anomalie_ttc.pdf`) -> vérifier panneau rouge `#anomalyAlertBox.warn` listant l'anomalie CRITICAL
     * Supprimer ou nettoyer les uploads de test en fin de vérif pour garder exactement les 16 factures propres en DB (ou un état net).
   - **`/dashboard`** :
     * Vérifier que les 4 KPIs affichent bien `16`, `75%` (`12 conforme(s) · 4 à vérifier`), le temps moyen et le score pondéré moyen depuis PostgreSQL
     * Vérifier le rendu Chart.js des 2 graphiques (`monthlyChart`, `engineChart`) sans erreur console
     * Vérifier les badges verts `.badge-reconciled` (`✅ CONFORME`) et rouges `.badge-warning` (`🚨 ANOMALIE`) ainsi que le lien `🔍 Ouvrir` vers `/split-screen?doc_id=...`.
   - **`/split-screen`** :
     * Vérifier le menu déroulant `#docSelect` peuplé depuis `/documents/stats`
     * Vérifier que l'image aperçu `#realDocPreview` s'affiche bien depuis `/documents/{id}/preview` (tester avec mode Démo ET avec utilisateur connecté JWT !)
     * Ouvrir `fac_004_edf_anomalie_ttc.pdf` (anomalie TTC) ET `fac_016_suez_anomalie_ligne.pdf` (anomalie ligne) : vérifier que la pilule `#reconciliationPill` est bien ROUGE (`status-discrepancy` : `🚨 ANOMALIE...`)
     * Tester la modification + clic `"💾 Enregistrer & Valider"` sur un document de test temporaire (ou restaurer la valeur d'origine après vérification) et confirmer le passage au vert en base PostgreSQL.

### PHASE 6 — DOCUMENTATION, GIT & KIT DE SOUTENANCE (12 DÉCEMBRE)
13. Relis `00_START_HERE/README.md`, `00_START_HERE/🚀 How to Launch the App.txt` et `06_docs/ARCHITECTURE.md` pour t'assurer que chaque chemin, URL, commande et métrique est 100% à jour.
14. Vérifie `.gitignore` à la racine (ne doit jamais tracker `.env`, `uploads/`, `__pycache__/`, `*.pyc`, `.venv/`). Initialise un dépôt Git propre si demandé ou vérifie qu'aucun secret n'est exposé.
15. Génère un fichier complet **`06_docs/SUPPORT_SOUTENANCE.md`** contenant tout prêt pour ma soutenance du 12 décembre :
   - Plan détaillé des 7 slides (Problématique, Architecture technique & Pipeline, Jeu de données 16 factures & 4 types d'anomalies, Tableau comparatif exact des métriques issues de `03_data/sample_results/evaluation_report.json` — Précision/Rappel/F1 par champ HT/TVA/TTC, Macro-F1 Modèle vs Baseline Regex, TP/FP/FN/TN alertes — Captures/description de `/ui`, `/dashboard`, `/split-screen`, Conclusion & Perspectives dont Qwen2-VL GPU)
   - Mon **script exact de démonstration live en 3 minutes** (quelle URL ouvrir en 1er, quel fichier PDF conforme puis quel fichier PDF anomalie uploader, comment montrer l'anomalie sur `/split-screen`, la corriger, sauvegarder en base PostgreSQL et rafraîchir `/dashboard`, et quoi répondre aux questions pièges du jury : pourquoi PaddleOCR vs Baseline Regex, gestion d'indisponibilité Qwen 503 sans fallback silencieux, tolérance ±0.05, persistance Neon).

================================================================================
3. RÈGLES D'OR & VALIDATION FINALE AVANT DE ME RÉPONDRE
================================================================================
- Ne mets JAMAIS de secrets (`DATABASE_URL`, `SECRET_KEY`) dans le code ni dans les docs.
- Le moteur Qwen2-VL a été retiré le 2026-12-11 : PP-OCR est le seul moteur (copie avec Qwen : dossier `P33_EnergyInvoice_Checker_COPIE_avec_Qwen_2026-12-11`).
- Garde 100% des tests unitaires verts après ta DERNIÈRE modification.
- Ne me rapporte comme "vérifié" QUE les tests, commandes, métriques et écrans que tu as réellement exécutés et observés après ton dernier edit.
- À la fin, affiche-moi un bilan synthétique :
  1) Fichiers modifiés / nettoyés,
  2) Résultats exacts de tous les tests et du `evaluation_report.json` 16/16,
  3) État exact du serveur/base démo prêt pour le 12 décembre,
  4) Commandes exactes à lancer le jour J de la soutenance.