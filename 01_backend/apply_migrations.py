import os

# Charger .env
env_path = '.env'
if os.path.exists(env_path):
    with open(env_path) as f:
        for line in f:
            line = line.strip()
            if line and not line.startswith('#') and '=' in line:
                k, v = line.split('=', 1)
                os.environ[k.strip()] = v.strip().strip('"\'')

db_url = os.environ.get('DATABASE_URL', '')
sync_url = (db_url
    .replace('postgresql+asyncpg://', 'postgresql://')
    .replace('?ssl=require', '')
    .replace('&ssl=require', ''))
if 'neon.tech' in sync_url and 'sslmode' not in sync_url:
    sep = '&' if '?' in sync_url else '?'
    sync_url = sync_url + sep + 'sslmode=require'

import psycopg2
print("Connexion a Neon PostgreSQL...")
conn = psycopg2.connect(sync_url)
conn.autocommit = True
cur = conn.cursor()

# Verifier les colonnes existantes
cur.execute(
    "SELECT column_name FROM information_schema.columns "
    "WHERE table_name='factures' ORDER BY ordinal_position"
)
cols = [r[0] for r in cur.fetchall()]
print("Colonnes actuelles dans 'factures':")
for c in cols:
    print("  -", c)
print()

# Ajouter document_lineage si absente
if 'document_lineage' not in cols:
    print("Ajout colonne document_lineage...")
    cur.execute("ALTER TABLE factures ADD COLUMN document_lineage JSONB DEFAULT NULL")
    print("  => OK")
else:
    print("document_lineage : deja presente.")

# Ajouter document_consensus si absente
if 'document_consensus' not in cols:
    print("Ajout colonne document_consensus...")
    cur.execute("ALTER TABLE factures ADD COLUMN document_consensus JSONB DEFAULT NULL")
    print("  => OK")
else:
    print("document_consensus : deja presente.")

# Index GIN pour le consensus
print("Creation index GIN sur document_consensus...")
cur.execute(
    "CREATE INDEX IF NOT EXISTS idx_factures_consensus_gin "
    "ON factures USING GIN (document_consensus)"
)
print("  => OK")

cur.close()
conn.close()
print()
print("Base de donnees Neon a jour. Phases 2 et 3 migrees.")
