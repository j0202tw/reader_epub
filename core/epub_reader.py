"""Read and parse existing EPUB files for import."""
import logging
import os
import re
import shutil
import tempfile

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)


def read_epub(file_path):
    """Parse an EPUB file and extract metadata and chapters.

    Returns:
        dict with keys: title, author, cover_data, cover_media_type, chapters
        chapters is a list of dicts: {title, body_html, sort_order}
    """
    import ebooklib
    from ebooklib import epub

    book = epub.open_epub(file_path)

    # Metadata
    title = _get_metadata(book, "title") or os.path.splitext(os.path.basename(file_path))[0]
    author = _get_metadata(book, "creator") or ""

    # Cover image
    cover_data, cover_media_type = _extract_cover(book)

    # Chapters (spine order)
    chapters = []
    for item in book.get_items():
        if item.get_type() == ebooklib.ITEM_DOCUMENT:
            try:
                content = item.get_content()
                if isinstance(content, bytes):
                    content = content.decode("utf-8", errors="replace")

                soup = BeautifulSoup(content, "lxml")
                body = soup.find("body")
                if body is None:
                    continue

                # Get title from the document
                doc_title = item.get_name()
                h1 = soup.find("h1")
                h1_text = h1.get_text(strip=True) if h1 else ""

                # Extract body inner HTML
                body_html = "".join(str(child) for child in body.children if child.name)

                # Skip empty or very short documents
                text_len = len(body.get_text(strip=True))
                if text_len < 20:
                    continue

                chapters.append({
                    "title": h1_text or doc_title,
                    "body_html": body_html,
                    "sort_order": len(chapters),
                })
            except Exception as e:
                logger.warning("Failed to parse document %s: %s", item.get_name(), e)
                continue

    return {
        "title": title,
        "author": author,
        "cover_data": cover_data,
        "cover_media_type": cover_media_type,
        "chapters": chapters,
    }


def _get_metadata(book, name):
    """Get metadata value from EPUB book."""
    try:
        ref = book.get_metadata("DC", name)
        if ref and ref[0]:
            return str(ref[0][0])
    except Exception:
        pass
    return None


def _extract_cover(book):
    """Extract cover image from EPUB book."""
    from ebooklib import epub

    # Try by item ID
    for item_id in ("cover", "cover-image", "coverImage"):
        try:
            item = book.get_item_with_id(item_id)
            if item and item.get_type() == epub.ITEM_IMAGE:
                return item.get_content(), item.get_media_type()
        except Exception:
            continue

    # Try by media type
    for item in book.get_items():
        if item.get_type() == epub.ITEM_IMAGE:
            name = item.get_name().lower()
            if "cover" in name:
                return item.get_content(), item.get_media_type()

    return None, None


def normalize_title(title):
    """Normalize a title for comparison: remove punctuation, spaces, lowercase."""
    if not title:
        return ""
    text = re.sub(r"[^\w一-鿿]", "", title)
    return text.lower().strip()


def find_missing_chapters(existing_chapters, catalog_chapters, threshold=0.85):
    """Compare existing chapter titles with catalog to find missing chapters.

    Args:
        existing_chapters: list of dicts from DB (must have 'edited_title' or 'orig_title')
        catalog_chapters: list of dicts from parse_catalog() (must have 'title')
        threshold: fuzzy match threshold (0.0-1.0)

    Returns:
        list of catalog chapters that appear to be missing
    """
    from difflib import SequenceMatcher

    existing_norm = set()
    for ch in existing_chapters:
        title = ch.get("edited_title") or ch.get("orig_title") or ""
        norm = normalize_title(title)
        if norm:
            existing_norm.add(norm)

    missing = []
    for ch in catalog_chapters:
        catalog_norm = normalize_title(ch["title"])
        if not catalog_norm:
            continue

        # Exact match
        if catalog_norm in existing_norm:
            continue

        # Fuzzy match
        is_duplicate = False
        for existing in existing_norm:
            if len(catalog_norm) > 5 and len(existing) > 5:
                ratio = SequenceMatcher(None, catalog_norm, existing).ratio()
                if ratio >= threshold:
                    is_duplicate = True
                    break

        if not is_duplicate:
            missing.append(ch)

    return missing
