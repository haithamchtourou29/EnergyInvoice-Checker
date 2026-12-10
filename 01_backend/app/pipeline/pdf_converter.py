# File: backend/app/pipeline/pdf_converter.py
"""
Module de conversion PDF → Image haute fidélité.

Utilise pdf2image (wrapper Python autour de Poppler) pour rendre chaque page
d'un PDF en image matricielle à 300 DPI, prête pour l'analyse OCR/VLM.

Fonctionnement :
  PDF (vectoriel) ──► Poppler pdftoppm ──► PIL.Image (300 DPI) ──► bytes PNG

Prérequis :
  - pip install pdf2image
  - Poppler installé sur le système :
      Windows : https://github.com/oschwartz10612/poppler-windows/releases
      Linux   : sudo apt-get install poppler-utils
      macOS   : brew install poppler

Configuration (optionnel, via .env) :
  POPPLER_PATH=C:/poppler/Library/bin   (Windows uniquement si non dans PATH)
  PDF_DPI=300                           (résolution de rendu, défaut 300)
  PDF_MAX_PAGES=1                       (nombre max de pages à traiter, défaut 1)
"""

import io
import logging
import os
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

# ── Constantes configurables via .env ─────────────────────────────────────────
_DPI: int = int(os.getenv("PDF_DPI", "300"))
_MAX_PAGES: int = int(os.getenv("PDF_MAX_PAGES", "1"))
_POPPLER_PATH: Optional[str] = os.getenv("POPPLER_PATH", None) or None


class PDFConversionError(RuntimeError):
    """Levée quand la conversion PDF → image échoue."""


def is_pdf(path_or_bytes) -> bool:
    """Détecte si un fichier ou des bytes représentent un PDF.

    Args:
        path_or_bytes: chemin (str | Path) ou bytes bruts du fichier.

    Returns:
        True si c'est un PDF (magic bytes %PDF).
    """
    if isinstance(path_or_bytes, (str, Path)):
        p = Path(path_or_bytes)
        if p.suffix.lower() == ".pdf":
            return True
        try:
            with open(p, "rb") as f:
                header = f.read(4)
            return header == b"%PDF"
        except OSError:
            return False
    if isinstance(path_or_bytes, (bytes, bytearray)):
        return path_or_bytes[:4] == b"%PDF"
    return False


def _render_with_pypdfium2(pdf_source, dpi: int, start_idx: int, end_idx: int) -> list:
    """Rendu PDF -> PIL.Image via pypdfium2 (fallback si Poppler absent)."""
    import pypdfium2 as pdfium

    src = str(pdf_source) if isinstance(pdf_source, Path) else pdf_source
    doc = pdfium.PdfDocument(src)
    try:
        scale = dpi / 72.0
        pages = []
        for idx in range(start_idx, min(end_idx, len(doc))):
            # .copy() détache l'image du buffer pdfium avant la fermeture du document
            pages.append(doc[idx].render(scale=scale).to_pil().copy())
        return pages
    finally:
        doc.close()


def convert_pdf_to_image_bytes(
    pdf_source,
    dpi: int = _DPI,
    page_index: int = 0,
    fmt: str = "PNG",
) -> bytes:
    """Convertit une page PDF en image PNG haute fidélité.

    Tente Poppler via pdf2image, avec repli automatique sur pypdfium2
    si Poppler n'est pas installé sur le système.
    """
    first_page = page_index + 1   # pdf2image utilise 1-based
    last_page  = page_index + 1
    pages = None

    try:
        from pdf2image import convert_from_bytes, convert_from_path
        convert_kwargs = dict(
            dpi=dpi,
            first_page=first_page,
            last_page=last_page,
            fmt="ppm",
            thread_count=1,
        )
        if _POPPLER_PATH:
            convert_kwargs["poppler_path"] = _POPPLER_PATH

        if isinstance(pdf_source, (str, Path)):
            pages = convert_from_path(str(pdf_source), **convert_kwargs)
        else:
            pages = convert_from_bytes(pdf_source, **convert_kwargs)
    except Exception as poppler_exc:
        logger.info(
            f"[PDF-CONVERTER] Poppler indisponible ({poppler_exc}); "
            "utilisation de pypdfium2 en repli."
        )
        try:
            pages = _render_with_pypdfium2(pdf_source, dpi, page_index, page_index + 1)
        except Exception as exc:
            raise PDFConversionError(
                f"La conversion PDF a échoué (page {first_page}, {dpi} DPI) "
                f"avec Poppler et pypdfium2.\nDétail : {exc}"
            ) from exc

    if not pages:
        raise PDFConversionError(
            f"Aucune page rendue pour la page {first_page}. "
            "Le PDF est peut-être vide ou corrompu."
        )

    pil_image = pages[0]

    buf = io.BytesIO()
    pil_image.save(buf, format=fmt)
    image_bytes = buf.getvalue()

    logger.info(
        f"[PDF-CONVERTER] Page {first_page} convertie : {len(image_bytes)} octets "
        f"({pil_image.width}x{pil_image.height} px, {dpi} DPI, format={fmt})."
    )
    return image_bytes


def convert_pdf_all_pages(
    pdf_source,
    dpi: int = _DPI,
    max_pages: int = _MAX_PAGES,
    fmt: str = "PNG",
) -> list:
    """Convertit toutes les pages (jusqu'à max_pages) d'un PDF en liste d'images.

    Args:
        pdf_source : chemin ou bytes du PDF.
        dpi        : résolution de rendu (défaut 300 DPI).
        max_pages  : nombre maximum de pages à convertir (défaut 1).
        fmt        : format de sortie ('PNG' | 'JPEG').

    Returns:
        Liste de bytes (une entrée par page rendue).

    Raises:
        PDFConversionError : si la conversion échoue.
    """
    try:
        from pdf2image import convert_from_bytes, convert_from_path
    except ImportError as exc:
        raise PDFConversionError(
            "Le module 'pdf2image' n'est pas installé. "
            "Exécutez : pip install pdf2image"
        ) from exc

    convert_kwargs = dict(
        dpi=dpi,
        first_page=1,
        last_page=max_pages,
        fmt="ppm",
        thread_count=1,
    )
    if _POPPLER_PATH:
        convert_kwargs["poppler_path"] = _POPPLER_PATH

    try:
        if isinstance(pdf_source, (str, Path)):
            pages = convert_from_path(str(pdf_source), **convert_kwargs)
        else:
            pages = convert_from_bytes(pdf_source, **convert_kwargs)
    except Exception as exc:
        raise PDFConversionError(
            f"Échec de la conversion multi-pages : {exc}"
        ) from exc

    result = []
    for i, pil_img in enumerate(pages):
        buf = io.BytesIO()
        pil_img.save(buf, format=fmt)
        result.append(buf.getvalue())
        logger.info(
            f"[PDF-CONVERTER] Page {i + 1}/{len(pages)} -> "
            f"{pil_img.width}x{pil_img.height} px"
        )

    return result


def resolve_image(
    file_path: str,
    file_bytes: bytes,
    dpi: int = _DPI,
) -> tuple:
    """Point d'entrée universel : retourne (image_bytes, format_hint).

    Si le fichier est un PDF, effectue la conversion via Poppler (première page).
    Sinon, retourne les bytes d'image tels quels.

    Args:
        file_path  : chemin du fichier sur disque.
        file_bytes : contenu brut du fichier.
        dpi        : DPI de rendu pour les PDFs.

    Returns:
        Tuple (image_bytes: bytes, hint: str)  ou hint vaut 'pdf' ou 'image'.
    """
    if is_pdf(file_path) or is_pdf(file_bytes):
        logger.info(
            f"[PDF-CONVERTER] Fichier PDF detecte ('{Path(file_path).name}'). "
            "Demarrage du rendu vectoriel -> matriciel via Poppler/pdf2image."
        )
        image_bytes = convert_pdf_to_image_bytes(file_bytes, dpi=dpi)
        return image_bytes, "pdf"

    return file_bytes, "image"
