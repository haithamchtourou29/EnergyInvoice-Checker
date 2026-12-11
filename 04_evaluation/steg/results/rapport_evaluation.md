# Évaluation du pipeline P33 sur le jeu STEG fictif (17 factures)

Généré le 2026-12-11 20:12 par `04_evaluation/steg/evaluate_steg.py`. 13 factures normales, 4 avec une anomalie. Tolérance montants : ±0.01 DT.

## 1. Lecture OCR brute (PaddleOCR)

Une valeur est « lue » si elle apparaît dans le texte renvoyé par l'OCR, quel que soit l'endroit. Les valeurs non discriminantes (entiers < 100, zéros) sont ignorées.

**Taux global de lecture : 93.0 %** (589/633 valeurs) · temps moyen 102.9 s/facture.

| Champ | Lus | Taux |
|---|---:|---:|
| `client_ar` | 0/17 | 0.0 % |
| `adresse_ar` | 0/17 | 0.0 % |
| `montant_lettres` | 7/17 | 41.2 % |
| `reference` | 17/17 | 100.0 % |
| `n_depannage` | 17/17 | 100.0 % |
| `district` | 17/17 | 100.0 % |
| `periode_du` | 17/17 | 100.0 % |
| `periode_au` | 17/17 | 100.0 % |
| `elec_compteur` | 17/17 | 100.0 % |
| `elec_ancien` | 17/17 | 100.0 % |
| `elec_nouveau` | 17/17 | 100.0 % |
| `elec_qte` | 17/17 | 100.0 % |
| `date_limite` | 17/17 | 100.0 % |
| `date_prochaine_releve` | 17/17 | 100.0 % |
| `gaz.compteur` | 8/8 | 100.0 % |
| `gaz.ancien` | 8/8 | 100.0 % |
| `gaz.nouveau` | 8/8 | 100.0 % |
| `gaz.qte` | 6/6 | 100.0 % |
| `gaz.pu` | 8/8 | 100.0 % |
| `gaz.montant_ht` | 8/8 | 100.0 % |
| `arrieres` | 1/1 | 100.0 % |
| `paiements_prec` | 17/17 | 100.0 % |
| `moyenne_mensuelle` | 16/16 | 100.0 % |
| `elec_lignes.quantite` | 26/26 | 100.0 % |
| `elec_lignes.pu` | 27/27 | 100.0 % |
| `elec_lignes.montant_ht` | 27/27 | 100.0 % |
| `elec_redevance.pu` | 17/17 | 100.0 % |
| `elec_redevance.montant_ht` | 17/17 | 100.0 % |
| `total_electricite` | 17/17 | 100.0 % |
| `gaz_redevance.pu` | 8/8 | 100.0 % |
| `gaz_redevance.montant_ht` | 8/8 | 100.0 % |
| `total_gaz` | 8/8 | 100.0 % |
| `total_conso_services` | 17/17 | 100.0 % |
| `taxes.contribution_cl.qte` | 17/17 | 100.0 % |
| `taxes.contribution_cl.total` | 17/17 | 100.0 % |
| `taxes.contribution_rtt` | 17/17 | 100.0 % |
| `taxes.fte_electricite.total` | 17/17 | 100.0 % |
| `taxes.fte_gaz` | 8/8 | 100.0 % |
| `taxes.tva` | 17/17 | 100.0 % |
| `total_taxes` | 17/17 | 100.0 % |
| `montant_total` | 17/17 | 100.0 % |
| `montant_a_payer` | 14/14 | 100.0 % |
| `gaz.debit` | 2/2 | 100.0 % |

## 2. Extraction par le pipeline

Champs que le pipeline produit réellement, comparés à la vérité terrain.

**Taux global : 16.9 %**

| Champ du pipeline (champ JSON) | Justes | Taux |
|---|---:|---:|
| n_facture (reference) | 0/17 | 0.0 % |
| vendeur (STEG) | 0/17 | 0.0 % |
| client (client_ar) | 0/17 | 0.0 % |
| sous_total HT (14) | 0/17 | 0.0 % |
| taxes (15) | 0/17 | 0.0 % |
| total TTC (16) | 0/17 | 0.0 % |
| lignes (montants HT) | 6/17 | 35.3 % |
| date (periode_au) | 17/17 | 100.0 % |

Les autres champs du JSON (index, taxes détaillées, arriérés, montant à payer, dates limite/relevé, clé…) ne sont **pas extraits** par le pipeline actuel.


## 3. Détection d'anomalies — pipeline complet (image → OCR → règles)

| Accuracy | Précision | Rappel | F1 | TP | FP | FN | TN | Type exact |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 23.5 % | 23.5 % | 100.0 % | 38.1 % | 4 | 13 | 0 | 0 | 2/4 |

Matrice de confusion par type (lignes : attendu ; colonnes : type déduit du code levé `INVALID_LINE_TOTAL`→montant_ht_faux, `INVALID_SUBTOTAL`→total_electricite_faux, `INVALID_TOTAL`→montant_total_faux) :

| attendu \ détecté | aucune | montant_ht_faux | montant_total_faux | total_electricite_faux | type exact |
|---|---:|---:|---:|---:|---:|
| aucune (13) | · | 10 | · | 3 | 0/13 |
| quantite_incoherente (1) | · | 1 | · | · | 0/1 |
| montant_ht_faux (2) | · | 2 | · | · | 2/2 |
| tva_fausse (1) | · | 1 | · | · | 0/1 |

Statut affiché à l'utilisateur : {'a_verifier': 17} (le statut `a_verifier` est aussi déclenché par un score d'extraction < 90 %, pas seulement par une anomalie).


## 4. Oracle — règles de détection appliquées directement au JSON (sans OCR)

| Accuracy | Précision | Rappel | F1 | TP | FP | FN | TN | Type exact |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 88.2 % | 100.0 % | 50.0 % | 66.7 % | 2 | 0 | 2 | 13 | 2/4 |

Matrice de confusion par type (lignes : attendu ; colonnes : type déduit du code levé `INVALID_LINE_TOTAL`→montant_ht_faux, `INVALID_SUBTOTAL`→total_electricite_faux, `INVALID_TOTAL`→montant_total_faux) :

| attendu \ détecté | aucune | montant_ht_faux | montant_total_faux | total_electricite_faux | type exact |
|---|---:|---:|---:|---:|---:|
| aucune (13) | 13 | · | · | · | 13/13 |
| quantite_incoherente (1) | 1 | · | · | · | 0/1 |
| montant_ht_faux (2) | · | 2 | · | · | 2/2 |
| tva_fausse (1) | 1 | · | · | · | 0/1 |

## 5. Oracle avec les règles STEG proposées (prototype `regles_steg_proposees.py`, hors production)

| Accuracy | Précision | Rappel | F1 | TP | FP | FN | TN | Type exact |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| 100.0 % | 100.0 % | 100.0 % | 100.0 % | 4 | 0 | 0 | 13 | 4/4 |

Matrice de confusion par type (lignes : attendu ; colonnes : type déduit du code levé `INVALID_LINE_TOTAL`→montant_ht_faux, `INVALID_SUBTOTAL`→total_electricite_faux, `INVALID_TOTAL`→montant_total_faux) :

| attendu \ détecté | aucune | index_decroissant | quantite_incoherente | montant_ht_faux | total_electricite_faux | tva_fausse | contribution_cl_fausse | total_taxes_faux | montant_total_faux | montant_a_payer_faux | dates_incoherentes | pic_consommation | type exact |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| aucune (13) | 13 | · | · | · | · | · | · | · | · | · | · | · | 13/13 |
| quantite_incoherente (1) | · | · | 1 | · | · | · | · | · | · | · | · | · | 1/1 |
| montant_ht_faux (2) | · | · | · | 2 | · | · | · | · | · | · | · | · | 2/2 |
| tva_fausse (1) | · | · | · | · | · | 1 | · | · | · | · | · | · | 1/1 |

Le type `pic_consommation` n'est détecté que parce que le JSON de cette facture contient `historique_moyenne_mensuelle` ; en production il faudrait l'historique du client en base.

