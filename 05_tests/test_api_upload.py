"""Teste l'upload d'une facture reelle via l'API avec le moteur ppocr.

Variables d'environnement :
  EVAL_API_URL   : URL de base de l'API (defaut http://127.0.0.1:8000)
  EVAL_API_TOKEN : JWT optionnel. S'il est fourni, l'upload est rattache a
                   l'utilisateur et les documents crees sont supprimes ensuite
                   (DELETE /documents/{id} exige une authentification).
"""
import os
import time
from pathlib import Path

import requests

API_URL = os.getenv("EVAL_API_URL", "http://127.0.0.1:8000").rstrip("/")
TOKEN = os.getenv("EVAL_API_TOKEN")
HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}
url = f"{API_URL}/documents/upload"

PDF_PATH = Path(__file__).resolve().parents[1] / "03_data" / "energy_invoices" / "fac_001_steg_vec.pdf"

created_ids = []


def upload(extractor_type: str):
    with open(PDF_PATH, "rb") as f:
        files = {"file": ("fac_001_steg_vec.pdf", f, "application/pdf")}
        data = {"extractor_type": extractor_type}
        r = requests.post(url, files=files, data=data, headers=HEADERS, timeout=300)
    if r.status_code == 201:
        doc_id = r.json().get("document_id")
        if doc_id is not None:
            created_ids.append(doc_id)
    return r


try:
    # Test PPOCR
    print("Testing upload with extractor_type=ppocr...")
    t0 = time.time()
    r = upload("ppocr")
    print(f"PPOCR Status: {r.status_code} in {round(time.time()-t0, 2)}s")
    if r.status_code == 201:
        print("PPOCR JSON Keys:", list(r.json().keys()))
    else:
        print("PPOCR Error:", r.text[:300])

finally:
    for doc_id in created_ids:
        if TOKEN:
            d = requests.delete(f"{API_URL}/documents/{doc_id}", headers=HEADERS, timeout=30)
            print(f"Cleanup: DELETE /documents/{doc_id} -> {d.status_code}")
        else:
            print(f"[NOTE] Document cree anonymement: document_id={doc_id}. "
                  "La suppression exige un token (definir EVAL_API_TOKEN).")
