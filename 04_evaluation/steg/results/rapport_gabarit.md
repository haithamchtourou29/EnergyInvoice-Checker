# Évaluation — gabarit STEG appliqué aux positions OCR

Factures évaluées : **7** (OCR PaddleOCR mis en cache, gabarit `steg_layout.py`, contrôles `steg_rules.py` + champ par champ).

## Lecture des champs

Exactitude globale : **285/300 = 95.0 %**

| Champ | Exact | % |
|---|---|---|
| reference | 7/7 | 100 % |
| n_depannage | 7/7 | 100 % |
| district | 7/7 | 100 % |
| periode_du | 7/7 | 100 % |
| periode_au | 7/7 | 100 % |
| elec_compteur | 7/7 | 100 % |
| puissance | 7/7 | 100 % |
| nb_mois | 6/7 | 86 % |
| elec_ancien | 7/7 | 100 % |
| elec_nouveau | 7/7 | 100 % |
| moyenne_mensuelle | 7/7 | 100 % |
| elec_ligne.quantite | 13/13 | 100 % |
| elec_ligne.pu | 13/13 | 100 % |
| elec_ligne.montant_ht | 13/13 | 100 % |
| elec_ligne.tva | 13/13 | 100 % |
| elec_redevance.pu | 7/7 | 100 % |
| elec_redevance.montant_ht | 7/7 | 100 % |
| elec_redevance.tva | 7/7 | 100 % |
| gaz.compteur | 3/3 | 100 % |
| gaz.debit | 3/3 | 100 % |
| gaz.ancien | 3/3 | 100 % |
| gaz.nouveau | 3/3 | 100 % |
| gaz.qte | 3/3 | 100 % |
| gaz.pu | 3/3 | 100 % |
| gaz.montant_ht | 3/3 | 100 % |
| total_electricite | 7/7 | 100 % |
| total_gaz | 7/7 | 100 % |
| total_conso_services | 7/7 | 100 % |
| contribution_cl | 7/7 | 100 % |
| contribution_rtt | 7/7 | 100 % |
| fte_electricite | 7/7 | 100 % |
| fte_gaz | 3/3 | 100 % |
| tva | 7/7 | 100 % |
| total_taxes | 7/7 | 100 % |
| montant_total | 7/7 | 100 % |
| arrieres | 7/7 | 100 % |
| paiements_prec | 7/7 | 100 % |
| montant_a_payer | 7/7 | 100 % |
| montant_lettres | 7/7 | 100 % |
| date_limite | 7/7 | 100 % |
| date_prochaine_releve | 7/7 | 100 % |
| cle | 7/7 | 100 % |
| client_ar | 0/7 | 0 % |
| adresse_ar | 0/7 | 0 % |

## Détection d'anomalies

TP 2 · FP 0 · TN 5 · FN 0

Exactitude **100.0 %** · Précision **100.0 %** · Rappel **100.0 %** · F1 **100.0 %**

| Facture | Anomalie attendue | Détectée | Alertes | Champs faux |
|---|---|---|---|---|
| facture_001 | aucune | non |  | client_ar adresse_ar |
| facture_002 | aucune | non |  | client_ar adresse_ar |
| facture_003 | aucune | non |  | client_ar adresse_ar |
| facture_004 | aucune | non |  | client_ar adresse_ar |
| facture_005 | aucune | non |  | client_ar adresse_ar |
| facture_006 | montant_ht_faux | oui | CHAMP:electricite.lignes.1.montant_ht | nb_mois client_ar adresse_ar |
| facture_020 | montant_a_payer_faux | oui | STEG_MONTANT_A_PAYER | client_ar adresse_ar |
