"""Vérification navigateur réelle (Edge via Playwright) de /ui, /dashboard, /split-screen.

Prérequis : pip install playwright (utilise Edge installé, channel="msedge").
Usage (serveur lancé, base = 16 factures) :
    python 05_tests\\e2e\\e2e_browser.py <racine_projet> demo@energyinvoice.tn <mot_de_passe>
Captures écrites dans 06_docs/captures/. Tous les uploads de test sont supprimés.
"""
import sys, os, re, requests
from playwright.sync_api import sync_playwright

ROOT, EMAIL, PWD = sys.argv[1], sys.argv[2], sys.argv[3]
SHOTS = os.path.join(ROOT, "06_docs", "captures"); os.makedirs(SHOTS, exist_ok=True)
INV = os.path.join(ROOT, "03_data", "energy_invoices")
B = "http://127.0.0.1:8000"
results, console_errors = [], []

def check(name, cond, info=""):
    results.append((name, bool(cond))); print(f"[{'PASS' if cond else 'FAIL'}] {name} {info}", flush=True)

def watch(page, label):
    page.on("console", lambda m: m.type == "error" and console_errors.append(f"{label} console: {m.text}"))
    page.on("pageerror", lambda e: console_errors.append(f"{label} pageerror: {e}"))
    page.on("response", lambda r: r.status >= 400 and console_errors.append(f"{label} HTTP {r.status} {r.url}"))

tok = requests.post(f"{B}/auth/login", data={"username": EMAIL, "password": PWD}).json()["access_token"]
H = {"Authorization": f"Bearer {tok}"}
to_delete = []

with sync_playwright() as p:
    br = p.chromium.launch(channel="msedge")
    try:
        # /ui : mode démo
        ctx = br.new_context(viewport={"width": 1440, "height": 900}, accept_downloads=True)
        pg = ctx.new_page(); watch(pg, "/ui guest")
        pg.goto(f"{B}/ui"); pg.wait_for_load_state("networkidle")
        check("/ui overlay login visible", pg.locator("#loginOverlay").is_visible())
        pg.get_by_text("Continuer en mode Démo (sans compte)").click()
        pg.wait_for_selector("#loginOverlay", state="hidden", timeout=5000)
        check("/ui bouton 'Continuer en mode Démo' -> overlay fermé", not pg.locator("#loginOverlay").is_visible(), pg.locator("#ubEmail").inner_text())
        check("/ui moteur unique PP-OCR sélectionné, aucune autre carte moteur",
              "selected-ppocr" in pg.locator("#cardPPOCR").get_attribute("class") and pg.locator("[id^=card]:not(#cardPPOCR)").count() == 0,
              pg.locator("#cardPPOCR").get_attribute("class"))
        ctx.close()

        # /ui : login JWT + uploads (supprimés ensuite)
        ctx = br.new_context(viewport={"width": 1440, "height": 1000}, accept_downloads=True)
        pg = ctx.new_page(); watch(pg, "/ui jwt")
        pg.goto(f"{B}/ui"); pg.wait_for_load_state("networkidle")
        pg.fill("#loginEmail", EMAIL); pg.fill("#loginPassword", PWD); pg.click("#btnLogin")
        pg.wait_for_selector("#loginOverlay", state="hidden", timeout=10000)
        check("/ui login JWT -> overlay fermé + token stocké", pg.evaluate("!!localStorage.getItem('ocr_jwt')"), pg.locator("#ubEmail").inner_text())

        pg.set_input_files("#fileInput", os.path.join(INV, "fac_001_steg_vec.pdf"))
        pg.wait_for_selector("#resultsBlock", state="visible", timeout=240000)
        pg.wait_for_function("document.getElementById('invSeller').innerText !== '-'", timeout=10000)
        vals = [pg.locator(s).inner_text() for s in ("#invSeller", "#invSubtotal", "#invTax", "#invTotal")]
        check("/ui fac_001 : STEG 120,000 / 22,800 / 142,800 DT", vals == ["STEG", "120,000 DT", "22,800 DT", "142,800 DT"], vals)
        nrows = pg.locator("#tableBody tr").count()
        check("/ui fac_001 : 2 lignes", nrows == 2, nrows)
        box = pg.locator("#anomalyAlertBox")
        check("/ui fac_001 : panneau vert #anomalyAlertBox.ok", box.is_visible() and "ok" in box.get_attribute("class").split(), box.get_attribute("class"))
        href = pg.locator("#openSplitBtn").get_attribute("href")
        m = re.search(r"doc_id=(\d+)", href or ""); check("/ui lien /split-screen?doc_id=...", bool(m), href)
        if m: to_delete.append(int(m.group(1)))
        pg.screenshot(path=os.path.join(SHOTS, "ui_fac001_conforme.png"), full_page=True)
        for fmt, ext in (("csv", "csv"), ("excel", "xlsx"), ("json", "json")):
            with pg.expect_download(timeout=20000) as d:
                pg.evaluate(f"exportDocument('{fmt}')")
            dl = d.value; path = os.path.join(os.environ.get("TEMP", "."), dl.suggested_filename); dl.save_as(path)
            check(f"/ui téléchargement {fmt.upper()}", dl.suggested_filename.endswith(ext) and os.path.getsize(path) > 0, f"{dl.suggested_filename} {os.path.getsize(path)} o")
            os.remove(path)

        pg.set_input_files("#fileInput", os.path.join(INV, "fac_004_edf_anomalie_ttc.pdf"))
        pg.wait_for_function("document.getElementById('openSplitBtn').href.indexOf('doc_id=%d') === -1 && document.getElementById('resultsBlock').style.display !== 'none' && document.getElementById('invSeller').innerText === 'EDF'" % to_delete[-1], timeout=240000)
        box = pg.locator("#anomalyAlertBox")
        txt = box.inner_text()
        codes = [li.get_attribute("title") or "" for li in box.locator("li").all()]
        check("/ui fac_004 : panneau rouge #anomalyAlertBox.warn avec alerte INVALID_TOTAL en infobulle", "warn" in box.get_attribute("class").split() and any(c.startswith("INVALID_TOTAL") for c in codes), txt.replace("\n", " | ")[:200])
        m = re.search(r"doc_id=(\d+)", pg.locator("#openSplitBtn").get_attribute("href") or "")
        if m: to_delete.append(int(m.group(1)))
        pg.screenshot(path=os.path.join(SHOTS, "ui_fac004_anomalie.png"), full_page=True)
        ctx.close()
    finally:
        for did in to_delete:
            sc = requests.delete(f"{B}/documents/{did}", headers=H).status_code
            check(f"nettoyage upload /ui doc {did} -> 204", sc == 204, sc)

    # /dashboard (mode démo)
    ctx = br.new_context(viewport={"width": 1440, "height": 1100})
    pg = ctx.new_page(); watch(pg, "/dashboard")
    pg.goto(f"{B}/dashboard"); pg.wait_for_load_state("networkidle")
    pg.wait_for_function("document.getElementById('kpiTotal').innerText !== '—'", timeout=15000)
    k = {i: pg.locator(f"#{i}").inner_text() for i in ("kpiTotal", "kpiValidRate", "kpiAnomalyCount", "kpiAvgTime", "kpiAvgScore")}
    check("/dashboard KPI total = 16", k["kpiTotal"].strip() == "16", k)
    check("/dashboard taux 75% + '12 conforme(s) · 4 à vérifier'", "75" in k["kpiValidRate"] and "12 conforme" in k["kpiAnomalyCount"] and "4 à vérifier" in k["kpiAnomalyCount"], (k["kpiValidRate"], k["kpiAnomalyCount"]))
    check("/dashboard temps moyen + score moyen affichés", k["kpiAvgTime"] not in ("—", "") and k["kpiAvgScore"] not in ("—", ""), (k["kpiAvgTime"], k["kpiAvgScore"]))
    charts = pg.evaluate("['monthlyChart','supplierChart'].map(id => !!(window.Chart && Chart.getChart(id)))")
    check("/dashboard Chart.js monthlyChart + supplierChart rendus", charts == [True, True], charts)
    check("/dashboard Chart.js chargé en local (/static/assets)", pg.evaluate("[...document.scripts].some(s => s.src.endsWith('/static/assets/chart.umd.min.js'))") and pg.evaluate("Chart.version"), pg.evaluate("Chart.version"))
    nb_ok, nb_bad = pg.locator(".badge-reconciled").count(), pg.locator(".badge-warning").count()
    check("/dashboard badges Validé / À vérifier présents", nb_ok > 0 and nb_bad > 0, f"{nb_ok} verts / {nb_bad} rouges")
    check("/dashboard texte badges", "VALIDÉ" in pg.locator(".badge-reconciled").first.inner_text().upper() and "À VÉRIFIER" in pg.locator(".badge-warning").first.inner_text().upper())
    links = pg.locator("a:has-text('Ouvrir')"); h = links.first.get_attribute("href")
    check("/dashboard lien Ouvrir -> /split-screen?doc_id=", links.count() > 0 and h.startswith("/split-screen?doc_id="), f"{links.count()} liens, {h}")
    pg.screenshot(path=os.path.join(SHOTS, "dashboard.png"), full_page=True)
    ctx.close()

    stats = requests.get(f"{B}/documents/stats").json()
    by_name = {r["nom_fichier"]: r["document_id"] for r in stats["recent"]}

    # /split-screen (mode démo)
    ctx = br.new_context(viewport={"width": 1600, "height": 1000})
    pg = ctx.new_page(); watch(pg, "/split-screen guest")
    for fname in ("fac_004_edf_anomalie_ttc.pdf", "fac_016_suez_anomalie_ligne.pdf"):
        did = by_name.get(fname)
        pg.goto(f"{B}/split-screen?doc_id={did}"); pg.wait_for_load_state("networkidle")
        pg.wait_for_function("document.getElementById('realDocPreview').style.display === 'block' && document.getElementById('realDocPreview').naturalWidth > 0", timeout=30000)
        nopt = pg.locator("#docSelect option").count()
        check(f"/split-screen (démo) #docSelect peuplé", nopt >= 16, f"{nopt} options")
        check(f"/split-screen (démo) aperçu #realDocPreview {fname}", pg.evaluate("document.getElementById('realDocPreview').naturalWidth") > 0)
        pill = pg.locator("#reconciliationPill")
        check(f"/split-screen {fname} pilule ROUGE status-discrepancy", "status-discrepancy" in pill.get_attribute("class"), pill.inner_text())
        pg.screenshot(path=os.path.join(SHOTS, f"split_{fname[:7]}_anomalie.png"))
    ctx.close()

    # /split-screen (JWT) : correction + sauvegarde sur document temporaire
    with open(os.path.join(INV, "fac_004_edf_anomalie_ttc.pdf"), "rb") as f:
        tmp_id = requests.post(f"{B}/documents/upload", headers=H, files={"file": ("e2e_tmp_fac_004.pdf", f, "application/pdf")}, data={"extractor_type": "ppocr"}, timeout=240).json()["document_id"]
    try:
        ctx = br.new_context(viewport={"width": 1600, "height": 1000})
        ctx.add_init_script(f"localStorage.setItem('ocr_jwt', '{tok}'); localStorage.setItem('ocr_email', '{EMAIL}');")
        pg = ctx.new_page(); watch(pg, "/split-screen jwt")
        pg.goto(f"{B}/split-screen?doc_id={tmp_id}"); pg.wait_for_load_state("networkidle")
        pg.wait_for_function("document.getElementById('realDocPreview').style.display === 'block' && document.getElementById('realDocPreview').naturalWidth > 0", timeout=30000)
        check("/split-screen (JWT) aperçu document privé affiché", True)
        check("/split-screen (JWT) pilule rouge avant correction", "status-discrepancy" in pg.locator("#reconciliationPill").get_attribute("class"), pg.locator("#reconciliationPill").inner_text())
        pg.fill("#inputTotal", "144.00"); pg.dispatch_event("#inputTotal", "input")
        check("/split-screen pilule VERTE après correction TTC=144.00", "status-reconciled" in pg.locator("#reconciliationPill").get_attribute("class"), pg.locator("#reconciliationPill").inner_text())
        pg.click(".btn-validate")
        pg.wait_for_function("/Enregistré|Échec/.test(document.querySelector('.btn-validate').innerText)", timeout=20000)
        btn = pg.locator(".btn-validate").inner_text()
        db = requests.get(f"{B}/documents/{tmp_id}/facture", headers=H).json()
        check("/split-screen 'Enregistrer et valider' -> PostgreSQL valide, TTC 144", "Enregistré" in btn and db["statut_validation"] == "valide" and db["total"] == 144.0, (btn, db["statut_validation"], db["total"]))
        pg.screenshot(path=os.path.join(SHOTS, "split_correction_validee.png"))
        ctx.close()
    finally:
        sc = requests.delete(f"{B}/documents/{tmp_id}", headers=H).status_code
        check(f"nettoyage doc temporaire {tmp_id} -> 204", sc == 204, sc)
    br.close()

check("Aucune erreur console JS / page / HTTP 5xx", not console_errors, console_errors)
s = requests.get(f"{B}/documents/stats").json()
check("État final base = 16 / 12 / 4 / 75.0", (s["total_factures"], s["valides"], s["anomalies"], s["taux_validation"]) == (16, 12, 4, 75.0), (s["total_factures"], s["valides"], s["anomalies"], s["taux_validation"]))
ok = sum(c for _, c in results); print(f"\nNAVIGATEUR : {ok}/{len(results)} PASS"); sys.exit(0 if ok == len(results) else 1)
