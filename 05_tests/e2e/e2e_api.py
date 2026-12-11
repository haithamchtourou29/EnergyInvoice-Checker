"""E2E API P33 contre http://127.0.0.1:8000 — ne laisse aucun document de test en base.

Usage (serveur lancé) :
    python 05_tests\\e2e\\e2e_api.py <racine_projet> demo@energyinvoice.tn <mot_de_passe>
"""
import sys, os, io, json, requests
ROOT = sys.argv[1]
DEMO_EMAIL, DEMO_PWD = sys.argv[2], sys.argv[3]
sys.path.insert(0, os.path.join(ROOT, "01_backend"))
from app.pipeline.pdf_converter import convert_pdf_to_image_bytes

B = "http://127.0.0.1:8000"
INV = os.path.join(ROOT, "03_data", "energy_invoices")
results = []
def check(name, cond, info=""):
    results.append((name, bool(cond)))
    print(f"[{'PASS' if cond else 'FAIL'}] {name} {info}")

# ── Auth ────────────────────────────────────────────────────────────────
r = requests.post(f"{B}/auth/register", json={"nom": "Compte Démo", "email": DEMO_EMAIL, "password": DEMO_PWD, "role": "operateur"})
check("POST /auth/register (201 nouveau ou 409 existant)", r.status_code in (201, 409), r.status_code)
r2 = requests.post(f"{B}/auth/register", json={"nom": "x", "email": DEMO_EMAIL, "password": DEMO_PWD})
check("POST /auth/register doublon -> 409", r2.status_code == 409, r2.status_code)
r = requests.post(f"{B}/auth/login", data={"username": DEMO_EMAIL, "password": DEMO_PWD})
check("POST /auth/login -> 200 + token", r.status_code == 200 and "access_token" in r.json(), r.status_code)
H = {"Authorization": f"Bearer {r.json()['access_token']}"}
r = requests.post(f"{B}/auth/login", data={"username": DEMO_EMAIL, "password": "mauvais"})
check("POST /auth/login mauvais mdp -> 401", r.status_code == 401, r.status_code)
r = requests.get(f"{B}/auth/me", headers=H)
check("GET /auth/me -> 200", r.status_code == 200 and r.json().get("email") == DEMO_EMAIL, r.status_code)
check("GET /auth/me sans token -> 401", requests.get(f"{B}/auth/me").status_code == 401)

# ── Statut moteurs ──────────────────────────────────────────────────────
r = requests.get(f"{B}/documents/engines/status")
check("GET /documents/engines/status -> 200", r.status_code == 200, json.dumps(r.json())[:160])

created = []
try:
    # ── Moteur inconnu refusé (seul PP-OCR existe) ─────────────────────
    nb_avant = len(requests.get(f"{B}/documents/", headers=H).json())
    with open(os.path.join(INV, "fac_001_steg_vec.pdf"), "rb") as f:
        r = requests.post(f"{B}/documents/upload", headers=H, files={"file": ("fac_001_steg_vec.pdf", f, "application/pdf")}, data={"extractor_type": "moteur_inconnu"}, timeout=60)
    nb_apres = len(requests.get(f"{B}/documents/", headers=H).json())
    check("POST upload moteur inconnu -> 400, aucun document créé", r.status_code == 400 and nb_apres == nb_avant, f"{r.status_code} {nb_avant}->{nb_apres}")

    # ── Upload PDF + image avec token ──────────────────────────────────
    with open(os.path.join(INV, "fac_016_suez_anomalie_ligne.pdf"), "rb") as f:
        r = requests.post(f"{B}/documents/upload", headers=H, files={"file": ("fac_016_suez_anomalie_ligne.pdf", f, "application/pdf")}, data={"extractor_type": "ppocr"}, timeout=240)
    check("POST upload PDF (ppocr, token) -> 201", r.status_code == 201, r.status_code)
    pdf = r.json(); pdf_id = pdf["document_id"]; created.append(pdf_id)
    check("  fac_016 détectée a_verifier avec INVALID_LINE_TOTAL", pdf["statut_validation"] == "a_verifier" and any(w.get("code") == "INVALID_LINE_TOTAL" for w in pdf.get("avertissements") or []), [w.get("code") for w in pdf.get("avertissements") or []])

    png = convert_pdf_to_image_bytes(os.path.join(INV, "fac_002_edf_vec.pdf"))
    r = requests.post(f"{B}/documents/upload", headers=H, files={"file": ("fac_002_edf.png", io.BytesIO(png), "image/png")}, data={"extractor_type": "ppocr"}, timeout=240)
    check("POST upload image PNG (ppocr, token) -> 201", r.status_code == 201, r.status_code)
    img = r.json(); img_id = img["document_id"]; created.append(img_id)
    check("  image : EDF HT=300 TVA=60 TTC=360 valide", (img["vendeur"], img["sous_total"], img["taxe"], img["total"], img["statut_validation"]) == ("EDF", 300.0, 60.0, 360.0, "valide"), (img["vendeur"], img["sous_total"], img["taxe"], img["total"], img["statut_validation"]))

    for did in (pdf_id, img_id):
        r = requests.get(f"{B}/documents/{did}/preview", headers=H)
        check(f"GET /documents/{did}/preview -> 200 image/png", r.status_code == 200 and r.headers.get("content-type", "").startswith("image/png") and r.content[:4] == b"\x89PNG", r.headers.get("content-type"))

    # ── Sécurité sans token (doc privé) ────────────────────────────────
    check("GET /documents/ sans token -> 401", requests.get(f"{B}/documents/").status_code == 401)
    check("GET /documents/{priv}/facture sans token -> 404", requests.get(f"{B}/documents/{pdf_id}/facture").status_code == 404)
    check("PUT /documents/{priv}/facture sans token -> 404", requests.put(f"{B}/documents/{pdf_id}/facture", json={"total": 1}).status_code == 404)
    check("GET /documents/{priv}/preview sans token -> 404", requests.get(f"{B}/documents/{pdf_id}/preview").status_code == 404)
    sc = requests.delete(f"{B}/documents/{pdf_id}").status_code
    check("DELETE /documents/{priv} sans token -> 401/404 (refusé)", sc in (401, 404), sc)
    for fmt in ("csv", "excel", "json"):
        check(f"GET /export/{{priv}}/{fmt} sans token -> 404", requests.get(f"{B}/export/{pdf_id}/{fmt}").status_code == 404)

    # ── PUT : anomalies puis correction ────────────────────────────────
    bad = {"sous_total": 135.0, "taxe": 13.5, "total": 200.0, "lignes": [
        {"description": "Consommation Eau (m3)", "quantite": 45, "prix_unitaire": 2.0, "montant_ht": 110.0},
        {"description": "Assainissement", "quantite": 1, "prix_unitaire": 20.0, "montant_ht": 20.0}]}
    r = requests.put(f"{B}/documents/{pdf_id}/facture", headers=H, json=bad)
    codes = sorted(w["code"] for w in r.json().get("avertissements") or [])
    check("PUT anomalies -> a_verifier + LINE/SUBTOTAL/TOTAL", r.status_code == 200 and r.json()["statut_validation"] == "a_verifier" and {"INVALID_LINE_TOTAL", "INVALID_SUBTOTAL", "INVALID_TOTAL"} <= set(codes), codes)
    good = {"sous_total": 115.0, "taxe": 11.5, "total": 126.5, "lignes": [
        {"description": "Consommation Eau (m3)", "quantite": 45, "prix_unitaire": 2.0, "montant_ht": 90.0},
        {"description": "Assainissement", "quantite": 1, "prix_unitaire": 25.0, "montant_ht": 25.0}]}
    r = requests.put(f"{B}/documents/{pdf_id}/facture", headers=H, json=good)
    check("PUT correction -> valide, 0 avertissement", r.status_code == 200 and r.json()["statut_validation"] == "valide" and not r.json().get("avertissements"), r.json().get("statut_validation"))
    r = requests.get(f"{B}/documents/{pdf_id}/facture", headers=H)
    check("GET /facture relu depuis PostgreSQL -> valide, total 126.5", r.status_code == 200 and r.json()["statut_validation"] == "valide" and r.json()["total"] == 126.5 and len(r.json()["lignes"]) == 2)

    # ── Exports ────────────────────────────────────────────────────────
    for fmt, ctype in (("csv", "text/csv"), ("excel", "spreadsheetml"), ("json", "application/json")):
        r = requests.get(f"{B}/export/{pdf_id}/{fmt}", headers=H)
        check(f"GET /export/{{id}}/{fmt} -> 200", r.status_code == 200 and ctype in r.headers.get("content-type", "") and len(r.content) > 0, r.headers.get("content-type"))
finally:
    for did in created:
        sc = requests.delete(f"{B}/documents/{did}", headers=H).status_code
        check(f"DELETE /documents/{did} -> 204", sc == 204, sc)
        check(f"  GET /documents/{did}/facture après suppression -> 404", requests.get(f"{B}/documents/{did}/facture", headers=H).status_code == 404)
    left = requests.get(f"{B}/documents/", headers=H).json()
    check("Aucun document de test restant pour le compte démo", left == [], left)

s = requests.get(f"{B}/documents/stats").json()
print("STATS:", {k: s[k] for k in ("total_factures", "valides", "anomalies", "taux_validation")})
ok = sum(1 for _, c in results if c)
print(f"\nE2E API : {ok}/{len(results)} PASS")
sys.exit(0 if ok == len(results) else 1)
