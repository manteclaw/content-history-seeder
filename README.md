# content-history-seeder

Never publish the same topic twice.

If you run a daily (or near-daily) multi-platform cadence — blog
posts, short videos, both — your duplicate checker is only as good as
its starting history. A topic log seeded from memory, or from a
recovered backup, *will* miss published posts, and the checker will
happily let you re-publish a topic you already covered.

This tool fixes the starting state: it **seeds the topic log from
everything you have already published**, by merging your live blog and
video-channel history into one log first.

## The seed-before-you-pick contract

1. Run the seeder and merge the full published history into the log.
2. *Then* pick new topics, checking each candidate against the log.

No new topic gets chosen until the merge is done. That ordering is the
whole product — a duplicate checker whose log knows everything you've
ever published, because it was seeded from the live sites.

## How it works

Two input paths per source (blog, video channel):

- **Live scrape** (`--blog-url`, `--youtube-url`): stdlib-only HTML
  scraping, no API keys. The blog parser collects plausible post
  titles from an index/archive page; the YouTube parser extracts
  `videoRenderer` titles from the channel page's embedded JSON.
- **Title lists** (`--blog-file`, `--youtube-file`): plain text, one
  `DATE | Title | URL` per line (date and URL optional). This is the
  **reliable path** — use it when you have already fetched the site
  pages (e.g. with a browser) and exported the titles.

**Honest framing:** the live-scrape path is best-effort HTML parsing
and *will* break when a site changes its markup or blocks the fetch.
When a scrape returns 0 titles, that's what happened — re-run with a
title list instead of trusting an empty merge.

### Merge rules

- Every entry the seeder adds is marked `"source": "site"`.
- Dedupe is **normalised-title matching** (lowercased, punctuation
  stripped, whitespace collapsed): a title already in the log is
  skipped and counted. Published history is recorded as-is — two
  published posts may legitimately cover near-identical topics.
- `--fuzzy` additionally skips near-duplicates whose title-token
  **Jaccard similarity ≥ 0.6** against an existing entry. Off by
  default, for the reason above; the fuzzy rule is mainly useful when
  judging *new candidates* against the log.
- Keywords are derived from each title with stopwords removed.
- Each merge records its provenance in the log's `merged_sites` list:
  source, kind, date, and how many titles were added vs skipped.

### The log format

```json
{
  "topics": [
    {"title": "...", "kind": "blog" | "short", "date": "YYYY-MM-DD" | null,
     "keywords": ["..."], "topic": "...", "source": "site",
     "url": "https://... (optional)"}
  ],
  "merged_sites": [
    {"url": "<source>", "kind": "blog", "merged_at": "YYYY-MM-DD",
     "added": 3, "skipped": 0}
  ]
}
```

Log path resolution: `--log` if given, else the `TOPICS_LOG`
environment variable, else `./topics-log.json`. A missing log file is
created as an empty log — seeding from zero is the normal first run.

## Usage

```bash
# Reliable path — from exported title lists:
python3 seed_from_sites.py \
  --blog-file blog-titles.txt \
  --youtube-file youtube-titles.txt

# Best-effort live scrape:
python3 seed_from_sites.py \
  --blog-url https://example.com/blog \
  --youtube-url https://www.youtube.com/@YourChannel/videos

# Preview without writing:
python3 seed_from_sites.py --blog-file blog-titles.txt --dry-run
```

Re-running is safe: already-logged titles are skipped, so a second run
adds nothing (the examples below show exactly that behaviour).

## Examples

`examples/blog-titles.example.txt` and
`examples/video-titles.example.txt` are tiny invented title lists;
`examples/topics-log.example.json` is the log the tool produced from
them:

```bash
python3 seed_from_sites.py \
  --blog-file examples/blog-titles.example.txt \
  --youtube-file examples/video-titles.example.txt \
  --log examples/topics-log.example.json
# blog: 3 found, 3 new, 0 already in log
# youtube: 3 found, 3 new, 0 already in log
# Log now holds 6 topics (6 added, 0 skipped this run).
```

## Tests

```bash
python3 -m unittest discover -s tests -v
```

Covers title-list parsing, normalisation and keyword derivation,
exact and fuzzy merge behaviour, both HTML parsers (against fixture
markup, no network), and an end-to-end CLI run that verifies a second
merge is fully idempotent.

## Why this exists

This is the history/dedupe layer from a content pipeline that
publishes 3 short videos a day, crossposted to multiple platforms,
plus daily blog posts. "My duplicate checker knows everything I've
ever published, because I seeded it from the live sites" is a small
claim — and it's the difference between a checker that works and one
that only looks like it does. The tool stands alone for any blogger
or video creator, no agent infrastructure required.

## License

MIT — see `LICENSE`.
