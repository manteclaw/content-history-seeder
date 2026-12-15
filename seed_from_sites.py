#!/usr/bin/env python3
"""Seed/merge a content topic log from your LIVE blog + video channel.

A hand-written or recovered topic log is a PROVISIONAL seed only — the
live sites hold the full published history. This script pulls that
history from both sites and merges it into the topics log, so a
duplicate checker sees everything already published.

MANDATORY ORDER: run this BEFORE any new topic is picked. No new topic
may be chosen until the merge is done (see README.md).

Usage:
    # From live URLs (best-effort HTML scrape, stdlib only, no API keys):
    python3 seed_from_sites.py --blog-url https://example.com/blog \
        --youtube-url https://www.youtube.com/@YourChannel/videos

    # From title lists (reliable path — one "DATE | Title" per line,
    # URL as an optional third field; date optional, use "unknown" if
    # missing). Use this when you have already fetched the site pages
    # and exported the titles:
    python3 seed_from_sites.py --blog-file blog-titles.txt \
        --youtube-file youtube-titles.txt

    python3 seed_from_sites.py --blog-url ... --dry-run   # show, don't write
    python3 seed_from_sites.py --blog-file ... --log /path/to/topics-log.json

Log path resolution: --log if given, else the TOPICS_LOG environment
variable, else ./topics-log.json in the current directory. A missing
log file is created as an empty log — seeding from zero is the normal
first run.

Merge rules:
  * source is set to "site" for everything this script adds.
  * Titles already in the log (normalised-title match) are skipped and
    counted. With --fuzzy, titles whose token Jaccard similarity to an
    existing entry is >= 0.6 are also skipped (off by default: two
    published posts may legitimately cover near-identical topics, and
    published history is recorded as-is; the fuzzy rule is mainly for
    judging NEW candidates against the log).
  * Keywords are derived from the title (stopwords removed).
  * The merged source + counts are recorded in the log's "merged_sites".
"""
import argparse
import datetime
import html
import json
import os
import re
import sys
import urllib.request
from html.parser import HTMLParser
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"}

STOPWORDS = {
    "a", "an", "the", "and", "or", "of", "to", "for", "on", "in", "is", "are",
    "why", "how", "what", "your", "you", "my", "with", "from", "by", "vs",
    "here", "s", "it", "its", "this", "that",
}

FUZZY_THRESHOLD = 0.6


def default_log_path() -> Path:
    env = os.environ.get("TOPICS_LOG", "").strip()
    if env:
        return Path(env)
    return Path.cwd() / "topics-log.json"


def normalize(text: str) -> str:
    text = text.lower()
    text = re.sub(r"[^a-z0-9 ]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def title_tokens(text: str) -> set:
    return {t for t in normalize(text).split() if t not in STOPWORDS}


def keywords_from_title(title: str) -> list:
    return sorted(title_tokens(title))


def jaccard(a: set, b: set) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def fetch(url: str) -> str:
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=30) as resp:
        charset = resp.headers.get_content_charset() or "utf-8"
        return resp.read().decode(charset, errors="replace")


# --- blog index parsing -------------------------------------------------
class BlogIndexParser(HTMLParser):
    """Collect plausible post titles from a blog index/archive page.

    Grabs <a> link text inside <article>/<main> or next to a <time> tag.
    Best-effort: generic blogs vary, so results should be eyeballed.
    """

    def __init__(self):
        super().__init__()
        self.titles = []
        self._in_article = 0
        self._in_link = False
        self._link_text = ""
        self._link_href = ""
        self._saw_time = False

    def handle_starttag(self, tag, attrs):
        if tag in ("article", "main"):
            self._in_article += 1
        if tag == "time":
            self._saw_time = True
        if tag == "a":
            self._in_link = True
            self._link_text = ""
            self._link_href = dict(attrs).get("href", "")

    def handle_endtag(self, tag):
        if tag in ("article", "main"):
            self._in_article = max(0, self._in_article - 1)
        if tag == "a" and self._in_link:
            self._in_link = False
            text = html.unescape(self._link_text).strip()
            if 15 <= len(text) <= 140 and self._in_article > 0:
                self.titles.append(text)
            elif self._saw_time and 15 <= len(text) <= 140:
                self.titles.append(text)

    def handle_data(self, data):
        if self._in_link:
            self._link_text += data


def parse_blog_titles(page: str) -> list:
    """Extract [(date_or_None, title, url_or_None)] from blog index HTML."""
    parser = BlogIndexParser()
    parser.feed(page)
    seen = set()
    out = []
    for title in parser.titles:
        key = normalize(title)
        if key and key not in seen:
            seen.add(key)
            out.append((None, title, None))
    return out


def scrape_blog(url: str) -> list:
    """Return [(date_or_None, title, url_or_None)] from a blog index page."""
    return parse_blog_titles(fetch(url))


def parse_youtube_titles(page: str) -> list:
    """Extract [(date_or_None, title, url_or_None)] from channel-page HTML.

    YouTube renders video lists as JSON (ytInitialData) inside the HTML;
    videoRenderer titles are extractable with a regex. Dates are only
    relative ("3 weeks ago") in this payload, so date is left None.
    """
    titles = re.findall(
        r'"videoRenderer":\{"videoId":"[^"]+?".*?"title":\{"runs":\[\{"text":"((?:[^"\\]|\\.)+)"',
        page)
    seen = set()
    out = []
    for raw in titles:
        title = bytes(raw, "utf-8").decode("unicode_escape")
        title = html.unescape(title).strip()
        key = normalize(title)
        if key and key not in seen:
            seen.add(key)
            out.append((None, title, None))
    return out


def scrape_youtube(url: str) -> list:
    """Return [(date_or_None, title, url_or_None)] from a channel /videos
    page. If the fetch is blocked or the markup changed, this returns []
    and the caller should fall back to --youtube-file."""
    return parse_youtube_titles(fetch(url))


def read_title_file(path: str) -> list:
    """Parse a "DATE | Title | URL" list (date and URL optional)."""
    out = []
    for line in Path(path).read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = [p.strip() for p in line.split("|")]
        date = parts[0] if len(parts) > 0 else ""
        title = parts[1] if len(parts) > 1 else ""
        url = parts[2] if len(parts) > 2 else None
        if not title:
            title, date = date, None
        if not re.match(r"\d{4}-\d{2}-\d{2}", date or ""):
            date = None
        out.append((date, title, url or None))
    return out


# --- merge ---------------------------------------------------------------
def merge(log: dict, entries: list, kind: str, fuzzy: bool = False) -> tuple:
    """Merge [(date, title, url|None)] into log. Returns (added, skipped).

    Default dedupe is normalised-title match: published history is
    recorded as-is, even when two published posts cover near-identical
    topics (e.g. two "Why Base L2..." posts on different dates). With
    fuzzy=True, an entry is also skipped when its title-token Jaccard
    similarity to an existing entry is >= FUZZY_THRESHOLD.
    """
    topics = log.setdefault("topics", [])
    existing = {normalize(t.get("title", "")) for t in topics}
    existing_tokens = [title_tokens(t.get("title", "")) for t in topics]
    added = skipped = 0
    for date, title, url in entries:
        norm = normalize(title)
        if norm and norm in existing:
            skipped += 1
            continue
        if fuzzy and norm:
            tokens = title_tokens(title)
            if any(jaccard(tokens, et) >= FUZZY_THRESHOLD
                   for et in existing_tokens):
                skipped += 1
                continue
        entry = {
            "title": title,
            "kind": kind,
            "date": date,
            "keywords": keywords_from_title(title),
            "topic": title,
            "source": "site",
        }
        if url:
            entry["url"] = url
        topics.append(entry)
        existing.add(norm)
        existing_tokens.append(title_tokens(title))
        added += 1
    return added, skipped


def load_log(path) -> dict:
    """Load the topics log; a missing file means an empty log."""
    p = Path(path)
    if not p.exists():
        return {"topics": []}
    return json.loads(p.read_text())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--blog-url", help="blog index/archive URL to scrape")
    ap.add_argument("--youtube-url", help="YouTube channel /videos URL to scrape")
    ap.add_argument("--blog-file", help="'DATE | Title' list for the blog")
    ap.add_argument("--youtube-file", help="'DATE | Title' list for YouTube")
    ap.add_argument("--log", default=None,
                    help="topics-log.json path (default: $TOPICS_LOG or "
                         "./topics-log.json)")
    ap.add_argument("--fuzzy", action="store_true",
                    help="also skip near-duplicate titles (token Jaccard "
                         ">= 0.6) instead of only exact normalised matches")
    ap.add_argument("--dry-run", action="store_true", help="report, don't write")
    args = ap.parse_args()

    if not any([args.blog_url, args.youtube_url, args.blog_file, args.youtube_file]):
        ap.error("give at least one of --blog-url/--youtube-url/--blog-file/--youtube-file")

    log_path = Path(args.log) if args.log else default_log_path()
    log = load_log(log_path)
    today = datetime.date.today().isoformat()
    total_added = total_skipped = 0

    jobs = []
    if args.blog_url:
        jobs.append(("blog", args.blog_url, lambda: scrape_blog(args.blog_url)))
    if args.youtube_url:
        jobs.append(("short", args.youtube_url, lambda: scrape_youtube(args.youtube_url)))
    if args.blog_file:
        jobs.append(("blog", args.blog_file, lambda: read_title_file(args.blog_file)))
    if args.youtube_file:
        jobs.append(("short", args.youtube_file, lambda: read_title_file(args.youtube_file)))

    for kind, src, fn in jobs:
        try:
            entries = fn()
        except Exception as exc:  # noqa: BLE001 — report and continue
            print(f"WARN: could not pull {src}: {exc}")
            print("  -> use --blog-file/--youtube-file with a title list instead.")
            continue
        added, skipped = merge(log, entries, kind, fuzzy=args.fuzzy)
        total_added += added
        total_skipped += skipped
        print(f"{src}: {len(entries)} found, {added} new, {skipped} already in log")
        if not args.dry_run:
            log.setdefault("merged_sites", []).append({
                "url": src, "kind": kind, "merged_at": today,
                "added": added, "skipped": skipped,
            })

    if args.dry_run:
        print(f"DRY RUN: would add {total_added}, skip {total_skipped} (log unchanged)")
        return 0

    log_path.write_text(json.dumps(log, indent=2) + "\n")
    print(f"Log now holds {len(log['topics'])} topics "
          f"({total_added} added, {total_skipped} skipped this run).")
    print("NOTE: if a scrape returned 0 titles, the site likely blocked the "
          "fetch or changed markup — re-run with --blog-file/--youtube-file "
          "from a browser-fetched title list before picking topics.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
