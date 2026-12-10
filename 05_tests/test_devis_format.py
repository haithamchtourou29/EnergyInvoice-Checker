import unittest
import pandas as pd
from app.pipeline.extraction.invoice_extractor import InvoiceExtractor
from app.pipeline.extraction.lineage import DocumentLineage

class TestDevisCommercial(unittest.TestCase):
    def test_devis_commercial_tunisie(self):
        df = pd.DataFrame([
            {"text": "Houssine hentati", "bbox": [[39, 43], [192, 43], [192, 63], [39, 63]]},
            {"text": "DEVIS COMMERCIAL", "bbox": [[418, 49], [557, 49], [557, 66], [418, 66]]},
            {"text": "rte bouzaien", "bbox": [[39, 85], [98, 85], [98, 99], [39, 99]]},
            {"text": "N° : DV-2026-0003", "bbox": [[367, 89], [481, 89], [481, 103], [367, 103]]},
            {"text": "Sfax, tunisie", "bbox": [[39, 99], [97, 99], [97, 113], [39, 113]]},
            {"text": "Date : 2026-10-13", "bbox": [[366, 109], [449, 109], [449, 122], [366, 122]]},
            {"text": "CLIENT / DESTINATAIRE", "bbox": [[52, 208], [152, 208], [152, 222], [52, 222]]},
            {"text": "Chtourou Haitham", "bbox": [[53, 228], [163, 228], [163, 242], [53, 242]]},
            {"text": "Matricule Fiscale : ddd", "bbox": [[51, 244], [156, 244], [156, 257], [51, 257]]},
            {"text": "Désignation des prestations & fournitures", "bbox": [[82, 351], [269, 351], [269, 365], [82, 365]]},
            {"text": "Qté", "bbox": [[358, 349], [381, 349], [381, 366], [358, 366]]},
            {"text": "P.U HT", "bbox": [[494, 350], [529, 350], [529, 366], [494, 366]]},
            {"text": "Total HT", "bbox": [[571, 350], [613, 350], [613, 366], [571, 366]]},
            {"text": "1", "bbox": [[55, 381], [63, 381], [63, 391], [55, 391]]},
            {"text": "x", "bbox": [[81, 381], [91, 381], [91, 392], [81, 392]]},
            {"text": "1", "bbox": [[365, 381], [373, 381], [373, 391], [365, 391]]},
            {"text": "5000.000", "bbox": [[482, 379], [529, 379], [529, 393], [482, 393]]},
            {"text": "5000.000", "bbox": [[566, 379], [614, 379], [614, 393], [566, 393]]},
            {"text": "Total Brut HT :", "bbox": [[357, 451], [422, 451], [422, 462], [357, 462]]},
            {"text": "5000.000 DT", "bbox": [[559, 449], [621, 449], [621, 463], [559, 463]]},
            {"text": "Total Net HT :", "bbox": [[356, 467], [422, 467], [422, 481], [356, 481]]},
            {"text": "5000.000 DT", "bbox": [[559, 467], [621, 467], [621, 481], [559, 481]]},
            {"text": "TVA (0% - Exonéré) :", "bbox": [[355, 485], [448, 485], [448, 499], [355, 499]]},
            {"text": "0.000 DT", "bbox": [[575, 485], [621, 485], [621, 499], [575, 499]]},
            {"text": "TOTAL TTC :", "bbox": [[356, 523], [430, 523], [430, 540], [356, 540]]},
            {"text": "5001.000 DT", "bbox": [[546, 522], [619, 522], [619, 539], [546, 539]]},
        ])

        extractor = InvoiceExtractor()
        lin: DocumentLineage = extractor.extract(df)

        self.assertEqual(lin.invoice_number.value, "DV-2026-0003")
        self.assertEqual(lin.invoice_date.value, "2026-10-13")
        self.assertEqual(lin.seller.value, "Houssine hentati")
        self.assertEqual(lin.client.value, "Chtourou Haitham")
        self.assertEqual(float(lin.subtotal.value), 5000.0)
        self.assertEqual(float(lin.tax.value), 0.0)
        self.assertEqual(float(lin.total.value), 5001.0)

if __name__ == "__main__":
    unittest.main()
