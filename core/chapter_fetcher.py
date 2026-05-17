"""Fetch and extract content from chapter URLs."""
import logging
import os
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from . import utils
from . import content_extractor

logger = logging.getLogger(__name__)


def extract_title(soup, fallback_title=None):
    """Extract title from a chapter page.

    Priority: <title> tag > <h1> in content area > fallback_title.
    """
    title_tag = soup.find("title")
    if title_tag:
        title_text = title_tag.get_text(strip=True)
        if title_text and len(title_text) > 4:
            return _clean_title(title_text)

    h1 = soup.find("h1")
    if h1:
        h1_text = h1.get_text(strip=True)
        if h1_text and len(h1_text) > 4:
            return _clean_title(h1_text)

    return fallback_title or "Untitled"


def _clean_title(raw_title):
    """Clean a raw extracted title by stripping site suffixes."""
    if not raw_title:
        return raw_title
    title = raw_title.strip()
    separators = [" - ", " — ", " | ", " _ ", " / ", " \\ ", " – ", "—"]
    parts = [title]
    for sep in separators:
        if sep in title:
            parts = [p.strip() for p in title.split(sep)]
            break
    if len(parts) > 1:
        chapter_parts = [p for p in parts if __import__("re").search(r"[第章卷\d]", p)]
        if chapter_parts:
            return chapter_parts[0]
        non_short = [p for p in parts if len(p) > 4]
        return non_short[0] if non_short else parts[0]
    return title


def _pick_best_title(extracted_title, fallback_title):
    """Pick the best title between extracted and fallback."""
    if not fallback_title:
        return extracted_title
    if not extracted_title:
        return fallback_title
    if fallback_title in extracted_title:
        return fallback_title
    if len(extracted_title) > len(fallback_title) * 2:
        import re
        chapter_nums = re.findall(r"[第章卷\d]+", extracted_title)
        fallback_nums = re.findall(r"[第章卷\d]+", fallback_title)
        if chapter_nums and fallback_nums and chapter_nums == fallback_nums:
            return fallback_title
    return extracted_title


def download_images(elem, page_url, image_dir):
    """Download images referenced in the HTML and update src attributes.

    Returns list of dicts: [{local_path, media_type, file_name, original_url}, ...]
    """
    session = utils.create_session(retries=2)
    images_meta = []

    for i, img in enumerate(elem.find_all("img")):
        src = img.get("src") or img.get("data-src")
        if not src:
            continue

        full_src = urljoin(page_url, src)
        try:
            resp = session.get(full_src, timeout=10)
            resp.raise_for_status()

            ext = os.path.splitext(full_src.split("?")[0])[1] or ".jpg"
            local_name = f"img_{i}{ext}"
            local_path = os.path.join(image_dir, local_name)
            with open(local_path, "wb") as f:
                f.write(resp.content)

            content_type = resp.headers.get("Content-Type", "image/jpeg")
            img["src"] = f"../images/{local_name}"
            images_meta.append({
                "local_path": local_path,
                "media_type": content_type,
                "file_name": local_name,
                "original_url": full_src,
            })
        except Exception as e:
            logger.warning("Failed to download image %s: %s", full_src, e)

    return images_meta


def fetch_chapter(url, selector=None, fallback_title=None, image_dir=None):
    """Fetch and extract content from a single chapter URL.

    Returns:
        dict with keys: title, body_html, images, raw_html
    """
    logger.info("Fetching chapter: %s", url)
    html, _, _ = utils.download_page(url)
    soup = BeautifulSoup(html, "lxml")

    # Use content_extractor for body
    body_html = content_extractor.extract_with_fallback(html, url, selector=selector)

    # Extract title
    extracted_title = extract_title(soup, fallback_title)
    title = _pick_best_title(extracted_title, fallback_title)

    # Download images if image_dir is provided
    images_meta = []
    if image_dir:
        body_soup = BeautifulSoup(body_html, "lxml")
        if body_soup.find("img"):
            images_meta = download_images(body_soup, url, image_dir)
            body_html = str(body_soup)

    return {
        "title": title,
        "body_html": body_html,
        "images": images_meta,
        "raw_html": html,
    }
