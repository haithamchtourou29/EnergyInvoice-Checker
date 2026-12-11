"""OCR PaddleOCR des 50 factures STEG avec positions (mis en cache dans 03_data/test_steg/_cache_ocr_positions)."""
import json, logging, sys, time
from pathlib import Path
import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "01_backend"))
logging.disable(logging.CRITICAL)
from app.pipeline.ocr.paddle_engine import PaddleOCREngine  # noqa: E402

DATA = ROOT / "03_data" / "test_steg"
OUT = DATA / "_cache_ocr_positions"
OUT.mkdir(exist_ok=True)
eng = PaddleOCREngine()
for png in sorted(DATA.glob("facture_*.png")):
    dst = OUT / (png.stem + ".json")
    if dst.exists():
        continue
    t = time.perf_counter()
    rows = eng.extract_local(str(png))
    out = {"duration_s": round(time.perf_counter() - t, 1),
           "rows": [{"text": r["text"], "confidence": float(r.get("confidence") or 0),
                     "bbox": np.asarray(r["bbox"]).tolist()} for r in rows]}
    dst.write_text(json.dumps(out, ensure_ascii=False), encoding="utf-8")
    print(png.stem, out["duration_s"], "s", flush=True)
