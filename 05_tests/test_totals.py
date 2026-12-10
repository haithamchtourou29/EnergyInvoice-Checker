"""Verifie la coherence quantite x prix = montant des lignes renvoyees par l'API.

Variables d'environnement :
  EVAL_API_URL   : URL de base de l'API (defaut http://127.0.0.1:8000)
  EVAL_API_TOKEN : JWT optionnel. S'il est fourni, l'upload est rattache a
                   l'utilisateur et le document est supprime ensuite
                   (DELETE /documents/{id} exige une authentification).
"""
import json
import os
from pathlib import Path

import requests

API_URL = os.getenv("EVAL_API_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN = os.getenv("EVAL_API_TOKEN")
HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}

PDF_PATH = Path(__file__).resolve().parents[1] / "03_data" / "energy_invoices" / "fac_001_steg_vec.pdf"

with open(PDF_PATH, "rb") as f:
    r = requests.post(
        f"{API_URL}/documents/upload",
        files={"file": ("fac_001_steg_vec.pdf", f, "application/pdf")},
        data={"extractor_type": "ppocr"},
        headers=HEADERS,
        timeout=300,
    )
data = r.json()
print(f"Status: {r.status_code}")
if r.status_code != 201:
    print("Error detail:", json.dumps(data, indent=2))
print()

try:
    for l in data.get("lignes", []):
        q = l.get("quantite", "?")
        p = l.get("prix_unitaire", "?")
        t = l.get("montant_ht", "?")
        desc = (l.get("description", "") or "")[:50]

        if isinstance(q, (int, float)) and isinstance(p, (int, float)):
            expected = round(q * p, 2)
            status = "OK" if t == expected else f"WRONG (expected {expected})"
        else:
            status = "SKIP"

        print(f"  Qty={q} x Price={p} = Total={t}  [{status}]  {desc}")
finally:
    doc_id = data.get("document_id") if r.status_code == 201 else None
    if doc_id is not None:
        if TOKEN:
            d = requests.delete(f"{API_URL}/documents/{doc_id}", headers=HEADERS, timeout=30)
            print(f"\nCleanup: DELETE /documents/{doc_id} -> {d.status_code}")
        else:
            print(f"\n[NOTE] Document cree anonymement: document_id={doc_id}. "
                  "La suppression exige un token (definir EVAL_API_TOKEN).")
