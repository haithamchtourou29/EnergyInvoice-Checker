# File: backend/app/pipeline/ocr/remote_ocr_client.py
"""
Client HTTP asynchrone vers le microservice OCR Kaggle (2xT4 GPU).
Envoie l'image en multipart, recoit les rows OCR en JSON.
"""
import os
import logging
from pathlib import Path
import httpx

logger = logging.getLogger(__name__)

# Timeout: connect court (2s) pour basculer rapidement sur le fallback local si ngrok est mort
_TIMEOUT = httpx.Timeout(connect=2.0, read=40.0, write=5.0, pool=5.0)
_MAX_RETRIES = 2


async def remote_ocr_extract(image_path: str) -> list[dict]:
    """
    Envoie l'image au microservice OCR Kaggle et retourne les rows.

    Returns:
        list[dict] avec {"text": str, "confidence": float, "bbox": list}
    Raises:
        RuntimeError si le service est injoignable apres retries.
    """
    url = os.getenv("KAGGLE_OCR_URL", "").strip()
    if not url:
        raise RuntimeError(
            "KAGGLE_OCR_URL non defini dans .env. "
            "Demarrez le notebook Kaggle et copiez l'URL ngrok."
        )

    # Si l'utilisateur n'a mis que la racine ngrok, ajouter /ocr
    if not url.endswith("/ocr"):
        url = url.rstrip("/") + "/ocr"

    last_error = None
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
                with Path(image_path).open("rb") as f:
                    filename = Path(image_path).name
                    files = {"file": (filename, f, "image/jpeg")}
                    logger.info(
                        f"[OCR REMOTE] Envoi vers Kaggle (tentative {attempt}) -> {url}..."
                    )
                    response = await client.post(url, files=files)

                response.raise_for_status()
                data = response.json()
                rows = data.get("rows", [])
                logger.info(
                    f"[OCR REMOTE] {len(rows)} lignes detectees"
                )
                return rows

        except httpx.TimeoutException as e:
            last_error = e
            logger.warning(
                f"[OCR REMOTE] Timeout tentative {attempt}/{_MAX_RETRIES}: {e}"
            )
        except httpx.HTTPStatusError as e:
            last_error = e
            logger.error(
                f"[OCR REMOTE] HTTP {e.response.status_code}: {e.response.text}"
            )
            # Ne pas retry sur 4xx (erreur client)
            if 400 <= e.response.status_code < 500:
                break
        except httpx.ConnectError as e:
            last_error = e
            logger.warning(
                f"[OCR REMOTE] Connexion impossible tentative {attempt}/{_MAX_RETRIES}: {e}"
            )
        except Exception as e:
            last_error = e
            logger.error(f"[OCR REMOTE] Erreur inattendue: {e}")
            break

    raise RuntimeError(
        f"OCR Kaggle injoignable apres {_MAX_RETRIES} tentatives. "
        f"Derniere erreur: {last_error}"
    )
