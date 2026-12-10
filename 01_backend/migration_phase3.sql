-- Migration SQL Phase 3 : Consensus Multi-Moteurs
-- A exécuter dans la base de données PostgreSQL

-- [UP]
ALTER TABLE factures ADD COLUMN document_consensus JSONB DEFAULT NULL;

-- Index GIN pour recherche rapide dans le JSONB de consensus
CREATE INDEX IF NOT EXISTS idx_factures_consensus_gin
    ON factures USING GIN (document_consensus);

-- [DOWN] Rollback
-- DROP INDEX IF EXISTS idx_factures_consensus_gin;
-- ALTER TABLE factures DROP COLUMN document_consensus;
