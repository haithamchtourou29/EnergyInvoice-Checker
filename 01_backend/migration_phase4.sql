-- Migration SQL Phase 4 : montants au millime (factures STEG en dinars, 3 décimales)
-- Élargissement NUMERIC(15,2) -> NUMERIC(15,3) : aucune perte de données.

-- [UP]
BEGIN;
ALTER TABLE factures
    ALTER COLUMN sous_total TYPE NUMERIC(15, 3),
    ALTER COLUMN taxe       TYPE NUMERIC(15, 3),
    ALTER COLUMN remise     TYPE NUMERIC(15, 3),
    ALTER COLUMN total      TYPE NUMERIC(15, 3);
ALTER TABLE lignes_facture
    ALTER COLUMN prix_unitaire TYPE NUMERIC(15, 3),
    ALTER COLUMN montant_ht    TYPE NUMERIC(15, 3),
    ALTER COLUMN montant_tva   TYPE NUMERIC(15, 3),
    ALTER COLUMN montant_ttc   TYPE NUMERIC(15, 3);
COMMIT;

-- [DOWN] Rollback (arrondit les millimes)
-- ALTER TABLE factures ALTER COLUMN sous_total TYPE NUMERIC(15, 2), ALTER COLUMN taxe TYPE NUMERIC(15, 2),
--     ALTER COLUMN remise TYPE NUMERIC(15, 2), ALTER COLUMN total TYPE NUMERIC(15, 2);
-- ALTER TABLE lignes_facture ALTER COLUMN prix_unitaire TYPE NUMERIC(15, 2), ALTER COLUMN montant_ht TYPE NUMERIC(15, 2),
--     ALTER COLUMN montant_tva TYPE NUMERIC(15, 2), ALTER COLUMN montant_ttc TYPE NUMERIC(15, 2);
