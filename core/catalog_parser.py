import logging
import re
from collections import Counter
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup

from . import utils

logger = logging.getLogger(__name__)

# Patterns to extract chapter numbers from titles
CHAPTER_NUM_PATTERNS = [
    re.compile(r"第\s*(\d+)\s*[章回节話話節巻卷部]"),  # 第1章, 第 2 章, 第3回, 第4卷
    re.compile(r"(?:chapter|ch|part|vol|section)\s*[#:.：]?\s*(\d+)", re.I),  # Chapter 1, Ch.2, Part 3
    re.compile(r"(\d+)\s*[\.、．\s]"),  # 1., 2、
    re.compile(r"^(\d+)$"),  # standalone number
]

# Common navigation/non-chapter title patterns to filter out
NAV_TITLES = re.compile(
    r"^(首頁|主頁|下一章|上一章|目錄|返回|首页|主页|关于|關於|联系|聯繫|"
    r"登錄|登录|注册|註冊|搜索|收藏|推薦|推荐|設置|设置|幫助|帮助|"
    r"copyright|about|privacy|contact|home|bookmark|share|"
    r"更多|more|閱讀全文|阅读全文)$", re.I
)

# Patterns for "expand all" / "show all" links on catalog pages
EXPAND_PATTERNS = re.compile(
    r"(?:展開全部|顯示全部|查看全部|打開全部|"
    r"展開所有|顯示所有|全部章節|完整目錄|"
    r"全部章節列表|所有章節|章節列表|"
    r"expand.all|show.all|view.all|load.all|"
    r"full.list|all.chapter)", re.I
)

# Patterns for "next chapter" links on chapter pages
NEXT_CHAPTER = re.compile(
    r"(?:下一章|下一節|下一頁|下章|"
    r"下一节|下一页|"
    r"next\s*(?:chapter|page)?)", re.I
)


def extract_chapter_num(title):
    """Try to extract a chapter number from a title string.

    Returns the number or None if not found.
    """
    for pattern in CHAPTER_NUM_PATTERNS:
        match = pattern.search(title)
        if match:
            try:
                return int(match.group(1))
            except ValueError:
                continue
    return None


def sort_chapters(chapters):
    """Sort chapters by extracted chapter number when possible.

    Chapters that have an identifiable number are sorted numerically.
    Chapters without a number retain their relative order at the end.
    """
    numbered = []
    unnumbered = []

    for ch in chapters:
        num = extract_chapter_num(ch["title"])
        if num is not None:
            numbered.append((num, ch))
        else:
            unnumbered.append(ch)

    numbered.sort(key=lambda x: x[0])
    sorted_chapters = [ch for _, ch in numbered] + unnumbered
    return sorted_chapters


def detect_url_pattern(chapters):
    """Auto-detect a URL regex pattern from chapter URLs.

    Tries to produce a pattern like /books/123/\\d+\\.html for numeric
    chapter IDs, or /n/cpgl5k6/[^/]+ for alphanumeric IDs.

    Robust against non-chapter links (author pages, other books, etc.)
    mixed into the catalog — chapters are grouped by URL directory and
    the largest group is used for pattern detection.

    Returns a regex pattern string, or empty string if undetectable.
    """
    if len(chapters) < 2:
        return ""

    # Use up to 100 chapters for pattern detection
    paths = []
    for ch in chapters[:100]:
        path = urlparse(ch["url"]).path.rstrip("/")
        paths.append(path)

    # Group paths by directory (everything before last /).
    # This separates real chapters from contaminants like /a/author or
    # /n/other_book that happen to be on the same catalog page.
    dir_counts = Counter()
    for p in paths:
        dirname = p.rpartition("/")[0]
        dir_counts[dirname] += 1

    best_dir, best_count = dir_counts.most_common(1)[0]
    if best_count < 2:
        return ""

    majority_paths = [p for p in paths if p.rpartition("/")[0] == best_dir]

    tokenized = [p.split("/") for p in majority_paths]
    n = len(tokenized[0])
    if not all(len(t) == n for t in tokenized):
        return _common_prefix_pattern(majority_paths)

    pattern_parts = []
    has_varying = False
    for i in range(n):
        values = [t[i] for t in tokenized]
        segment = values[0]

        # Skip empty segment from leading "/"
        if not segment and all(not v for v in values):
            pattern_parts.append("")
            continue

        if len(set(values)) == 1:
            # Same value across all chapters → literal
            pattern_parts.append(re.escape(segment))
        else:
            has_varying = True

            def strip_ext(s):
                return s.rstrip(".html").rstrip(".htm") if s else s

            stripped = [strip_ext(v) for v in values]
            if all(s and s.isdigit() for s in stripped):
                ext = ""
                for v in values:
                    base = strip_ext(v)
                    if base != v:
                        ext = re.escape(v[len(base):])
                        break
                pattern_parts.append(r"\d+" + ext)
            elif all(s and s.isalnum() for s in stripped):
                # Alphanumeric IDs (e.g. czbooks "cnj7", "cpnfgib1")
                pattern_parts.append(r"[^/]+")
            else:
                # Can't generalise — return directory prefix as a filter
                return _common_prefix_pattern(majority_paths)

    if not has_varying:
        return ""  # all segments are identical, no meaningful pattern

    return "/".join(pattern_parts)


def _common_prefix_pattern(paths):
    """Find the longest common prefix among paths for use as a regex pattern."""
    if not paths:
        return ""
    ref = list(paths[0])
    for path in paths[1:]:
        i = 0
        for a, b in zip(ref, list(path)):
            if a != b:
                break
            i += 1
        ref = ref[:i]
    prefix = "".join(ref).rstrip("/")
    if len(prefix) < 3:
        return ""
    return re.escape(prefix) + "/"


def _parse_chapter_links(soup, base_url, selector=None, url_pattern=None):
    """Extract chapter links from a parsed catalog page.

    Returns (chapters, seen_urls) tuple.
    """
    chapters = []
    seen_urls = set()
    url_regex = re.compile(url_pattern) if url_pattern else None

    if selector:
        links = soup.select(selector)
    else:
        links = soup.find_all("a")

    for a in links:
        href = a.get("href", "").strip()
        title = a.get_text(strip=True)

        if not href or not title:
            continue
        if len(title) < 2:
            continue
        if href.startswith("javascript:") or href.startswith("#"):
            continue

        full_url = urljoin(base_url, href)
        clean_url = full_url.split("#")[0]
        if clean_url in seen_urls:
            continue

        if url_regex and not url_regex.search(clean_url):
            continue

        if not selector and not url_pattern:
            if not utils.is_same_domain(clean_url, base_url):
                continue
            if NAV_TITLES.match(title):
                continue
            path = urlparse(clean_url).path.rstrip("/")
            if len(path) < 5:
                continue
            if re.search(r"/(list|category|tag|author|search)/", path, re.I):
                continue
            numeric_segments = [s for s in path.split("/") if s.rstrip(".html").isdigit()]
            if numeric_segments and len(numeric_segments) < 2:
                continue
            path_segments = [s for s in path.split("/") if s]
            if len(path_segments) < 2:
                continue

        chapters.append({"title": title, "url": clean_url})
        seen_urls.add(clean_url)

    return chapters, seen_urls


def _try_expand_catalog(soup, base_url, session=None):
    """Look for an 'expand all' link on the catalog page and follow it.

    Returns a BeautifulSoup of the expanded page, or None if not found.
    """
    for a in soup.find_all("a"):
        text = a.get_text(strip=True)
        href = a.get("href", "").strip()
        if not text or not href:
            continue
        if not EXPAND_PATTERNS.search(text):
            continue
        if href.startswith("javascript:") or href.startswith("#"):
            continue
        full_url = urljoin(base_url, href)
        # Skip if it points to the same page
        if urlparse(full_url).path.rstrip("/") == urlparse(base_url).path.rstrip("/"):
            continue
        try:
            logger.info("Found expand link: %s -> %s", text, full_url)
            html, _, _ = utils.download_page(full_url, session=session)
            return BeautifulSoup(html, "lxml")
        except Exception as e:
            logger.warning("Failed to follow expand link %s: %s", full_url, e)
            continue
    return None


def _pick_chain_start(chapters, catalog_url):
    """Pick the best starting URL for chain discovery.

    Prefers the first chapter-like URL (matching the detected pattern),
    falling back to the first numbered chapter, then the first entry.
    """
    # Try to use URL pattern to find the first real chapter
    pattern_str = detect_url_pattern(chapters)
    if pattern_str:
        pattern_re = re.compile(pattern_str)
        # Filter and sort chapters that match
        matching = [ch for ch in chapters if pattern_re.search(ch["url"])]
        if len(matching) >= 2:
            # Sort by extracted chapter number
            numbered = []
            unnumbered = []
            for ch in matching:
                num = extract_chapter_num(ch["title"])
                if num is not None:
                    numbered.append((num, ch))
                else:
                    unnumbered.append(ch)
            numbered.sort(key=lambda x: x[0])
            sorted_matching = [ch for _, ch in numbered] + unnumbered
            if sorted_matching:
                return sorted_matching[0]["url"]

    # Fallback: look for first chapter with a chapter number in title
    for ch in chapters:
        num = extract_chapter_num(ch["title"])
        if num is not None:
            return ch["url"]

    # Last resort: first sorted chapter
    sorted_ch = sort_chapters(chapters)
    return sorted_ch[0]["url"] if sorted_ch else chapters[0]["url"]


def _find_next_chapter_link(soup, current_url, book_prefix):
    """Find a 'next chapter' link on a chapter page.

    Returns the URL of the next chapter, or None.
    """
    for a in soup.find_all("a"):
        href = a.get("href", "").strip()
        text = a.get_text(strip=True)
        if not href or not text:
            continue
        if not NEXT_CHAPTER.search(text):
            continue
        if href.startswith("javascript:") or href.startswith("#") or href.startswith("mailto:"):
            continue
        full_url = urljoin(current_url, href)
        # Must point to the same book directory
        if book_prefix and book_prefix not in urlparse(full_url).path:
            continue
        # Must be a different URL
        if urlparse(full_url).path.rstrip("/") == urlparse(current_url).path.rstrip("/"):
            continue
        return full_url
    return None


def _follow_chapter_chain(start_url, session=None, max_chapters=500):
    """Discover chapters by following 'next chapter' links.

    Starts from start_url, follows the chain of 'next chapter' links
    until the last chapter or max_chapters is reached.

    Returns a list of dicts: [{"title": str, "url": str}, ...]
    """
    from urllib.parse import urlparse
    import time
    import requests

    if session is None:
        session = utils.create_session()

    parsed_base = urlparse(start_url)
    session.headers["Referer"] = f"{parsed_base.scheme}://{parsed_base.netloc}/"

    path = parsed_base.path
    book_prefix = path.rpartition("/")[0] + "/"

    chapters = []
    seen_urls = set()
    current_url = start_url
    chain_index = 0

    for _ in range(max_chapters):
        if not current_url:
            break
        # Strip query string to avoid divergent URLs (czbooks uses ?chapterNumber=X)
        parsed = urlparse(current_url)
        clean_url = f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
        if clean_url in seen_urls:
            break
        seen_urls.add(clean_url)

        try:
            # Brief throttle between requests to avoid Cloudflare rate limiting
            if chain_index > 0:
                time.sleep(1.5)
            resp = session.get(clean_url, timeout=utils.DEFAULT_TIMEOUT)
            resp.raise_for_status()
            resp.encoding = "utf-8"
            html = resp.text
            session.headers["Referer"] = clean_url
        except Exception as e:
            logger.warning("Chain: failed to fetch %s: %s", clean_url, e)
            break

        chapters.append({"title": f"第{chain_index}章", "url": clean_url})
        chain_index += 1

        soup = BeautifulSoup(html, "lxml")
        current_url = _find_next_chapter_link(soup, clean_url, book_prefix)

    logger.info("Chain discovery: found %d chapters starting from %s", len(chapters), start_url)
    return chapters


def parse_catalog(url, selector=None, session=None, auto_sort=True, url_pattern=None,
                   try_expand=True, follow_chain=False):
    """Parse a catalog/TOC page and extract chapter links.

    Args:
        url: The catalog page URL.
        selector: Optional CSS selector for chapter links (e.g. 'ul.chapter-list a').
        session: Optional requests session.
        auto_sort: Whether to auto-sort chapters by number.
        url_pattern: Optional regex pattern to filter chapter URLs.
        try_expand: Whether to look for and follow "expand all" links.
        follow_chain: Whether to discover more chapters by following
                      "next chapter" links from the first chapter found.

    Returns:
        List of dicts: [{"title": str, "url": str}, ...]
    """
    logger.info("Parsing catalog: %s", url)
    html, _, _ = utils.download_page(url, session=session)
    soup = BeautifulSoup(html, "lxml")

    chapters, seen_urls = _parse_chapter_links(soup, url, selector=selector, url_pattern=url_pattern)

    # Try to find and follow "expand all" link for more chapters (heuristic mode only)
    if try_expand and not selector:
        expanded_soup = _try_expand_catalog(soup, url, session=session)
        if expanded_soup:
            extra_chapters, extra_seen = _parse_chapter_links(
                expanded_soup, url, selector=selector, url_pattern=url_pattern
            )
            added = 0
            for ch in extra_chapters:
                if ch["url"] not in seen_urls:
                    chapters.append(ch)
                    seen_urls.add(ch["url"])
                    added += 1
            if added:
                logger.info("Expand added %d more chapters", added)

    # Follow "next chapter" chain for more chapters (e.g. paginated catalogs)
    if follow_chain and chapters:
        # Build lookup maps keyed by path-only (ignore query strings)
        def _url_path(u):
            return urlparse(u).path
        catalog_titles = {_url_path(ch["url"]): ch["title"] for ch in chapters}
        seen_urls_paths = {_url_path(u) for u in seen_urls}

        start_url = _pick_chain_start(chapters, url)
        chain_chapters = _follow_chapter_chain(start_url, session=session)
        added = 0
        for ch in chain_chapters:
            p = _url_path(ch["url"])
            if p not in seen_urls_paths:
                if p in catalog_titles:
                    ch["title"] = catalog_titles[p]
                chapters.append(ch)
                seen_urls.add(ch["url"])
                seen_urls_paths.add(p)
                added += 1
        if added:
            logger.info("Chain discovery added %d more chapters", added)

    if auto_sort:
        chapters = sort_chapters(chapters)

    logger.info("Found %d chapters", len(chapters))
    return chapters
