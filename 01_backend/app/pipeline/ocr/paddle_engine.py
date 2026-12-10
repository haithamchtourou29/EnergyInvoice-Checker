# File: backend/app/pipeline/ocr/paddle_engine.py
"""
Moteur OCR unifie : remote Kaggle GPU (prioritaire) ou local CPU (fallback).
Le mode est determine par la variable d'env KAGGLE_OCR_URL.
"""
import os
import threading
import logging
import hashlib
from typing import Optional
from pathlib import Path
from dotenv import load_dotenv

load_dotenv()

logger = logging.getLogger(__name__)

# ── Cache OCR par hash image (partage entre mode local et remote) ────────────
_OCR_CACHE: dict[str, list] = {}
_OCR_CACHE_MAX = 50
_CACHE_LOCK = threading.Lock()


def _image_hash(image_path: str) -> str:
    """Hash MD5 du fichier image pour le cache OCR."""
    with Path(image_path).open("rb") as f:
        return hashlib.md5(f.read()).hexdigest()


def _cache_get(key: str) -> Optional[list]:
    """Lecture thread-safe du cache."""
    with _CACHE_LOCK:
        return _OCR_CACHE.get(key)


def _cache_put(key: str, rows: list) -> None:
    """Ecriture thread-safe dans le cache avec eviction LRU simple."""
    with _CACHE_LOCK:
        if len(_OCR_CACHE) >= _OCR_CACHE_MAX:
            for old_key in list(_OCR_CACHE.keys())[:10]:
                del _OCR_CACHE[old_key]
        _OCR_CACHE[key] = rows


def is_remote_mode() -> bool:
    """True si KAGGLE_OCR_URL est defini et non-vide."""
    url = os.getenv("KAGGLE_OCR_URL", "").strip()
    return bool(url)


# ══════════════════════════════════════════════════════════════════════════════
# MODE REMOTE (Kaggle GPU) — prioritaire
# ══════════════════════════════════════════════════════════════════════════════

async def extract_remote(image_path: str) -> list[dict]:
    """
    OCR via le microservice Kaggle GPU.
    Utilise le cache local pour eviter les appels reseau redondants.
    """
    import time

    # Cache hit
    try:
        key = _image_hash(image_path)
        cached = _cache_get(key)
        if cached is not None:
            logger.debug(f"[OCR CACHE HIT] {image_path}")
            return cached
    except Exception as e:
        logger.warning(f"Erreur hash image: {e}")
        key = None

    # Appel remote
    from app.pipeline.ocr.remote_ocr_client import remote_ocr_extract

    t0 = time.perf_counter()
    rows = await remote_ocr_extract(image_path)
    elapsed = time.perf_counter() - t0
    logger.info(f"[OCR REMOTE] {elapsed:.2f}s - {len(rows)} lignes - {image_path}")

    # Mise en cache
    if key:
        _cache_put(key, rows)

    return rows


# ══════════════════════════════════════════════════════════════════════════════
# MODE LOCAL (CPU fallback) — utilise quand KAGGLE_OCR_URL n'est pas defini
# ══════════════════════════════════════════════════════════════════════════════

_LOCAL_LOCK = threading.Lock()
_LOCAL_INSTANCE = None


def get_ocr_engine():
    """Retourne le singleton PaddleOCR local (thread-safe)."""
    global _LOCAL_INSTANCE
    if _LOCAL_INSTANCE is None:
        with _LOCAL_LOCK:
            if _LOCAL_INSTANCE is None:
                from paddleocr import PaddleOCR
                logger.info("[STARTUP] Chargement PaddleOCR local en memoire...")
                import time
                t0 = time.perf_counter()
                _LOCAL_INSTANCE = PaddleOCR(
                    use_doc_orientation_classify=False,
                    use_textline_orientation=False,
                    use_doc_unwarping=False,
                    enable_mkldnn=False,
                    cpu_threads=8,
                    # Détecteur plafonné à 960 px (côté max) : ~-40% de temps CPU,
                    # sorties identiques mesurées sur factures vectorielles et scannées.
                    text_det_limit_side_len=960,
                    text_det_limit_type="max",
                )
                logger.info(
                    f"[STARTUP] PaddleOCR local pret en {time.perf_counter()-t0:.1f}s"
                )
    return _LOCAL_INSTANCE


class PaddleOCREngine:
    """
    Wrapper unifie : appelle extract_remote() en mode Kaggle,
    ou extract_local() en mode CPU.
    """

    async def extract_async(self, image_path: str) -> list[dict]:
        """Point d'entree async (utilise par pipeline_service).
        Tente le mode remote Kaggle GPU si configure, puis fallback local CPU.
        """
        if is_remote_mode():
            try:
                return await extract_remote(image_path)
            except Exception as e:
                logger.warning(
                    f"[OCR] Mode remote echoue ({e}), fallback vers local CPU..."
                )
        # Fallback local dans un thread (bloquant -> executor)
        import asyncio
        loop = asyncio.get_event_loop()
        return await loop.run_in_executor(None, self.extract_local, image_path)

    def extract_local(self, image_path: str) -> list[dict]:
        """OCR local CPU (fallback quand Kaggle n'est pas dispo)."""
        import time

        # Cache hit
        try:
            key = _image_hash(image_path)
            cached = _cache_get(key)
            if cached is not None:
                logger.debug(f"[OCR CACHE HIT] {image_path}")
                return cached
        except Exception as e:
            logger.warning(f"Erreur hash image: {e}")
            key = None

        # Inference locale (utilisation de imdecode pour supporter les chemins Windows avec caracteres accentues)
        t0 = time.perf_counter()
        try:
            import cv2
            import numpy as np
            # open() + np.frombuffer supporte les chemins Unicode Windows (np.fromfile peut echouer avec Errno 22)
            with open(image_path, "rb") as f:
                img_data = np.frombuffer(f.read(), dtype=np.uint8)
            img_input = cv2.imdecode(img_data, cv2.IMREAD_COLOR)
            if img_input is None:
                img_input = str(Path(image_path).resolve())
        except Exception as e:
            logger.warning(f"Erreur chargement image cv2: {e}")
            img_input = str(Path(image_path).resolve())

        # ── Pre-scale image to max 1600px (major speed gain on CPU) ─────────
        MAX_DIM = 1600
        if img_input is not None and not isinstance(img_input, str):
            h, w = img_input.shape[:2]
            if max(h, w) > MAX_DIM:
                scale = MAX_DIM / max(h, w)
                new_w, new_h = int(w * scale), int(h * scale)
                img_input = cv2.resize(img_input, (new_w, new_h), interpolation=cv2.INTER_AREA)
                logger.debug(f"[OCR] Image redimensionnee: {w}x{h} -> {new_w}x{new_h}")

        results = get_ocr_engine().predict(img_input)
        logger.info(f"[OCR LOCAL] {time.perf_counter()-t0:.2f}s - {image_path}")

        rows: list[dict] = []
        if results:
            for page in results:
                if not page:
                    continue
                if isinstance(page, dict):
                    texts = page.get("rec_texts", [])
                    scores = page.get("rec_scores", [])
                    polys = page.get("rec_polys", [])
                    for i, text in enumerate(texts):
                        rows.append({
                            "text": text,
                            "confidence": scores[i] if i < len(scores) else None,
                            "bbox": polys[i] if i < len(polys) else None,
                        })
                elif isinstance(page, list):
                    for item in page:
                        if isinstance(item, list) and len(item) == 2:
                            bbox, (text, score) = item
                            rows.append({
                                "text": text,
                                "confidence": score,
                                "bbox": bbox,
                            })

        # Mise en cache
        if key:
            _cache_put(key, rows)

        return rows

    # Backward compat: synchronous extract (uses Kaggle GPU if configured, else local CPU)
    def extract(self, image_path: str, use_cache: bool = True) -> list[dict]:
        if is_remote_mode():
            import asyncio
            try:
                # Check if there is an existing event loop
                try:
                    loop = asyncio.get_running_loop()
                except RuntimeError:
                    loop = None

                if loop and loop.is_running():
                    # Running in existing loop: run in thread
                    import concurrent.futures
                    with concurrent.futures.ThreadPoolExecutor() as pool:
                        return pool.submit(asyncio.run, self.extract_async(image_path)).result()
                else:
                    return asyncio.run(self.extract_async(image_path))
            except Exception as e:
                logger.warning(f"[OCR] Erreur mode remote sync ({e}), fallback local CPU...")
        return self.extract_local(image_path)