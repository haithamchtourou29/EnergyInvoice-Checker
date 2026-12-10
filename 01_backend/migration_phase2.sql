-- Migration SQL Phase 2 : Data Lineage et Traçabilité Complète
-- A exécuter dans la base de données PostgreSQL 'neon' (ou équivalent)

-- [UP] Ajouter la colonne document_lineage à la table factures
ALTER TABLE factures ADD COLUMN document_lineage JSONB DEFAULT NULL;

-- Remarque: La table lignes_facture a déjà une colonne donnees_brutes (JSONB)
-- que nous utilisons désormais pour stocker le lineage par ligne.

-- [DOWN] Rollback de la migration (en cas de problème)
-- ALTER TABLE factures DROP COLUMN document_lineage;
