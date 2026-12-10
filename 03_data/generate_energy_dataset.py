#!/usr/bin/env python3
"""
generate_energy_dataset.py — Générateur de jeu de données synthétique P33 EnergyInvoice Checker
==============================================================================================
Génère 16 factures PDF d'énergie réalistes (STEG, EDF, ENGIE, TotalEnergies, Sonelgaz, SUEZ) :
  - 8 PDF vectoriels (ReportLab) avec libellés et formats variés
  - 8 PDF scannés / images (Pillow) simulant des factures numérisées
  - 12 factures mathématiquement conformes (HT + TVA = TTC et somme lignes = HT)
  - 4 factures avec anomalies intentionnelles (TTC erroné, Sous-total HT erroné, Ligne erronée)

Met à jour automatiquement 03_data/ground_truth/ground_truth.json.
"""

import json
import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "energy_invoices"
GT_PATH = BASE_DIR / "ground_truth" / "ground_truth.json"

INVOICES = [
    # ── 1..8 : PDF Vectoriels (ReportLab) ─────────────────────────────────────
    {
        "file": "fac_001_steg_vec.pdf",
        "kind": "vector",
        "num": "STEG-2026-1001",
        "fournisseur": "STEG",
        "client": "Atelier Mecanique Sfax",
        "date_facture": "2026-09-05",
        "iban": "TN5910006035183598478831",
        "currency": "DT",
        "lines": [
            ("Consommation Electricite (kWh)", 450, 0.22, 99.00),
            ("Abonnement Compteur Triphase", 1, 21.00, 21.00),
        ],
        "montant_ht": 120.00,
        "taux_tva": 19.0,
        "montant_tva": 22.80,
        "montant_ttc": 142.80,
        "is_coherent": True,
        "note": "Facture STEG vectorielle conforme",
    },
    {
        "file": "fac_002_edf_vec.pdf",
        "kind": "vector",
        "num": "EDF-2026-2044",
        "fournisseur": "EDF",
        "client": "Boulangerie Centrale",
        "date_facture": "2026-09-12",
        "iban": "FR7630006000011234567890189",
        "currency": "EUR",
        "lines": [
            ("Electricite Heures Pleines (kWh)", 1000, 0.21, 210.00),
            ("Electricite Heures Creuses (kWh)", 500, 0.14, 70.00),
            ("Abonnement Puissance 12 kVA", 1, 20.00, 20.00),
        ],
        "montant_ht": 300.00,
        "taux_tva": 20.0,
        "montant_tva": 60.00,
        "montant_ttc": 360.00,
        "is_coherent": True,
        "note": "Facture EDF vectorielle conforme",
    },
    {
        "file": "fac_003_engie_vec.pdf",
        "kind": "vector",
        "num": "ENG-2026-3091",
        "fournisseur": "ENGIE",
        "client": "Clinique Les Oliviers",
        "date_facture": "2026-09-18",
        "iban": "FR7612345678901234567890123",
        "currency": "EUR",
        "lines": [
            ("Consommation Gaz Naturel (m3)", 800, 0.45, 360.00),
            ("Contribution Tarifaire Acheminement", 1, 40.00, 40.00),
        ],
        "montant_ht": 400.00,
        "taux_tva": 20.0,
        "montant_tva": 80.00,
        "montant_ttc": 480.00,
        "is_coherent": True,
        "note": "Facture ENGIE gaz conforme",
    },
    {
        "file": "fac_004_edf_anomalie_ttc.pdf",
        "kind": "vector",
        "num": "EDF-2026-ERR1",
        "fournisseur": "EDF",
        "client": "Cabinet Medical Horizon",
        "date_facture": "2026-09-22",
        "iban": "FR7630006000011234567890189",
        "currency": "EUR",
        "lines": [
            ("Consommation Electricite (kWh)", 500, 0.20, 100.00),
            ("Abonnement Mensuel", 1, 20.00, 20.00),
        ],
        "montant_ht": 120.00,
        "taux_tva": 20.0,
        "montant_tva": 24.00,
        "montant_ttc": 150.00,  # ANOMALIE : 120 + 24 = 144.00 != 150.00
        "is_coherent": False,
        "note": "ANOMALIE TTC : 120 + 24 = 144.00 mais TTC declare = 150.00",
    },
    {
        "file": "fac_005_totalenergies_vec.pdf",
        "kind": "vector",
        "num": "TOT-2026-5512",
        "fournisseur": "TotalEnergies",
        "client": "Imprimerie Moderne",
        "date_facture": "2026-09-25",
        "iban": "FR7620041010050500013M02606",
        "currency": "EUR",
        "lines": [
            ("Fourniture Electricite Verte (kWh)", 1200, 0.18, 216.00),
            ("Redevance Reseau Distribution", 1, 34.00, 34.00),
        ],
        "montant_ht": 250.00,
        "taux_tva": 20.0,
        "montant_tva": 50.00,
        "montant_ttc": 300.00,
        "is_coherent": True,
        "note": "Facture TotalEnergies conforme",
    },
    {
        "file": "fac_006_sonelgaz_vec.pdf",
        "kind": "vector",
        "num": "SON-2026-6620",
        "fournisseur": "Sonelgaz",
        "client": "Hotel El Bahia",
        "date_facture": "2026-10-02",
        "iban": "DZ5900100023030000123456",
        "currency": "DA",
        "lines": [
            ("Energie Active Basse Tension (kWh)", 2000, 4.50, 9000.00),
            ("Prime Fixe Compteur", 1, 1000.00, 1000.00),
        ],
        "montant_ht": 10000.00,
        "taux_tva": 19.0,
        "montant_tva": 1900.00,
        "montant_ttc": 11900.00,
        "is_coherent": True,
        "note": "Facture Sonelgaz conforme",
    },
    {
        "file": "fac_007_suez_vec.pdf",
        "kind": "vector",
        "num": "SUEZ-2026-7103",
        "fournisseur": "SUEZ Eau",
        "client": "Restaurant Le Port",
        "date_facture": "2026-10-05",
        "iban": "FR7610107001011234567890129",
        "currency": "EUR",
        "lines": [
            ("Distribution Eau Potable (m3)", 120, 2.50, 300.00),
            ("Assainissement & Redevance", 1, 50.00, 50.00),
        ],
        "montant_ht": 350.00,
        "taux_tva": 10.0,
        "montant_tva": 35.00,
        "montant_ttc": 385.00,
        "is_coherent": True,
        "note": "Facture eau SUEZ conforme",
    },
    {
        "file": "fac_008_engie_anomalie_ht.pdf",
        "kind": "vector",
        "num": "ENG-2026-ERR2",
        "fournisseur": "ENGIE",
        "client": "Garage Auto Sud",
        "date_facture": "2026-10-08",
        "iban": "FR7612345678901234567890123",
        "currency": "EUR",
        "lines": [
            ("Consommation Gaz Naturel (m3)", 500, 0.40, 200.00),
            ("Abonnement Gaz Pro", 1, 40.00, 40.00),
        ],
        "montant_ht": 265.00,  # ANOMALIE : somme lignes = 240.00 != 265.00
        "taux_tva": 20.0,
        "montant_tva": 53.00,
        "montant_ttc": 318.00,
        "is_coherent": False,
        "note": "ANOMALIE SOUS-TOTAL : somme des lignes = 240.00 mais HT declare = 265.00",
    },
    # ── 9..16 : PDF Scannes / Images (Pillow -> PDF) ──────────────────────────
    {
        "file": "fac_009_steg_scan.pdf",
        "kind": "scan",
        "num": "STEG-2026-8801",
        "fournisseur": "STEG",
        "client": "Societe Textile Nord",
        "date_facture": "2026-10-10",
        "iban": "TN5910006035183598478831",
        "currency": "DT",
        "lines": [
            ("Consommation Electricite (kWh)", 1000, 0.25, 250.00),
            ("Redevance Compteur", 1, 30.00, 30.00),
        ],
        "montant_ht": 280.00,
        "taux_tva": 19.0,
        "montant_tva": 53.20,
        "montant_ttc": 333.20,
        "is_coherent": True,
        "note": "Facture STEG scannee conforme",
    },
    {
        "file": "fac_010_edf_scan.pdf",
        "kind": "scan",
        "num": "EDF-2026-8802",
        "fournisseur": "EDF",
        "client": "Librairie Atlas",
        "date_facture": "2026-10-12",
        "iban": "FR7630006000011234567890189",
        "currency": "EUR",
        "lines": [
            ("Electricite Tarif Bleu (kWh)", 600, 0.20, 120.00),
            ("Abonnement Mensuel", 1, 15.00, 15.00),
        ],
        "montant_ht": 135.00,
        "taux_tva": 20.0,
        "montant_tva": 27.00,
        "montant_ttc": 162.00,
        "is_coherent": True,
        "note": "Facture EDF scannee conforme",
    },
    {
        "file": "fac_011_steg_anomalie_ttc.pdf",
        "kind": "scan",
        "num": "STEG-2026-ERR3",
        "fournisseur": "STEG",
        "client": "Ferme Sidi Bouzid",
        "date_facture": "2026-10-14",
        "iban": "TN5910006035183598478831",
        "currency": "DT",
        "lines": [
            ("Pompage Electricite Agricole (kWh)", 1000, 0.20, 200.00),
            ("Abonnement Triphase", 1, 50.00, 50.00),
        ],
        "montant_ht": 250.00,
        "taux_tva": 19.0,
        "montant_tva": 47.50,
        "montant_ttc": 315.00,  # ANOMALIE : 250 + 47.50 = 297.50 != 315.00
        "is_coherent": False,
        "note": "ANOMALIE TTC scan : 250 + 47.50 = 297.50 mais TTC declare = 315.00",
    },
    {
        "file": "fac_012_engie_scan.pdf",
        "kind": "scan",
        "num": "ENG-2026-8804",
        "fournisseur": "ENGIE",
        "client": "Pizzeria Napoli",
        "date_facture": "2026-10-16",
        "iban": "FR7612345678901234567890123",
        "currency": "EUR",
        "lines": [
            ("Gaz Professionnel (kWh)", 2000, 0.11, 220.00),
            ("Abonnement Compteur Gaz", 1, 30.00, 30.00),
        ],
        "montant_ht": 250.00,
        "taux_tva": 20.0,
        "montant_tva": 50.00,
        "montant_ttc": 300.00,
        "is_coherent": True,
        "note": "Facture ENGIE scannee conforme",
    },
    {
        "file": "fac_013_totalenergies_scan.pdf",
        "kind": "scan",
        "num": "TOT-2026-8805",
        "fournisseur": "TotalEnergies",
        "client": "Salle Sport Zenith",
        "date_facture": "2026-10-18",
        "iban": "FR7620041010050500013M02606",
        "currency": "EUR",
        "lines": [
            ("Electricite Pro (kWh)", 1500, 0.18, 270.00),
            ("Gaz Chauffage (kWh)", 800, 0.10, 80.00),
        ],
        "montant_ht": 350.00,
        "taux_tva": 20.0,
        "montant_tva": 70.00,
        "montant_ttc": 420.00,
        "is_coherent": True,
        "note": "Facture TotalEnergies bi-energie scannee conforme",
    },
    {
        "file": "fac_014_sonede_scan.pdf",
        "kind": "scan",
        "num": "SONEDE-2026-8806",
        "fournisseur": "SONEDE",
        "client": "Station Lavage Express",
        "date_facture": "2026-10-20",
        "iban": "TN5904001020003000400055",
        "currency": "DT",
        "lines": [
            ("Consommation Eau (m3)", 200, 0.85, 170.00),
            ("Frais Fixes Compteur", 1, 10.00, 10.00),
        ],
        "montant_ht": 180.00,
        "taux_tva": 19.0,
        "montant_tva": 34.20,
        "montant_ttc": 214.20,
        "is_coherent": True,
        "note": "Facture SONEDE eau scannee conforme",
    },
    {
        "file": "fac_015_iberdrola_scan.pdf",
        "kind": "scan",
        "num": "IBE-2026-8807",
        "fournisseur": "Iberdrola",
        "client": "Startup Campus Hub",
        "date_facture": "2026-10-22",
        "iban": "ES9121000418450200051332",
        "currency": "EUR",
        "lines": [
            ("Energie Renouvelable (kWh)", 900, 0.16, 144.00),
            ("Gestion Puissance Souscrite", 1, 16.00, 16.00),
        ],
        "montant_ht": 160.00,
        "taux_tva": 20.0,
        "montant_tva": 32.00,
        "montant_ttc": 192.00,
        "is_coherent": True,
        "note": "Facture Iberdrola scannee conforme",
    },
    {
        "file": "fac_016_suez_anomalie_ligne.pdf",
        "kind": "scan",
        "num": "SUEZ-2026-ERR4",
        "fournisseur": "SUEZ Eau",
        "client": "Blanchisserie Etoile",
        "date_facture": "2026-10-25",
        "iban": "FR7610107001011234567890129",
        "currency": "EUR",
        "lines": [
            ("Consommation Eau (m3)", 45, 2.00, 110.00),  # ANOMALIE : 45 * 2.00 = 90.00 != 110.00
            ("Assainissement", 1, 25.00, 25.00),
        ],
        "montant_ht": 135.00,
        "taux_tva": 10.0,
        "montant_tva": 13.50,
        "montant_ttc": 148.50,
        "is_coherent": False,
        "note": "ANOMALIE LIGNE : 45 * 2.00 = 90.00 mais ligne facturee 110.00",
    },
]


def _load_font(size=22, bold=False):
    candidates = (
        ["C:/Windows/Fonts/arialbd.ttf", "C:/Windows/Fonts/calibrib.ttf"]
        if bold
        else ["C:/Windows/Fonts/arial.ttf", "C:/Windows/Fonts/calibri.ttf"]
    )
    for p in candidates:
        if os.path.exists(p):
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def render_vector_pdf(inv: dict, out_path: Path):
    c = canvas.Canvas(str(out_path), pagesize=A4)
    w, h = A4

    c.setFont("Helvetica-Bold", 18)
    c.drawString(45, h - 55, f"{inv['fournisseur']} - FACTURE D'ENERGIE")

    c.setFont("Helvetica", 11)
    c.drawString(45, h - 85, f"Facture N: {inv['num']}")
    c.drawString(45, h - 103, f"Date: {inv['date_facture']}")
    c.drawString(45, h - 121, f"Client: {inv['client']}")
    c.drawString(45, h - 139, f"IBAN: {inv['iban']}")

    # Table headers
    y = h - 190
    c.setFont("Helvetica-Bold", 11)
    c.drawString(45, y, "Description")
    c.drawString(310, y, "Qty")
    c.drawString(385, y, "Unit Price")
    c.drawString(475, y, "Amount")
    c.line(45, y - 6, 545, y - 6)

    c.setFont("Helvetica", 11)
    y -= 28
    for desc, qty, pu, amt in inv["lines"]:
        c.drawString(45, y, desc)
        c.drawString(310, y, str(qty))
        c.drawString(385, y, f"{pu:.2f}")
        c.drawString(475, y, f"{amt:.2f}")
        y -= 24

    c.line(45, y - 4, 545, y - 4)
    y -= 35

    # Summary block with realistic varied labels (challenge baseline vs OCR)
    c.setFont("Helvetica-Bold", 12)
    c.drawString(320, y, f"Montant Net HT: {inv['montant_ht']:.2f}")
    y -= 22
    c.drawString(320, y, f"TVA ({inv['taux_tva']:.0f}%): {inv['montant_tva']:.2f}")
    y -= 24
    c.setFont("Helvetica-Bold", 13)
    c.drawString(320, y, f"Net a payer TTC: {inv['montant_ttc']:.2f}")

    c.showPage()
    c.save()


def render_scan_pdf(inv: dict, out_path: Path):
    img = Image.new("RGB", (1150, 920), "white")
    draw = ImageDraw.Draw(img)
    f_title = _load_font(28, bold=True)
    f_bold = _load_font(22, bold=True)
    f_reg = _load_font(22, bold=False)

    draw.text((55, 45), f"{inv['fournisseur']} - FACTURE D'ENERGIE", fill="black", font=f_title)
    draw.text((55, 110), f"FACTURE N: {inv['num']}", fill="black", font=f_reg)
    draw.text((55, 150), f"Date: {inv['date_facture']}", fill="black", font=f_reg)
    draw.text((55, 190), f"Client: {inv['client']}", fill="black", font=f_reg)
    draw.text((55, 230), f"IBAN: {inv['iban']}", fill="black", font=f_reg)

    draw.text((55, 310), "Description", fill="black", font=f_bold)
    draw.text((510, 310), "Qty", fill="black", font=f_bold)
    draw.text((640, 310), "Unit Price", fill="black", font=f_bold)
    draw.text((830, 310), "Amount", fill="black", font=f_bold)
    draw.line([(55, 345), (990, 345)], fill="black", width=2)

    y = 368
    for desc, qty, pu, amt in inv["lines"]:
        draw.text((55, y), desc, fill="black", font=f_reg)
        draw.text((510, y), str(qty), fill="black", font=f_reg)
        draw.text((640, y), f"{pu:.2f}", fill="black", font=f_reg)
        draw.text((830, y), f"{amt:.2f}", fill="black", font=f_reg)
        y += 48

    draw.line([(55, y + 8), (990, y + 8)], fill="black", width=2)
    y += 40
    draw.text((540, y), f"Montant HT: {inv['montant_ht']:.2f}", fill="black", font=f_bold)
    draw.text((540, y + 45), f"TVA ({inv['taux_tva']:.0f}%): {inv['montant_tva']:.2f}", fill="black", font=f_bold)
    draw.text((540, y + 95), f"Total TTC: {inv['montant_ttc']:.2f}", fill="black", font=f_title)

    img.save(str(out_path), format="PDF")


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    GT_PATH.parent.mkdir(parents=True, exist_ok=True)

    gt_entries = []
    for inv in INVOICES:
        out_path = OUT_DIR / inv["file"]
        if inv["kind"] == "vector":
            render_vector_pdf(inv, out_path)
        else:
            render_scan_pdf(inv, out_path)

        gt_entries.append({
            "file": inv["file"],
            "fournisseur": inv["fournisseur"],
            "date_facture": inv["date_facture"],
            "montant_ht": inv["montant_ht"],
            "taux_tva": inv["taux_tva"],
            "montant_tva": inv["montant_tva"],
            "montant_ttc": inv["montant_ttc"],
            "is_coherent": inv["is_coherent"],
            "note": inv["note"],
        })

    gt_doc = {
        "_description": "Ground Truth factures energie P33 EnergyInvoice Checker (16 factures : 8 vectorielles + 8 scannees, 4 anomalies)",
        "factures": gt_entries,
    }
    with open(GT_PATH, "w", encoding="utf-8") as f:
        json.dump(gt_doc, f, ensure_ascii=False, indent=2)

    print(f"[OK] {len(gt_entries)} factures PDF generees dans {OUT_DIR}")
    print(f"[OK] Verite terrain ecrite dans {GT_PATH}")


if __name__ == "__main__":
    main()
