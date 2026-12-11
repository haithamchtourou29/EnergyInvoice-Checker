# Évaluation — gabarit STEG appliqué aux positions OCR

Factures évaluées : **6** (OCR PaddleOCR mis en cache, gabarit `steg_layout.py`, contrôles `steg_rules.py` + champ par champ).

## Lecture des champs

Exactitude globale : **240/252 = 95.2 %**

| Champ | Exact | % |
|---|---|---|
| reference | 6/6 | 100 % |
| n_depannage | 6/6 | 100 % |
| district | 6/6 | 100 % |
| periode_du | 6/6 | 100 % |
| periode_au | 6/6 | 100 % |
| elec_compteur | 6/6 | 100 % |
| puissance | 6/6 | 100 % |
| nb_mois | 6/6 | 100 % |
| elec_ancien | 6/6 | 100 % |
| elec_nouveau | 6/6 | 100 % |
| moyenne_mensuelle | 6/6 | 100 % |
| elec_ligne.quantite | 11/11 | 100 % |
| elec_ligne.pu | 11/11 | 100 % |
| elec_ligne.montant_ht | 11/11 | 100 % |
| elec_ligne.tva | 11/11 | 100 % |
| elec_redevance.pu | 6/6 | 100 % |
| elec_redevance.montant_ht | 6/6 | 100 % |
| elec_redevance.tva | 6/6 | 100 % |
| gaz.compteur | 2/2 | 100 % |
| gaz.debit | 2/2 | 100 % |
| gaz.ancien | 2/2 | 100 % |
| gaz.nouveau | 2/2 | 100 % |
| gaz.qte | 2/2 | 100 % |
| gaz.pu | 2/2 | 100 % |
| gaz.montant_ht | 2/2 | 100 % |
| total_electricite | 6/6 | 100 % |
| total_gaz | 6/6 | 100 % |
| total_conso_services | 6/6 | 100 % |
| contribution_cl | 6/6 | 100 % |
| contribution_rtt | 6/6 | 100 % |
| fte_electricite | 6/6 | 100 % |
| fte_gaz | 2/2 | 100 % |
| tva | 6/6 | 100 % |
| total_taxes | 6/6 | 100 % |
| montant_total | 6/6 | 100 % |
| arrieres | 6/6 | 100 % |
| paiements_prec | 6/6 | 100 % |
| montant_a_payer | 6/6 | 100 % |
| montant_lettres | 6/6 | 100 % |
| date_limite | 6/6 | 100 % |
| date_prochaine_releve | 6/6 | 100 % |
| cle | 6/6 | 100 % |
| client_ar | 0/6 | 0 % |
| adresse_ar | 0/6 | 0 % |

## Détection d'anomalies

TP 1 · FP 0 · TN 5 · FN 0

Exactitude **100.0 %** · Précision **100.0 %** · Rappel **100.0 %** · F1 **100.0 %**

| Facture | Anomalie attendue | Détectée | Alertes | Champs faux |
|---|---|---|---|---|
| facture_001 | aucune | non |  | client_ar adresse_ar |
| facture_002 | aucune | non |  | client_ar adresse_ar |
| facture_003 | aucune | non |  | client_ar adresse_ar |
| facture_004 | aucune | non |  | client_ar adresse_ar |
| facture_005 | aucune | non |  | client_ar adresse_ar |
| facture_020 | montant_a_payer_faux | oui | STEG_MONTANT_A_PAYER | client_ar adresse_ar |
