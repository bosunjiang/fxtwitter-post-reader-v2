# fxtwitter-post-reader v2

Read a public X (Twitter) post, thread, or profile from a known URL or ID — no login, no browser, no API key.

This is a Muse skill plus a small standard-library Python helper. Both implement the same fallback ladder:

1. **FxTwitter API v2** — `https://api.fxtwitter.com/2/...` (richest data: counts, views, polls, quotes, threads, translations)
2. **vxTwitter** — `https://api.vxtwitter.com/...` (fallback when FxTwitter is down)
3. **Official oEmbed** — `https://publish.x.com/oembed` (last resort; text and author only)

A failed route is never repeated; the reader moves to the next rung. Counts are reported as a snapshot taken at retrieval time.

## Quick start

As a skill: copy this folder into your agent's skills directory and ask it to read an X link. The skill text is in `SKILL.md`.

As a script (Python 3, standard library only):

```text
python3 bin/read_post.py https://x.com/jack/status/20
python3 bin/read_post.py <post-url> --thread     # whole thread, FxTwitter v2
python3 bin/read_post.py <post-url> --json       # normalized JSON
python3 bin/read_post.py @jack                   # profile
python3 bin/read_post.py <post-url> --route vx   # force one route (testing)
```

## What changed from the v1 reader

The original reader (see Credits) called the FxTwitter v1 form, `api.fxtwitter.com/{user}/status/{id}`. This version moves the first rung to FxTwitter **API v2** and keeps the original's reading discipline:

| Area | v1 reader | This version |
|---|---|---|
| FxTwitter endpoint | `/​{user}/status/{id}` (v1) | `/2/status/{id}`, `/2/thread/{id}`, `/2/profile/{handle}` |
| Post fields | `tweet.text`, `tweet.quote` | `status.text`, `status.quote` (tombstone-aware), `status.poll`, `status.media` |
| Threads | not covered | `/2/thread/{id}`, presented in order |
| Translations | not covered | `?lang=` on the status route |
| User-Agent | not mentioned | required; the API answers 401 without a non-empty header |
| Errors | move to next route | same, plus 404/429 handling and one retry on timeout only |
| Profiles | FxTwitter profile route | FxTwitter first, vxTwitter fallback (Fx profile route answered 404 in live checks on 2026-12-15 while vx profiles worked) |
| Output | agent reads raw JSON | normalized text or JSON from `bin/read_post.py`, route named, counts stamped as-of retrieval |

Kept from the original, because they were right: the three-rung ladder, reading the nested quote post, treating a trailing t.co link as the media link rather than body text, `?name=orig` for original-size photos, thumbnail-first for video, and counts as a retrieval-time snapshot.

## Field notes (checked live, 2026-12-15)

- FxTwitter v2 status: `status.text`, `status.author.screen_name`, `status.created_at`, `likes` / `reposts` / `replies` / `views` / `bookmarks` / `quotes`, `status.media.photos[].url`, `status.quote` (a nested status, or a tombstone when the quoted post is unavailable). Verified against the live v2 OpenAPI schema and a real quote post.
- FxTwitter thread: top-level `status` plus a `thread` list of statuses.
- vxTwitter status: `text`, `user_screen_name`, `date`, `likes`, `retweets`, `replies`, `mediaURLs`; quote at `qrt` (full nested post, `qrtURL` alongside; `qrt: null` when there is no quote). No views count; numbers can lag FxTwitter.
- oEmbed: `author_name`, `author_url`, and the text inside the `html` blockquote. No counts, no direct media URLs, long posts may truncate.
- FxTwitter search is listed as unavailable in its OpenAPI and answered HTTP 503 in a live check on 2026-12-01 — this package deliberately has no search step.
- Documented FxTwitter rate limit: 1000 requests per minute per IP. vxTwitter documents no rate-limit number; none is assumed here.

## Limits

- Public posts and profiles only. Protected or deleted content cannot be read, and the helper says so instead of guessing.
- Read-only: this package never likes, follows, replies, posts, or logs in.
- FxTwitter and vxTwitter are unofficial, volunteer-run services; either can go down or tighten access. The ladder is the mitigation, not a guarantee.

## Credits and licenses

- [FxEmbed/FxEmbed](https://github.com/FxEmbed/FxEmbed) — the FxTwitter service and API, MIT licensed. This package calls its public API; it does not include its code.
- [BetterTwitFix](https://github.com/dylanpdx/BetterTwitFix) — the vxTwitter service, WTFPL licensed. Called as a public API only.
- X oEmbed — official endpoint, called as documented.
- Inspired by [kazzzzzak/fxtwitter-post-reader](https://github.com/kazzzzzak/fxtwitter-post-reader), whose ladder and reading notes this version builds on. That repository states no license, so this package is an original rewrite based on the public API documentation and live checks, not a copy of its text or code.

This package (skill text, documentation, and `bin/read_post.py`) is MIT licensed; see `LICENSE`. The upstream services keep their own licenses and terms.
