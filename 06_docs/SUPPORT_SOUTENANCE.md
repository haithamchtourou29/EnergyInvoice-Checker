# Support de soutenance — P33 EnergyInvoice Checker

**Extraction OCR et Détection d'Anomalies de Factures d'Énergie**

| | |
|---|---|
| Date de soutenance | 12 décembre 2026 |
| Démo live | http://127.0.0.1:8000 (`/ui`, `/dashboard`, `/split-screen`, `/docs`) |
| Compte démo | `demo@energyinvoice.tn` (mot de passe communiqué séparément) — ou bouton « Continuer en mode Démo (sans compte) » |
| Rapport de métriques | `03_data/sample_results/evaluation_report.json` |
| Captures de secours | `06_docs/captures/` |

Sommaire :

1. Plan des 7 slides (contenu et notes orales)
2. Script de démonstration live (3 minutes) et plan de secours
3. Questions pièges du jury et réponses types
4. Jour J : commandes
5. Annexe : chiffres clés à connaître par cœur

---

## 1. Plan des 7 slides

### Slide 1 — Problématique

**À l'écran :**
- Les factures d'énergie (électricité, gaz, eau) arrivent en PDF natif **ou scanné**, avec des mises en page différentes selon le fournisseur (STEG, EDF, ENGIE, SONEDE…).
- Leur contrôle manuel est lent et sujet à erreurs : HT + TVA ≠ TTC, sous-total ≠ somme des lignes, quantité × prix unitaire ≠ montant de ligne.
- Une simple regex sur le texte du PDF échoue : un scan **n'a pas de couche texte**.
- **Objectif :** extraire automatiquement fournisseur, n°, date, client, IBAN, HT/TVA/TTC et les lignes, puis **détecter les anomalies** et permettre leur **correction humaine tracée**.
- Livrable : API FastAPI + 3 interfaces web + persistance PostgreSQL + évaluation chiffrée.

**Notes orales (≈ 40 s) :**
> « Une entreprise reçoit chaque mois des dizaines de factures d'énergie. Certaines sont des PDF générés par ordinateur, d'autres sont des scans. Le contrôle comptable consiste toujours à vérifier les mêmes choses : la somme des lignes donne-t-elle bien le HT, et HT plus TVA donne-t-il bien le TTC ? Faire ça à la main, c'est lent et on se trompe. Et une approche naïve par expressions régulières ne fonctionne pas sur un scan, parce qu'il n'y a tout simplement pas de texte à lire, seulement des pixels. Notre projet, EnergyInvoice Checker, lit la facture par OCR, reconstruit le tableau, vérifie la cohérence comptable et laisse l'humain corriger. »

---

### Slide 2 — Architecture technique et pipeline

**À l'écran :**

```mermaid
flowchart LR
    A[PDF / image] --> B[Rendu 300 DPI<br/>pdf2image ou pypdfium2]
    B --> C[Redimensionnement<br/>max 1600 px]
    C --> D[PaddleOCR PP-OCR<br/>CPU local, détecteur 960 px]
    D --> E[DataFrameBuilder]
    E --> F[TableExtractor<br/>en-tête, colonnes, pied de tableau]
    E --> G[InvoiceExtractor<br/>fournisseur, n°, date, client, IBAN, HT/TVA/TTC]
    F --> H[FinancialReconciliator ±0.05<br/>+ WeightedScorer]
    G --> H
    H --> I[(PostgreSQL Neon<br/>documents → factures → lignes_facture)]
    I --> J[FastAPI + JWT]
    J --> K[/ui]
    J --> L[/dashboard]
    J --> M[/split-screen]
```

Version texte (si Mermaid n'est pas rendu) :

```
PDF ─► rendu 300 DPI ─► resize ≤1600 px ─► PaddleOCR (CPU) ─► DataFrame
        ├─► TableExtractor   (lignes : désignation, qté, PU, montant)
        └─► InvoiceExtractor (« <Fournisseur> - FACTURE », n°, date, client, IBAN, totaux)
                 ─► FinancialReconciliator (±0.05) + WeightedScorer
                 ─► PostgreSQL Neon (SQLAlchemy async, cascade)
                 ─► FastAPI (OAuth2/JWT) ─► /ui · /dashboard · /split-screen
```

- Moteur unique : **PP-OCR (PaddleOCR) en CPU local**, sans GPU. Un `extractor_type` inconnu est refusé par **HTTP 400** avant tout enregistrement.
- Le rendu PDF tente Poppler (pdf2image) puis utilise **pypdfium2** en repli (c'est le cas sur la machine de démo).
- Stockage : SQLAlchemy async (asyncpg) vers Neon ; suppression en cascade `documents → factures → lignes_facture`.

**Notes orales (≈ 45 s) :**
> « Le PDF est d'abord rendu en image à 300 DPI, puis réduit à 1600 pixels maximum pour accélérer l'OCR. PaddleOCR renvoie chaque bloc de texte avec sa position. On met tout ça dans un DataFrame, puis deux extracteurs travaillent en parallèle : le TableExtractor détecte l'en-tête du tableau, associe chaque texte à une colonne et s'arrête au pied du tableau ; l'InvoiceExtractor récupère les champs d'en-tête comme le fournisseur, le numéro, l'IBAN et les totaux. Ensuite le FinancialReconciliator vérifie les trois règles comptables avec une tolérance de cinq centimes, et le WeightedScorer calcule un score de complétude. Tout est enregistré dans PostgreSQL sur Neon et exposé par une API FastAPI sécurisée par JWT. »

---

### Slide 3 — Jeu de données : 16 factures, 4 anomalies

**À l'écran :**
- 16 PDF dans `03_data/energy_invoices`, générés par `03_data/generate_energy_dataset.py`.
- **8 vectoriels** (ReportLab, `fac_001` à `fac_008`) et **8 scannés** (image Pillow convertie en PDF, sans couche texte, `fac_009` à `fac_016`).
- **12 conformes et 4 anomalies**, 8 fournisseurs : STEG, EDF, ENGIE, TotalEnergies, Sonelgaz, SUEZ Eau, SONEDE, Iberdrola.
- Vérité terrain : `03_data/ground_truth/ground_truth.json` (HT, taux et montant TVA, TTC, `is_coherent`).

| Fichier | Fournisseur | Type | Anomalie injectée | Contrôle qui la détecte |
|---|---|---|---|---|
| `fac_004_edf_anomalie_ttc.pdf` | EDF | vectoriel | TTC déclaré 150.00 au lieu de 120 + 24 = **144.00** | `INVALID_TOTAL` (HT + TVA ≠ TTC) |
| `fac_008_engie_anomalie_ht.pdf` | ENGIE | vectoriel | HT déclaré 265.00, mais somme des lignes = **240.00** (200 + 40) | `INVALID_SUBTOTAL` (Σ lignes ≠ HT) |
| `fac_011_steg_anomalie_ttc.pdf` | STEG | scanné | TTC déclaré 315.00 au lieu de 250 + 47.50 = **297.50** | `INVALID_TOTAL` |
| `fac_016_suez_anomalie_ligne.pdf` | SUEZ Eau | scanné | Ligne « Consommation Eau » : 45 × 2.00 = **90.00**, mais facturée 110.00 | `INVALID_LINE_TOTAL` (qté × PU ≠ montant) |

Remarque : pour `fac_008`, le total est vérifié par rapport à la somme recalculée des lignes (240 + 53 = 293 ≠ 318). La facture remonte donc deux alertes critiques (badge « ANOMALIE (2) » sur le dashboard).

**Notes orales (≈ 40 s) :**
> « Nous n'avions pas le droit d'utiliser de vraies factures clients, donc nous avons construit un jeu de données contrôlé : seize factures, la moitié en PDF vectoriel, l'autre moitié en scan, c'est-à-dire une image sans aucune couche texte. Nous avons injecté quatre anomalies, une par type de contrôle et réparties entre vectoriel et scan : deux erreurs de TTC, une erreur de sous-total et une erreur de calcul de ligne. La vérité terrain est dans un fichier JSON, ce qui rend l'évaluation automatique et reproductible. »

---

### Slide 4 — Résultats

**À l'écran :**

Extraction des montants (16/16 factures évaluées, tolérance ±0.05, `error_analysis = []`) :

| Champ | Modèle P | Modèle R | Modèle F1 | Baseline P | Baseline R | Baseline F1 |
|---|---|---|---|---|---|---|
| Montant HT | 1.00 | 1.00 | **1.00** | 1.00 | 0.50 | 0.6667 |
| Montant TVA | 1.00 | 1.00 | **1.00** | 0.00 | 0.00 | 0.00 |
| Montant TTC | 1.00 | 1.00 | **1.00** | 1.00 | 0.50 | 0.6667 |
| **Macro-F1** | | | **1.00 (100 %)** | | | **0.4445 (44.5 %)** |

Détection d'anomalies (alerte levée si HT + TVA ≠ TTC, Σ lignes ≠ HT ou qté × PU ≠ montant de ligne) :

| TP | FP | FN | TN | Précision | Rappel | F1 |
|---|---|---|---|---|---|---|
| 4 | 0 | 0 | 12 | 1.00 | 1.00 | 1.00 |

Dashboard après évaluation : 16 factures, 12 valides, 4 anomalies, **taux 75.0 %**, **17.24 s/facture** (CPU local), score pondéré moyen 100 %, les 8 fournisseurs identifiés.

- La baseline (couche texte pypdfium2 + regex naïve) obtient **0 sur les 8 scans** (aucune couche texte) et **0 sur la TVA partout** : le libellé `TVA (19%): 22.80` place « (19%) » entre le mot-clé et le montant, donc la regex ne capture rien d'exploitable.

**Notes orales (≈ 45 s) :**
> « Nous avons comparé notre pipeline à une baseline volontairement simple : lire la couche texte du PDF et appliquer des expressions régulières. Sur les seize factures, notre modèle obtient un F1 de 1 sur le HT, la TVA et le TTC, soit un macro-F1 de cent pour cent, contre quarante-quatre et demi pour la baseline. L'écart s'explique facilement : la baseline ne voit rien sur les huit scans, et elle rate la TVA partout à cause du taux entre parenthèses. Côté détection, les quatre anomalies sont trouvées et aucune des douze factures conformes n'est signalée à tort. Le temps moyen est d'environ dix-sept secondes par facture, sur CPU. »

---

### Slide 5 — Démonstration des interfaces

**À l'écran :**
- **`/ui` (extraction)** : connexion ou « Continuer en mode Démo (sans compte) », PP-OCR sélectionné par défaut, panneau vert « ✅ Aucune anomalie détectée » ou rouge « 🚨 Anomalie financière critique » avec les codes CRITICAL, exports CSV / Excel (.xlsx) / JSON, bouton « ⚡ Ouvrir en Split-Screen ».
  ![Facture conforme](captures/ui_fac001_conforme.png) ![Facture en anomalie](captures/ui_fac004_anomalie.png)
- **`/dashboard`** : 4 KPI (total, taux « 75% » avec « 12 conforme(s) · 4 à vérifier », temps moyen, score moyen), 2 graphiques Chart.js (conformité, factures par fournisseur), tableau de toutes les factures (16) avec badges ✅ CONFORME / 🚨 ANOMALIE et liens « 🔍 Ouvrir ».
  ![Dashboard](captures/dashboard.png)
- **`/split-screen`** : à gauche le document original (aperçu image), à droite les champs et lignes éditables. Une pastille se recalcule en direct (CONFORME / ANOMALIE HT+TVA≠TTC / ANOMALIE CALCUL LIGNE / ANOMALIE LIGNES≠HT). « 💾 Enregistrer & Valider » envoie un `PUT /documents/{id}/facture`, le serveur revalide et enregistre dans PostgreSQL.
  ![Split fac_004](captures/split_fac_004_anomalie.png) ![Split fac_016](captures/split_fac_016_anomalie.png) ![Correction validée](captures/split_correction_validee.png)

**Notes orales (≈ 30 s, la démo live suit) :**
> « Il y a trois interfaces. La première sert à importer une facture et à voir le résultat immédiatement, avec un panneau vert ou rouge. La deuxième est un tableau de bord pour le responsable, alimenté en direct par PostgreSQL. La troisième est la vue Split-Screen : le document original à gauche et le formulaire à droite. L'humain y corrige une valeur, la pastille de cohérence change en direct, et la validation finale est refaite côté serveur. Je vous montre tout ça en direct. »

---

### Slide 6 — Qualité logicielle et sécurité

**À l'écran :**

| Suite | Résultat |
|---|---|
| `run_all_tests.py` (tests unitaires) | 16/16 OK |
| `test_phase2_lineage.py` (traçabilité) | 9/9 OK |
| `test_new_validation.py` (FinancialReconciliator) | OK |
| `test_num_conversion.py` (formats numériques) | OK |
| E2E API | 33/33 PASS |
| E2E navigateur réel (Playwright + Edge) | 35/35 PASS, 0 erreur console |
| Évaluation `run_evaluation.py` | 16/16 factures, `error_analysis` vide |

- **Authentification** : OAuth2 password flow et JWT HS256 (expiration 24 h). Mots de passe hachés avec **bcrypt** (12 rounds).
- **Isolation des données** : un document privé n'est accessible qu'à son propriétaire (ou à un admin). Un autre utilisateur reçoit **404** plutôt que 403, pour ne pas révéler les identifiants existants. Les routes réservées aux comptes (liste, suppression) renvoient **401** sans jeton.
- **Aucun secret dans le code** : `DATABASE_URL` et `SECRET_KEY` sont lus depuis `.env`, qui n'est pas versionné.
- **Entrées contrôlées** : moteur inconnu → `400`, extension non autorisée → `415`, fichier > 20 Mo → `413`, sans rien enregistrer en base.
- **Robustesse** : fichier PDF fermé dans un `finally`, PNG temporaire supprimé dans un `finally`, Chart.js servi en local (la démo fonctionne hors ligne), uploads limités à 20 Mo et aux extensions PDF/JPG/PNG/WEBP.

**Notes orales (≈ 40 s) :**
> « Côté qualité : seize tests unitaires, neuf tests de traçabilité, et surtout des scénarios de bout en bout, trente-trois contre l'API et trente-cinq dans un vrai navigateur Edge piloté par Playwright, sans aucune erreur console. Côté sécurité : JWT, mots de passe hachés avec bcrypt, et isolation stricte des documents. Si vous demandez le document d'un autre utilisateur, vous obtenez 404 et pas 403, pour ne pas révéler qu'il existe. Aucun secret n'est dans le code. Enfin, les entrées invalides sont refusées avant tout enregistrement : mauvais format, fichier trop gros ou moteur inconnu. »

---

### Slide 7 — Conclusion et perspectives

**À l'écran :**
- **Bilan** : pipeline complet de bout en bout, Macro-F1 100 % contre 44.5 % pour la baseline, 4/4 anomalies détectées sans fausse alerte, correction humaine tracée et persistée.
- **OCR sur GPU** pour accélérer le traitement des gros volumes : le mode OCR distant (`KAGGLE_OCR_URL`) existe déjà.
- **Vraies factures** : constituer un corpus réel anonymisé (scans bruités, inclinés, tampons, écriture manuscrite) pour mesurer la généralisation.
- **Multi-page** : aujourd'hui seule la **première page** est analysée. Prochaine étape : traiter toutes les pages et fusionner les tableaux.
- **Apprentissage actif** : réutiliser les corrections faites dans le Split-Screen comme données annotées.
- **Déploiement** : conteneurisation, HTTPS, masquage des traces d'erreur en production, file d'attente asynchrone pour les gros volumes.

**Notes orales (≈ 40 s) :**
> « Pour conclure, nous avons un système complet : lecture OCR, reconstruction du tableau, contrôle comptable, interface de correction et persistance, avec des résultats mesurés et reproductibles. Nous sommes aussi lucides sur les limites : le jeu de données est synthétique et propre, et seule la première page est analysée. Les prochaines étapes sont claires : passer sur de vraies factures anonymisées, gérer le multi-page, et réutiliser chaque correction humaine comme donnée d'entraînement. Merci, je vous propose maintenant la démonstration. »

---

## 2. Script de démonstration live — 3 minutes

### 2.1 Checklist avant la démo (à faire 15 minutes avant)

- [ ] Serveur démarré depuis `01_backend` (voir section 4), et le message `[STARTUP] API prete.` apparaît dans la console (PaddleOCR est préchargé au démarrage).
- [ ] `Invoke-RestMethod http://127.0.0.1:8000/health` renvoie `status = ok` (HTTP 200).
- [ ] Onglets ouverts dans le navigateur, dans cet ordre :
  1. `http://127.0.0.1:8000/dashboard`
  2. `http://127.0.0.1:8000/ui`
  3. `http://127.0.0.1:8000/docs` (secours)
- [ ] Explorateur Windows ouvert sur `03_data\energy_invoices`.
- [ ] `03_data\sample_results\evaluation_report.json` ouvert dans un éditeur (secours).
- [ ] Captures de `06_docs\captures\` prêtes dans une visionneuse (secours).
- [ ] Zoom navigateur à 100 % ou 110 %, notifications Windows coupées, mode Ne pas déranger activé.
- [ ] Faire un « échauffement » : importer une facture **qui ne sert pas à la démo** (par exemple `fac_002_edf_vec.pdf`) pour s'assurer que l'OCR et Neon répondent.
- [ ] Noter les chiffres de départ du dashboard (16 / 75 % si la base n'a pas bougé). Chaque import ajoute une facture : l'échauffement fait passer le total à 17.

> Le cache OCR est en mémoire et indexé par MD5 de l'image. Si `fac_001` ou `fac_004` ont déjà été traités **depuis le dernier démarrage du serveur**, le résultat arrive en moins d'une seconde au lieu d'environ 20 s. Ce n'est pas un problème : il suffit de le dire (« résultat servi depuis le cache OCR »). Pour montrer le vrai temps de traitement, redémarrer le serveur avant la soutenance.

### 2.2 Déroulé minuté

| Temps | Action | Phrase à dire |
|---|---|---|
| **0:00 – 0:20** | Onglet `/dashboard`. Montrer les KPI : 16 factures, 75 %, « 12 conforme(s) · 4 à vérifier », 17.24 s, 100 %. | « Voici le tableau de bord, alimenté en direct par PostgreSQL. Nos 16 factures de test sont là : 12 conformes, 4 anomalies, soit un taux de cohérence de 75 %, exactement ce que contient notre vérité terrain. » |
| **0:20 – 0:30** | Onglet `/ui`. Cliquer « Continuer en mode Démo (sans compte) ». Montrer le moteur PP-OCR. | « J'entre en mode démo. L'extraction se fait avec PaddleOCR, en local sur le CPU, sans GPU ni service externe. » |
| **0:30 – 0:55** | « Parcourir le fichier » → `fac_001_steg_vec.pdf`. Parler **pendant** le traitement (~20 s). | « J'importe une facture STEG. Pendant le traitement : le PDF est rendu à 300 DPI, PaddleOCR lit chaque bloc de texte avec sa position, puis on reconstruit le tableau ligne par ligne et on vérifie les trois règles comptables : somme des lignes égale au HT, HT plus TVA égal au TTC, et quantité fois prix égal au montant pour chaque ligne. » |
| **0:55 – 1:15** | Résultat : panneau **vert**, STEG, HT 120.00, TVA 22.80, TTC 142.80, 2 lignes. Cliquer « 📊 Exporter Excel (.xlsx) ». | « Fournisseur STEG, 120 HT, 22,80 de TVA, 142,80 TTC, et les deux lignes : consommation et abonnement. Le panneau est vert, il n'y a aucune anomalie. Le résultat s'exporte en CSV, en Excel ou en JSON. » |
| **1:15 – 1:40** | Importer `fac_004_edf_anomalie_ttc.pdf`. Pendant le traitement, annoncer l'anomalie. | « Maintenant une facture EDF dans laquelle nous avons volontairement glissé une erreur. Regardez le TTC. » |
| **1:40 – 1:55** | Panneau **rouge** : « 🚨 Anomalie financière critique », `[CRITICAL] INVALID_TOTAL — Total declare (150.0) != … (144.0)`. | « Le panneau est rouge. Le TTC déclaré est de 150, alors que 120 plus 24 font 144. Le système a trouvé six euros d'écart qu'un contrôle rapide aurait pu laisser passer. » |
| **1:55 – 2:05** | Cliquer « ⚡ Ouvrir en Split-Screen ». Pastille rouge « ANOMALIE HT+TVA≠TTC (Δ = 6.00) ». | « J'ouvre la vue de correction : la facture originale à gauche, les données extraites à droite. La pastille rouge indique l'écart de 6. » |
| **2:05 – 2:20** | Remplacer le TTC 150.00 par **144.00**. La pastille passe au **vert** « CONFORME (Δ = 0.00) ». | « Le comptable a vérifié auprès du fournisseur : le bon montant est 144. Je corrige, et la pastille passe au vert en direct. » |
| **2:20 – 2:35** | Cliquer « 💾 Enregistrer & Valider » → « Sauvegardé dans PostgreSQL ! », statut « valide ». | « J'enregistre. Le serveur ne se contente pas de faire confiance au navigateur : il refait toutes les vérifications avant d'écrire dans PostgreSQL. Le statut devient valide. » |
| **2:35 – 3:00** | Onglet `/dashboard`, actualiser (F5). Montrer que le total a augmenté et que la facture EDF-2026-ERR1 la plus récente est ✅ CONFORME. | « De retour sur le tableau de bord, après actualisation : les deux nouvelles factures sont comptées, et la facture EDF corrigée apparaît comme conforme. Tout est persisté dans la base Neon, et l'historique reste disponible après un redémarrage. Merci. » |

Chiffres attendus après la démo, en partant de 16 / 12 / 4 **sans échauffement** : 18 factures, 14 valides, 4 à vérifier, soit 77.8 %. Avec l'échauffement `fac_002` : 19 factures, 15 valides, 4 à vérifier, soit 78.9 %. Pas besoin de citer le pourcentage exact : dire « le compteur est passé de 16 à 18 ».

### 2.3 Plan de secours

| Problème | Réaction immédiate | Phrase à dire |
|---|---|---|
| OCR lent (> 30 s) | Continuer à commenter le pipeline. Si rien n'arrive après 45 s, ouvrir `captures/ui_fac001_conforme.png`. | « Le traitement tourne sur le CPU de ce portable. En attendant, voici le résultat obtenu ce matin sur la même facture. » |
| Neon ou réseau indisponible (erreur 500 à l'upload, dashboard vide) | Basculer sur les captures `dashboard.png`, `ui_fac004_anomalie.png`, `split_fac_004_anomalie.png`, `split_correction_validee.png`. | « La base est hébergée dans le cloud et le réseau de la salle ne répond pas. Le traitement local fonctionne, mais la persistance en dépend. Voici les écrans enregistrés lors de notre dernière exécution complète. » |
| Serveur planté | Relancer avec la commande de la section 4 (environ 30 s, préchargement PaddleOCR compris). Pendant ce temps, montrer `evaluation_report.json`. | « Je relance le serveur. En attendant, voici le rapport d'évaluation brut produit par le script : macro-F1 de 1.0, baseline à 0.4445, TP 4, FP 0, FN 0, TN 12. » |
| UI qui se comporte mal | Ouvrir `/docs` (Swagger) : `GET /health`, `GET /documents/stats`, `GET /documents/{id}/facture`. | « L'API reste interrogeable directement : voici les mêmes statistiques au format JSON. » |
| Split-Screen sans la bonne facture dans la liste | Ouvrir `http://127.0.0.1:8000/split-screen?doc_id=N`, ou utiliser le lien « 🔍 Ouvrir » du dashboard. | « La liste déroulante affiche toutes les factures (jusqu'à 100). On peut ouvrir n'importe quel document par son identifiant. » |

---

## 3. Questions pièges du jury

**Q1. Pourquoi PaddleOCR plutôt qu'une simple extraction de texte et des regex ?**
> Trois raisons. (1) Les scans n'ont **aucune couche texte** : la baseline obtient 0 sur les 8 factures scannées. (2) Une facture est un **tableau**, et l'OCR fournit la position (bbox) de chaque mot. C'est cette position qui nous permet de détecter l'en-tête, de rattacher chaque valeur à sa colonne (Qté, PU, Montant) et de reconstruire les lignes ; une regex sur du texte linéarisé perd cette structure. (3) Les montants ont des formats variés (virgule ou point, séparateurs de milliers, espaces insécables), et nous avons une fonction de normalisation dédiée, testée dans `test_num_conversion`. Résultat chiffré : macro-F1 de 100 % contre 44.5 %.

**Q2. 100 %, c'est suspect. Vous avez fait du surapprentissage ?**
> Il n'y a pas d'apprentissage au sens statistique : le pipeline est un OCR pré-entraîné suivi de règles. On ne peut donc pas parler d'overfitting au sens classique. En revanche, il y a un risque réel de **sur-ajustement des règles** à notre gabarit : le jeu de données est **synthétique et contrôlé** (16 factures, 8 fournisseurs, scans propres sans bruit ni rotation), et nous avons corrigé des bugs en l'observant. Le 100 % prouve que la chaîne fonctionne de bout en bout ; il ne prouve pas qu'elle généralise. L'étape suivante est un corpus de vraies factures anonymisées, évalué **sans retoucher les règles**.

**Q3. Pourquoi PaddleOCR sur CPU plutôt qu'un grand modèle de vision sur GPU ?**
> Pour la reproductibilité et la simplicité de déploiement. PP-OCR tourne en local, sans GPU ni service externe, en environ 17 s par facture, et ses résultats sont explicables : chaque montant vient d'un bloc de texte localisé, puis il est vérifié par des règles comptables. Sur notre jeu, il atteint déjà un F1 de 100 %. Chaque facture enregistre aussi `extracteur_utilise`, le moteur réellement utilisé.

**Q4. Pourquoi une tolérance de ±0.05 et pas 0 ?**
> Les montants sont arrondis à 2 décimales ligne par ligne : la somme des arrondis peut différer de l'arrondi de la somme de quelques centimes. Les calculs en flottant ajoutent aussi des écarts infimes (`0.1 + 0.2 ≠ 0.3`). Avec une tolérance nulle, on lèverait de fausses alertes. 0.05 absorbe ces arrondis tout en restant très en dessous des anomalies réelles (6.00, 17.50, 20.00, 25.00 dans notre jeu). La même valeur est utilisée dans le FinancialReconciliator, le WeightedScorer, la revalidation du `PUT` et le script d'évaluation.

**Q5. Pourquoi Neon et comment est gérée la persistance ?**
> Neon est un PostgreSQL **managé et serverless** : rien à installer, sauvegardes gérées, accessible depuis n'importe quel poste de l'équipe. Côté code, SQLAlchemy **async** avec le driver asyncpg, `pool_pre_ping` et `pool_recycle=120` pour gérer la mise en veille des connexions serverless. Le modèle est `documents → factures → lignes_facture`, avec `ondelete="CASCADE"` et `cascade="all, delete-orphan"` : supprimer un document supprime sa facture et ses lignes. Les données de traçabilité (lineage, avertissements, rapport financier) sont stockées en JSON.

**Q6. Comment la sécurité est-elle assurée ?**
> Authentification OAuth2 (password flow) avec un **JWT HS256** qui expire après 24 h. Mots de passe hachés avec **bcrypt** (12 rounds), et rejet au-delà de 72 octets, la limite de bcrypt. Isolation : un utilisateur ne voit que ses documents et les documents publics du mode démo ; un admin voit tout. Pour un document qui n'est pas le sien, la réponse est **404 et non 403**, pour éviter l'énumération des identifiants. La liste et la suppression exigent un compte (401 sinon). La clé JWT et l'URL de la base viennent du fichier `.env`, jamais du code. Limite honnête : aujourd'hui, les erreurs 500 renvoient la trace Python dans la réponse (pratique pour déboguer) ; il faudra la masquer en production.

**Q7. Comment est calculé le « score pondéré » ?**
> Le `WeightedScorer` additionne des poids par champ, pour un total de 100 % : n° de facture 15 %, date 10 %, fournisseur 10 %, client 10 %, IBAN 10 %, **lignes 20 %**, HT 10 %, TVA 5 %, TTC 10 %. Les champs simples valent 0 ou 1 (présent ou absent). Les lignes valent un F1 entre la précision (part des lignes qui ont une désignation **et** un montant) et le rappel (1 si des lignes existent et qu'aucun nombre attendu n'est fourni). Un bonus de +10 % est accordé si HT + TVA ≈ TTC, et le score est plafonné à 100 %. **Attention** : ce score mesure la **complétude de l'extraction**, pas la conformité. `fac_004` a un score de 100 % et pourtant le statut « à vérifier », parce que le statut final exige un score ≥ 90 % **et** aucune erreur financière critique.

**Q8. 17 secondes par facture, c'est lent. Comment accélérer ?**
> Ce temps est mesuré sur un **CPU de portable**. Nous l'avons déjà réduit d'environ 40 % (de 29 s à 17.5 s) en limitant le détecteur PaddleOCR à 960 px et l'image à 1600 px, avec des sorties identiques. Trois leviers existent déjà dans le code : (1) le **mode OCR distant sur GPU** : si `KAGGLE_OCR_URL` est défini, l'OCR est envoyé à un microservice Kaggle GPU, avec repli automatique sur le CPU local en cas d'échec ; (2) un **cache MD5** en mémoire (50 entrées) qui évite de relire une image déjà traitée ; (3) PaddleOCR est **préchargé au démarrage** sous forme de singleton, et l'OCR tourne dans un thread séparé pour ne pas bloquer l'API. Pistes suivantes : GPU local, traitement par lots, file d'attente.

**Q9. Comment détectez-vous les anomalies sur les lignes ?**
> Le TableExtractor reconstruit chaque ligne en colonnes. Le FinancialReconciliator retrouve les colonnes quantité, prix et montant par mots-clés multilingues (français, anglais, arabe), puis vérifie pour chaque ligne que `|qté × PU − montant| ≤ 0.05`. Sinon, il lève `INVALID_LINE_TOTAL`. Il additionne ensuite les montants des lignes et les compare au HT déclaré (`INVALID_SUBTOTAL`), puis compare le TTC à la somme des lignes + TVA (`INVALID_TOTAL`). Exemple `fac_016` : 45 × 2.00 = 90 alors que 110 est facturé. Dans le Split-Screen, les mêmes règles tournent en direct dans le navigateur, puis sont **refaites côté serveur** lors de l'enregistrement.

**Q10. Que se passe-t-il avec un PDF de plusieurs pages ?**
> Aujourd'hui, **seule la première page** est convertie et analysée (`resolve_image` appelle `convert_pdf_to_image_bytes` avec `page_index=0`). Une fonction multi-page existe dans `pdf_converter.py` (`convert_pdf_all_pages`, plafonnée par `PDF_MAX_PAGES`), mais elle n'est pas branchée sur le pipeline. Pour nos factures d'une page, ça suffit ; pour une facture dont le tableau continue sur la page 2, on raterait des lignes et on lèverait probablement une fausse alerte `INVALID_SUBTOTAL`. C'est une perspective prioritaire.

**Q11. Quel bug avez-vous corrigé récemment ?**
> Le filtrage du pied de tableau cherchait des mots-clés en **sous-chaîne** : « Pom**page** Electricité » contient « page », donc la première ligne de `fac_011` était prise pour un pied de tableau et l'extraction s'arrêtait là, avec 0 ligne. Nous sommes passés à une recherche **en mot entier** (`\b…\b`) : `fac_011` remonte maintenant ses 2 lignes. Autres corrections : fermeture du PDF dans un `finally`, suppression du PNG temporaire dans un `finally`, et Chart.js servi en local pour une démo hors ligne.

**Q12. Comment reconnaissez-vous le fournisseur ?**
> L'InvoiceExtractor cherche d'abord un bloc « Vendeur/Seller ». Sinon, il utilise l'en-tête « `<Fournisseur> - FACTURE` » (ou `| INVOICE`) avec une regex ancrée en début de ligne. Les 8 fournisseurs du jeu sont identifiés. Limite : un logo sans texte ou un en-tête atypique ne serait pas reconnu par cette règle ; il faudrait alors l'ajouter à la liste des fournisseurs connus ou le corriger dans le Split-Screen.

**Q13. Quelles sont les limites de votre travail ?**
> (1) Jeu de données synthétique : 16 factures, gabarits proches, scans propres. (2) Première page seulement. (3) Une seule devise affichée par facture, pas de remises ou d'avoirs dans le jeu de test (la règle gère pourtant une remise si elle est extraite). (4) 17 s par facture sur CPU. (5) Les traces d'erreur sont exposées dans les réponses 500, à masquer en production. (6) Le mode démo crée des documents « publics » (sans propriétaire) visibles par tous.

**Q14. Que vaut la baseline : n'est-elle pas trop faible pour être un vrai point de comparaison ?**
> Elle est volontairement naïve, et c'est ce que font beaucoup d'outils maison : lire la couche texte et appliquer une regex par mot-clé. Sur les PDF vectoriels, elle trouve correctement HT et TTC (précision 1.0). Elle montre ce qu'apporte chaque brique : l'OCR pour les scans, la structure spatiale pour les libellés comme « TVA (19%): ». Une baseline plus forte (Tesseract + regex, ou un VLM) serait une comparaison intéressante à ajouter.

---

## 4. Jour J — commandes (PowerShell 5.1)

Démarrer le serveur, depuis la racine du projet :

```powershell
cd "C:\Users\LENOVO\Desktop\Projects\Projet Web 2IDSD\P33_EnergyInvoice_Checker\01_backend"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Vérifier, dans un second terminal :

```powershell
Invoke-RestMethod http://127.0.0.1:8000/health
# attendu : status = ok
```

URLs :

| Page | URL |
|---|---|
| Extraction | http://127.0.0.1:8000/ui |
| Dashboard | http://127.0.0.1:8000/dashboard |
| Split-Screen | http://127.0.0.1:8000/split-screen (ou `?doc_id=N`) |
| Swagger | http://127.0.0.1:8000/docs |
| Santé | http://127.0.0.1:8000/health |

Relancer l'évaluation (optionnel, serveur démarré) :

```powershell
cd "C:\Users\LENOVO\Desktop\Projects\Projet Web 2IDSD\P33_EnergyInvoice_Checker\04_evaluation\metrics"
python run_evaluation.py
```

> Attention : le script **importe à nouveau les 16 factures** dans la base. Les compteurs du dashboard passent alors à 32 et plus. **Ne pas** le lancer juste avant la démo si l'on veut afficher « 16 / 75 % ». Durée : environ 16 × 17 s ≈ 5 minutes.

Tests :

```powershell
cd "C:\Users\LENOVO\Desktop\Projects\Projet Web 2IDSD\P33_EnergyInvoice_Checker\05_tests"
$env:PYTHONPATH = "..\01_backend"
python run_all_tests.py          # 16/16
python test_phase2_lineage.py    # 9/9
python test_new_validation.py
python test_num_conversion.py
```

---

## 5. Annexe — chiffres clés à connaître par cœur

| Indicateur | Valeur |
|---|---|
| Factures | 16 (8 vectorielles + 8 scannées), 12 conformes + 4 anomalies, 8 fournisseurs |
| Macro-F1 modèle / baseline | **100 % / 44.5 %** |
| F1 baseline HT / TVA / TTC | 0.6667 / 0 / 0.6667 |
| Alertes | TP 4 · FP 0 · FN 0 · TN 12 → P = R = F1 = 1.0 |
| Dashboard | 16 factures · 12 valides · 4 anomalies · 75.0 % · 17.24 s · score moyen 100 % |
| Tolérance | ±0.05 |
| Rendu / OCR | 300 DPI → image ≤ 1600 px → détecteur PaddleOCR ≤ 960 px |
| Gain CPU | ≈ −40 % (29 s → 17.5 s), sorties identiques |
| Tests | 16/16 · 9/9 · E2E API 35/35 · E2E Playwright + Edge 35/35 (0 erreur console) |
| Anomalies | fac_004 TTC 150 vs 144 · fac_008 HT 265 vs Σ 240 · fac_011 TTC 315 vs 297.50 · fac_016 45 × 2.00 = 90 vs 110 |
