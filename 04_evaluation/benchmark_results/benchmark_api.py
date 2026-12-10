"""Mesure le temps de bout en bout d'un upload de facture via l'API.

Variables d'environnement :
  EVAL_API_URL   : URL de base de l'API (defaut http://127.0.0.1:8000)
  EVAL_API_TOKEN : JWT optionnel. S'il est fourni, l'upload est rattache a
                   l'utilisateur et le document est supprime ensuite
                   (DELETE /documents/{id} exige une authentification).
"""
import os
import sys
import time
from pathlib import Path

import requests

API_URL = os.getenv("EVAL_API_URL", "http://127.0.0.1:8000").rstrip("/")
URL = f"{API_URL}/documents/upload"
TOKEN = os.getenv("EVAL_API_TOKEN")
HEADERS = {"Authorization": f"Bearer {TOKEN}"} if TOKEN else {}

PDF_PATH = Path(__file__).resolve().parents[2] / "03_data" / "energy_invoices" / "fac_001_steg_vec.pdf"

print(f"Uploading {PDF_PATH} to {URL} ...")
start = time.perf_counter()

try:
    with open(PDF_PATH, "rb") as f:
        files = {"file": ("fac_001_steg_vec.pdf", f, "application/pdf")}
        data = {"extractor_type": "ppocr"}
        response = requests.post(URL, files=files, data=data, headers=HEADERS, timeout=600)
except Exception as e:
    print(f"Error: {e}")
    sys.exit(1)

elapsed = time.perf_counter() - start

print(f"\nStatus Code: {response.status_code}")
if response.status_code in (200, 201):
    res_json = response.json()
    print(f"Total Request Time (from client): {elapsed:.2f} s")

    # La reponse est un FactureOut a plat (compat: ancienne cle "facture")
    fact = res_json.get("facture", res_json)
    print(f"Pipeline Internal Time (temps_traitement_s): {fact.get('temps_traitement_s', 'N/A')} s")
    print(f"Invoice Number: {fact.get('numero_facture')}")
    print(f"Total: {fact.get('total')}")
    print(f"Confidence: {fact.get('score_confiance')}")

    doc_id = fact.get("document_id")
    if doc_id is not None:
        if TOKEN:
            d = requests.delete(f"{API_URL}/documents/{doc_id}", headers=HEADERS, timeout=30)
            print(f"\nCleanup: DELETE /documents/{doc_id} -> {d.status_code}")
        else:
            print(f"\n[NOTE] Document cree anonymement: document_id={doc_id}. "
                  "La suppression exige un token (definir EVAL_API_TOKEN).")
else:
    print(response.text)
