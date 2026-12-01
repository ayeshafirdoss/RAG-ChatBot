"""Fetch public website text for a bot's knowledge index."""
from __future__ import annotations

import ipaddress
import logging
import socket
from typing import Dict, List, Set
from urllib.parse import urljoin, urlparse, urlunparse
from urllib.robotparser import RobotFileParser

import httpx
from bs4 import BeautifulSoup

logger = logging.getLogger(__name__)

_MAX_PAGES = 12
_MAX_PAGE_CHARS = 20000
_USER_AGENT = "LivekitVoicebotKnowledge/1.0"
_SKIP_SUFFIXES = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg",
    ".css", ".js", ".zip", ".mp4", ".mp3", ".xml", ".json",
)
_SKIP_PARTS = {"login", "signin", "sign-in", "cart", "checkout", "account", "wp-admin", "wp-login.php"}
_PRIORITY_PARTS = (
    "location", "locations", "branch", "branches", "contact", "faq", "faqs",
    "partner", "partners", "about", "blog", "blogs", "guide", "lease",
)


class WebsiteFetchError(ValueError):
    pass


def normalize_website_url(url: str) -> str:
    raw = (url or "").strip()
    parsed = urlparse(raw)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise WebsiteFetchError("Enter a full website URL starting with http:// or https://")
    if not _is_public_host(parsed.hostname):
        raise WebsiteFetchError("That address cannot be indexed")
    path = parsed.path or "/"
    return urlunparse((parsed.scheme.lower(), parsed.netloc.lower(), path, "", parsed.query, ""))


def crawl_website(url: str) -> Dict:
    """Read the page and a few same-site pages. Returns the text saved for RAG."""
    start = normalize_website_url(url)
    timeout = httpx.Timeout(10.0, connect=5.0)
    headers = {"User-Agent": _USER_AGENT, "Accept": "text/html,application/xhtml+xml"}
    pages: List[Dict[str, str]] = []
    seen: Set[str] = set()
    warning = ""

    with httpx.Client(timeout=timeout, headers=headers, follow_redirects=False) as client:
        final_url, html = _fetch_html(client, start)
        host = urlparse(final_url).netloc
        robots = _load_robots(client, final_url)
        title, text = _extract_main_text(html)
        if text:
            pages.append({"url": final_url, "title": title, "text": text})
        seen.add(_url_key(final_url))

        candidates = _sitemap_urls(client, final_url, host, robots)
        candidates.extend(_page_links(html, final_url, host, robots))
        candidates = _prioritize_urls(candidates)
        for candidate in candidates:
            if len(pages) >= _MAX_PAGES:
                break
            key = _url_key(candidate)
            if key in seen:
                continue
            seen.add(key)
            try:
                page_url, page_html = _fetch_html(client, candidate)
            except WebsiteFetchError:
                continue
            if urlparse(page_url).netloc != host:
                continue
            page_title, page_text = _extract_main_text(page_html)
            if page_text:
                pages.append({"url": page_url, "title": page_title, "text": page_text})

    if not pages:
        raise WebsiteFetchError("No readable text was found on that website")

    combined = len(" ".join(page["text"] for page in pages))
    if combined < 200:
        warning = "Very little text was found. The site may fill in after JavaScript runs."

    blocks = []
    for page in pages:
        blocks.append(f"Source: {page['url']}\nTitle: {page['title']}\n\n{page['text']}")
    return {
        "url": pages[0]["url"],
        "text": "\n\n----\n\n".join(blocks),
        "page_count": len(pages),
        "warning": warning,
    }


def _fetch_html(client: httpx.Client, url: str, hops: int = 0) -> tuple[str, str]:
    if hops > 3:
        raise WebsiteFetchError("Too many redirects")
    current = normalize_website_url(url)
    try:
        response = client.get(current)
    except httpx.HTTPError as exc:
        raise WebsiteFetchError("Could not open that website") from exc
    if response.status_code in {301, 302, 303, 307, 308}:
        location = response.headers.get("location") or ""
        if not location:
            raise WebsiteFetchError("Could not open that website")
        return _fetch_html(client, urljoin(current, location), hops + 1)
    if response.status_code >= 400:
        raise WebsiteFetchError(f"Website returned {response.status_code}")
    content_type = (response.headers.get("content-type") or "").lower()
    if content_type and "html" not in content_type and "text/plain" not in content_type:
        raise WebsiteFetchError("That URL is not an HTML page")
    return str(response.url), response.text or ""


def _extract_main_text(html: str) -> tuple[str, str]:
    soup = BeautifulSoup(html or "", "lxml")
    # Keep footer text: branch addresses, phones, and partners often live there.
    footer_blocks: List[str] = []
    for footer in soup.find_all("footer"):
        footer_blocks.append(_collect_text_lines(footer))
    for tag in soup(["script", "style", "noscript", "nav", "header", "form", "iframe", "svg"]):
        tag.decompose()
    title = soup.title.get_text(" ", strip=True) if soup.title else ""
    root = soup.find("main") or soup.find("article") or soup.body
    if root is None and not footer_blocks:
        return title, ""
    lines: List[str] = []
    seen: Set[str] = set()
    if root is not None:
        for text in _collect_text_lines(root).split("\n"):
            if text and text not in seen:
                seen.add(text)
                lines.append(text)
        for image in root.find_all("img"):
            alt = " ".join(str(image.get("alt") or "").split())
            if len(alt) >= 2 and alt not in seen:
                seen.add(alt)
                lines.append(alt)
    for footer_text in footer_blocks:
        if not footer_text:
            continue
        lines.append("Locations and contact")
        for text in footer_text.split("\n"):
            if text and text not in seen:
                seen.add(text)
                lines.append(text)
    body = "\n".join(lines).strip()
    if len(body) > _MAX_PAGE_CHARS:
        body = body[:_MAX_PAGE_CHARS]
    return title, body


def _collect_text_lines(root) -> str:
    lines: List[str] = []
    seen: Set[str] = set()
    for element in root.find_all(["h1", "h2", "h3", "h4", "p", "li", "td", "th", "address", "span", "div"]):
        # Prefer leaf-ish blocks; skip huge nested containers with no direct text.
        direct = element.find(string=True, recursive=False)
        if not direct and element.name in {"div", "span"}:
            continue
        text = " ".join(element.get_text(" ", strip=True).split())
        if len(text) < 2 or len(text) > 500 or text in seen:
            continue
        seen.add(text)
        lines.append(text)
    return "\n".join(lines)


def _prioritize_urls(urls: List[str]) -> List[str]:
    def score(url: str) -> tuple:
        path = (urlparse(url).path or "/").lower()
        parts = {part for part in path.split("/") if part}
        priority = 0 if parts & set(_PRIORITY_PARTS) else 1
        return (priority, len(path), url)

    ordered: List[str] = []
    seen: Set[str] = set()
    for url in sorted(urls, key=score):
        key = _url_key(url)
        if key in seen:
            continue
        seen.add(key)
        ordered.append(url)
    return ordered


def _page_links(html: str, page_url: str, host: str, robots: RobotFileParser) -> List[str]:
    soup = BeautifulSoup(html or "", "lxml")
    links: List[str] = []
    for anchor in soup.find_all("a", href=True):
        href = urljoin(page_url, anchor["href"])
        if _allowed_link(href, host, robots):
            links.append(normalize_website_url(href))
    return links


def _sitemap_urls(client: httpx.Client, page_url: str, host: str, robots: RobotFileParser) -> List[str]:
    origin = f"{urlparse(page_url).scheme}://{host}"
    try:
        response = client.get(f"{origin}/sitemap.xml")
    except httpx.HTTPError:
        return []
    if response.status_code >= 400:
        return []
    soup = BeautifulSoup(response.text or "", "xml")
    urls: List[str] = []
    for loc in soup.find_all("loc"):
        href = (loc.get_text() or "").strip()
        if href and _allowed_link(href, host, robots):
            urls.append(normalize_website_url(href))
        if len(urls) >= 30:
            break
    return urls


def _load_robots(client: httpx.Client, page_url: str) -> RobotFileParser:
    parser = RobotFileParser()
    origin = f"{urlparse(page_url).scheme}://{urlparse(page_url).netloc}"
    parser.set_url(f"{origin}/robots.txt")
    try:
        response = client.get(f"{origin}/robots.txt")
        if response.status_code < 400 and response.text:
            parser.parse(response.text.splitlines())
            return parser
    except httpx.HTTPError:
        logger.info("robots.txt not readable for %s", origin)
    parser.parse([])
    return parser


def _allowed_link(url: str, host: str, robots: RobotFileParser) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or parsed.netloc.lower() != host:
        return False
    path = (parsed.path or "/").lower()
    if any(path.endswith(suffix) for suffix in _SKIP_SUFFIXES):
        return False
    parts = {part for part in path.split("/") if part}
    if parts & _SKIP_PARTS:
        return False
    try:
        if not robots.can_fetch(_USER_AGENT, url):
            return False
    except Exception:
        return True
    return True


def _url_key(url: str) -> str:
    parsed = urlparse(url)
    return f"{parsed.netloc}{parsed.path.rstrip('/') or '/'}?{parsed.query}"


def _is_public_host(hostname: str) -> bool:
    host = (hostname or "").strip("[]").lower()
    if host in {"localhost", "metadata.google.internal"} or host.endswith(".local"):
        return False
    try:
        addresses = socket.getaddrinfo(host, None)
    except socket.gaierror:
        return False
    seen = False
    for info in addresses:
        seen = True
        ip = ipaddress.ip_address(info[4][0])
        if (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_reserved
            or ip.is_multicast
            or ip.is_unspecified
        ):
            return False
    return seen
