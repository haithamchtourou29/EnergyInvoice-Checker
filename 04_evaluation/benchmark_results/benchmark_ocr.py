"""
Benchmark OCR avec moteur ONNX Runtime
Contournement du bug oneDNN PIR de paddlepaddle 3.3.1 CPU
"""
import sys
import os
import time
import tempfile
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8', errors='replace')

PROJECT_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PROJECT_ROOT / "01_backend"))

from app.pipeline.pdf_converter import convert_pdf_to_image_bytes

PDF_PATH = PROJECT_ROOT / "03_data" / "energy_invoices" / "fac_001_steg_vec.pdf"
print(f"PDF: {PDF_PATH}")
print(f"Existe: {PDF_PATH.exists()}")


def run_benchmarks(image_path: str) -> None:
    print("\n--- Test 1: Paddle static (baseline - va probablement crasher) ---")
    try:
        from paddleocr import PaddleOCR
        t0 = time.perf_counter()
        ocr_static = PaddleOCR(
            use_doc_orientation_classify=False,
            use_textline_orientation=False,
            use_doc_unwarping=False,
            engine="paddle_static",
        )
        print(f"Init paddle_static: {time.perf_counter()-t0:.2f}s")
        t1 = time.perf_counter()
        res = ocr_static.predict(image_path)
        print(f"Predict paddle_static: {time.perf_counter()-t1:.2f}s")
    except Exception as e:
        print(f"ERREUR paddle_static: {type(e).__name__}: {e}")

    print("\n--- Test 2: ONNX Runtime ---")
    try:
        from paddleocr import PaddleOCR
        t0 = time.perf_counter()
        ocr_onnx = PaddleOCR(
            use_doc_orientation_classify=False,
            use_textline_orientation=False,
            use_doc_unwarping=False,
            engine="onnxruntime",
        )
        print(f"Init onnxruntime: {time.perf_counter()-t0:.2f}s")
        t1 = time.perf_counter()
        res = ocr_onnx.predict(image_path)
        print(f"Predict onnxruntime: {time.perf_counter()-t1:.2f}s")
        n_lines = sum(len(r.get('rec_texts', [])) for r in res if isinstance(r, dict))
        print(f"Lignes detectees: {n_lines}")
    except Exception as e:
        print(f"ERREUR onnxruntime: {type(e).__name__}: {e}")

    print("\n--- Test 3: Paddle dynamic ---")
    try:
        from paddleocr import PaddleOCR
        t0 = time.perf_counter()
        ocr_dyn = PaddleOCR(
            use_doc_orientation_classify=False,
            use_textline_orientation=False,
            use_doc_unwarping=False,
            engine="paddle_dynamic",
        )
        print(f"Init paddle_dynamic: {time.perf_counter()-t0:.2f}s")
        t1 = time.perf_counter()
        res = ocr_dyn.predict(image_path)
        print(f"Predict paddle_dynamic: {time.perf_counter()-t1:.2f}s")
        n_lines = sum(len(r.get('rec_texts', [])) for r in res if isinstance(r, dict))
        print(f"Lignes detectees: {n_lines}")
    except Exception as e:
        print(f"ERREUR paddle_dynamic: {type(e).__name__}: {e}")


# PaddleOCR.predict est benchmarke sur une image : rendu de la 1re page en PNG temporaire
fd, IMAGE_PATH = tempfile.mkstemp(suffix=".png", prefix="fac_001_")
try:
    with os.fdopen(fd, "wb") as tmp:
        tmp.write(convert_pdf_to_image_bytes(str(PDF_PATH)))
    print(f"Image temporaire: {IMAGE_PATH}")
    run_benchmarks(IMAGE_PATH)
finally:
    try:
        os.remove(IMAGE_PATH)
    except OSError:
        pass
