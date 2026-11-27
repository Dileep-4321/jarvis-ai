"""JARVIS AI Browser Assistant - Web search, website opening, page extraction, and AI summarization"""
import asyncio
import html
import re
import urllib.parse
import webbrowser
from dataclasses import dataclass
from typing import Optional

import httpx

from app.core.config import get_settings
from app.core.command_router import CommandResult
from app.utils.logger import get_logger
from app.utils.error_handler import handle_async_errors

logger = get_logger(__name__)

_TAG_RE = re.compile(r"<(script|style|noscript)[^>]*>[\s\S]*?</\1>", re.IGNORECASE)
_ALL_TAGS_RE = re.compile(r"<[^>]+>")
_DDG_RESULT_RE = re.compile(
    r'<a[^>]+class="result__a"[^>]+href="([^"]+)"[^>]*>([\s\S]*?)</a>[\s\S]*?'
    r'(?:<a[^>]+class="result__snippet"[^>]*>([\s\S]*?)</a>|<div[^>]+class="result__snippet"[^>]*>([\s\S]*?)</div>)',
    re.IGNORECASE,
)


def _strip_html(raw_html: str) -> str:
    cleaned = _TAG_RE.sub(" ", raw_html)
    cleaned = _ALL_TAGS_RE.sub(" ", cleaned)
    cleaned = html.unescape(cleaned)
    return re.sub(r"\s+", " ", cleaned).strip()


def _unwrap_ddg_url(href: str) -> str:
    if "uddg=" in href:
        parsed = urllib.parse.urlparse(href)
        qs = urllib.parse.parse_qs(parsed.query)
        if "uddg" in qs and qs["uddg"]:
            return qs["uddg"][0]
    if href.startswith("//"):
        return "https:" + href
    return href


@dataclass
class SearchResult:
    """Web search result."""

    title: str
    url: str
    snippet: str


class BrowserManager:
    """Manages web search, website opening, and safe read-only page summarization."""

    KNOWN_SITES = {
        "youtube": "https://www.youtube.com",
        "google": "https://www.google.com",
        "github": "https://github.com",
        "gmail": "https://mail.google.com",
        "reddit": "https://www.reddit.com",
        "wikipedia": "https://www.wikipedia.org",
        "stackoverflow": "https://stackoverflow.com",
        "chatgpt": "https://chatgpt.com",
        "linkedin": "https://www.linkedin.com",
        "x": "https://x.com",
        "twitter": "https://x.com",
    }

    def __init__(self):
        self.settings = get_settings()
        self._search_providers = {
            "duckduckgo": "https://duckduckgo.com/html/?q={}",
            "google": "https://www.google.com/search?q={}",
            "bing": "https://www.bing.com/search?q={}",
            "github": "https://github.com/search?q={}",
            "stackoverflow": "https://stackoverflow.com/search?q={}",
            "youtube": "https://www.youtube.com/results?search_query={}",
            "python_docs": "https://docs.python.org/3/search.html?q={}",
        }

    def _get_search_url(self, query: str, provider: str | None = None) -> str:
        provider = (provider or self.settings.web_search_provider).lower()
        template = self._search_providers.get(provider, self._search_providers["duckduckgo"])
        return template.format(urllib.parse.quote(query))

    @handle_async_errors(default_return=CommandResult(success=False, message="Search failed"))
    async def search_web(
        self, query: str, provider: str | None = None, open_browser: bool = True, max_results: int = 5
    ) -> CommandResult:
        """Search the web (read-only) — fetches real search results and optionally opens browser."""
        if not self.settings.web_search_enabled:
            return CommandResult(success=False, message="Web search is disabled in settings.")

        url = self._get_search_url(query, provider)
        results = await self._fetch_duckduckgo_results(query, max_results=max_results)

        if open_browser:
            try:
                loop = asyncio.get_running_loop()
                await loop.run_in_executor(None, lambda: webbrowser.open(url))
            except Exception as e:
                logger.warning(f"Could not open browser for search: {e}")

        if results:
            bullets = [f"- **{r.title}** — {r.snippet} ({r.url})" for r in results[:max_results]]
            summary_text = f"Here are the top web results for '{query}':\n\n" + "\n".join(bullets)
            return CommandResult(
                success=True,
                message=summary_text,
                data={
                    "query": query,
                    "url": url,
                    "provider": provider or self.settings.web_search_provider,
                    "results": [vars(r) for r in results],
                },
            )

        return CommandResult(
            success=True,
            message=f"Opened web search for '{query}' in your browser.",
            data={"query": query, "url": url, "results": []},
        )

    async def _fetch_duckduckgo_results(self, query: str, max_results: int = 5) -> list[SearchResult]:
        """Fetch real read-only web results via DuckDuckGo Instant Answer + Wikipedia Search + DDG HTML."""
        headers = {
            "User-Agent": "JARVIS-AI-Desktop/3.0 (macOS local assistant)"
        }
        results: list[SearchResult] = []

        async with httpx.AsyncClient(timeout=10.0, follow_redirects=True, headers=headers) as client:
            # 1. DuckDuckGo Instant Answer JSON API (fast, clean, no CAPTCHA)
            try:
                r_ia = await client.get(
                    "https://api.duckduckgo.com/",
                    params={"q": query, "format": "json", "no_html": 1, "skip_disambig": 1},
                )
                if r_ia.status_code == 200:
                    data = r_ia.json()
                    abstract = (data.get("AbstractText") or "").strip()
                    abs_url = (data.get("AbstractURL") or "").strip()
                    heading = (data.get("Heading") or query).strip()
                    if abstract and abs_url:
                        results.append(SearchResult(title=heading, url=abs_url, snippet=abstract))
                    for topic in data.get("RelatedTopics") or []:
                        if len(results) >= max_results:
                            break
                        if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                            t_text = topic["Text"].strip()
                            t_title = t_text.split(" - ", 1)[0][:70]
                            results.append(SearchResult(title=t_title, url=topic["FirstURL"], snippet=t_text))
            except Exception as e:
                logger.debug(f"DDG instant API skipped: {e}")

            # 2. Wikipedia Search & Extracts API (reliable structured web summaries)
            if len(results) < max_results:
                try:
                    r_wiki = await client.get(
                        "https://en.wikipedia.org/w/api.php",
                        params={
                            "action": "query",
                            "list": "search",
                            "srsearch": query,
                            "srlimit": max_results,
                            "format": "json",
                        },
                    )
                    if r_wiki.status_code == 200:
                        hits = (r_wiki.json().get("query") or {}).get("search") or []
                        for h in hits:
                            if len(results) >= max_results:
                                break
                            title = (h.get("title") or "").strip()
                            snippet = _strip_html(h.get("snippet") or "")
                            url = f"https://en.wikipedia.org/wiki/{urllib.parse.quote(title.replace(' ', '_'))}"
                            if title and not any(r.url == url for r in results):
                                results.append(SearchResult(title=title, url=url, snippet=snippet))
                except Exception as e:
                    logger.debug(f"Wikipedia search API skipped: {e}")

            # 3. Fallback to DuckDuckGo HTML if still empty
            if not results:
                try:
                    resp = await client.get("https://html.duckduckgo.com/html/", params={"q": query})
                    if resp.status_code == 200:
                        for match in _DDG_RESULT_RE.finditer(resp.text):
                            href = _unwrap_ddg_url(match.group(1))
                            title = _strip_html(match.group(2))
                            snippet = _strip_html(match.group(3) or match.group(4) or "")
                            if title and href:
                                results.append(SearchResult(title=title, url=href, snippet=snippet))
                            if len(results) >= max_results:
                                break
                except Exception as e:
                    logger.debug(f"DDG HTML fallback skipped: {e}")

        return results[:max_results]

    @handle_async_errors(default_return=CommandResult(success=False, message="Webpage fetch failed"))
    async def fetch_webpage_text(self, url: str, max_chars: int = 4000) -> CommandResult:
        """Safely fetch and extract readable text from a webpage (read-only)."""
        clean_url = url.strip()
        if not clean_url.startswith(("http://", "https://")):
            clean_url = "https://" + clean_url

        headers = {
            "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/605.1.15 Safari/605.1.15"
        }
        try:
            async with httpx.AsyncClient(timeout=12.0, follow_redirects=True, headers=headers) as client:
                resp = await client.get(clean_url)
                resp.raise_for_status()
                title_match = re.search(r"<title[^>]*>([\s\S]*?)</title>", resp.text, re.IGNORECASE)
                title = _strip_html(title_match.group(1)) if title_match else clean_url
                text = _strip_html(resp.text)[:max_chars]
                return CommandResult(
                    success=True,
                    message=f"Extracted content from {title}",
                    data={"url": str(resp.url), "title": title, "content": text},
                )
        except Exception as e:
            return CommandResult(success=False, message=f"Failed to fetch {clean_url}: {e}")

    @handle_async_errors(default_return=CommandResult(success=False, message="Open URL failed"))
    async def open_url(self, url: str) -> CommandResult:
        """Open a specific website or named site in the default browser."""
        raw = url.strip()
        lower = raw.lower()
        if lower in self.KNOWN_SITES:
            target = self.KNOWN_SITES[lower]
        elif raw.startswith(("http://", "https://")):
            target = raw
        elif "." in raw and " " not in raw:
            target = "https://" + raw
        else:
            return await self.search_web(raw, open_browser=True)

        try:
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, lambda: webbrowser.open(target))
            return CommandResult(
                success=True,
                message=f"Certainly. Opening {target} now.",
                data={"url": target},
            )
        except Exception as e:
            return CommandResult(success=False, message=f"Failed to open URL: {e}")

    @handle_async_errors(default_return=CommandResult(success=False, message="Open docs failed"))
    async def open_documentation(self, topic: str, language: str = "python") -> CommandResult:
        doc_urls = {
            "python": "https://docs.python.org/3/search.html?q={}",
            "javascript": "https://developer.mozilla.org/en-US/search?q={}",
            "rust": "https://doc.rust-lang.org/std/?search={}",
            "go": "https://pkg.go.dev/search?q={}",
            "swift": "https://developer.apple.com/documentation/?q={}",
        }
        template = doc_urls.get(language.lower(), doc_urls["python"])
        url = template.format(urllib.parse.quote(topic))
        return await self.open_url(url)

    def get_search_providers(self) -> list[str]:
        return list(self._search_providers.keys())


_browser_manager: BrowserManager | None = None


def get_browser_manager() -> BrowserManager:
    global _browser_manager
    if _browser_manager is None:
        _browser_manager = BrowserManager()
    return _browser_manager
