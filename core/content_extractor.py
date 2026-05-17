"""Content extraction using readability-lxml with fallback strategies."""
import logging

from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

# HTML tags to preserve during cleaning
KEEP_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6",
    "strong", "b", "em", "i", "u", "br", "hr",
    "ul", "ol", "li", "blockquote", "pre", "code",
    "img", "a", "span", "div", "table", "tr", "td", "th", "thead", "tbody",
    "sub", "sup", "del", "ins",
}

REMOVE_TAGS = {"script", "style", "noscript", "iframe", "nav", "footer", "aside",
               "form", "input", "button", "select", "textarea", "svg", "canvas"}

JUNK_PATTERNS = __import__("re").compile(
    r"comment|sidebar|advert|footer|header|nav|menu|toolbar|breadcrumb"
    r"|related|recommend|share|social|top|bottom|banner|copyright", __import__("re").I
)


def extract_with_readability(html, url):
    """Extract main content using readability-lxml.

    Returns clean HTML string, or None if extraction is too short or fails.
    """
    try:
        from readability import Document
        doc = Document(html, url=url)
        summary = doc.summary()
        if not summary:
            return None
        text_len = len(BeautifulSoup(summary, "lxml").get_text(strip=True))
        if text_len < 100:
            logger.debug("Readability result too short (%d chars), skipping", text_len)
            return None
        return clean_html(summary)
    except Exception as e:
        logger.warning("Readability extraction failed: %s", e)
        return None


def extract_with_fallback(html, url, selector=None):
    """Extract content using readability first, then fallback strategies.

    Strategy order:
    1. readability-lxml
    2. CSS selector (if provided)
    3. Common content containers (article, #content, .content, etc.)
    4. Largest text block on page

    Returns clean HTML string.
    """
    soup = BeautifulSoup(html, "lxml")

    # Strategy 1: Readability
    result = extract_with_readability(html, url)
    if result:
        logger.debug("Readability extraction succeeded")
        return result

    # Strategy 2: CSS selector
    if selector:
        try:
            elem = soup.select_one(selector)
            if elem:
                text_len = len(elem.get_text(strip=True))
                if text_len > 100:
                    return clean_html(str(elem))
        except Exception as e:
            logger.warning("Selector %s failed: %s", selector, e)

    # Strategy 3: Common containers
    containers = [
        "article", "#content", ".content", ".post-content",
        ".article-content", ".chapter-content", ".entry-content",
        "#chaptercontent", ".chapter", ".read-content",
        "#main-content", ".main-body", ".story-content",
    ]
    for sel in containers:
        try:
            elem = soup.select_one(sel)
            if elem and len(elem.get_text(strip=True)) > 100:
                return clean_html(str(elem))
        except Exception:
            continue

    # Strategy 4: Largest content-like element
    candidates = soup.find_all(["article", "div", "section", "main"])
    best, best_len = None, 0
    for el in candidates:
        el_class = " ".join(el.get("class", []))
        el_id = el.get("id", "")
        if JUNK_PATTERNS.search(el_class) or JUNK_PATTERNS.search(el_id):
            continue
        text_len = len(el.get_text(strip=True))
        if text_len > best_len:
            best_len = text_len
            best = el

    if best and best_len > 100:
        return clean_html(str(best))

    # Last resort: return body (may still contain junk)
    body = soup.body or soup
    text_len = len(body.get_text(strip=True))
    if text_len > 100:
        return clean_html(str(body))

    return body.get_text(strip=True) if body else ""


def clean_html(html_snippet):
    """Clean HTML: remove junk tags, strip presentation attributes."""
    soup = BeautifulSoup(html_snippet, "lxml")

    # Remove unwanted tags
    for tag in soup.find_all(REMOVE_TAGS):
        tag.decompose()

    # Remove elements with junk class/id patterns
    for el in soup.find_all(class_=JUNK_PATTERNS):
        el.decompose()
    for el in soup.find_all(id=JUNK_PATTERNS):
        el.decompose()

    # Unwrap non-allowed tags (keep text)
    for tag in soup.find_all():
        if tag.name not in KEEP_TAGS:
            tag.unwrap()

    # Strip presentation attributes
    REMOVE_ATTRS = {"style", "class", "id", "width", "height", "align",
                    "valign", "bgcolor", "color", "cellpadding", "cellspacing", "border"}
    for tag in soup.find_all():
        for attr in REMOVE_ATTRS:
            tag.attrs.pop(attr, None)

    return str(soup)
