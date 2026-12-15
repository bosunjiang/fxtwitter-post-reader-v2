---
name: fxtwitter-post-reader
description: Read a public X (Twitter) post, thread, or profile from a known URL or ID without login or a browser, using the FxTwitter API v2 first, then vxTwitter, then the official oEmbed endpoint. Use when the user pastes an x.com or twitter.com status link, asks what a post says, asks for a thread, or asks who an account is. No account and no API key are needed.
---

# FxTwitter Post Reader (v2)

Read public X content whose URL or ID is already known. This skill is for reading a known post, not for searching or discovering posts, and never for account actions.

Standing route: a known post goes through the ladder below; discovery and search belong to a search tool; the user's own account data belongs to the official X API.

## The ladder

Use the routes in this order. When a route fails, move to the next one and do not repeat the failed route. The only exception is a timeout or network error on a read, which may be retried once because reads have no side effect.

### 1. FxTwitter API v2 (primary, richest data)

- One post: `GET https://api.fxtwitter.com/2/status/{id}` — add `?lang=en` (or another language code) to request a translation.
- Whole thread: `GET https://api.fxtwitter.com/2/thread/{id}` — the response carries `status` plus a `thread` list; present the posts in order, de-duplicated by id.
- One profile: `GET https://api.fxtwitter.com/2/profile/{handle}`.

Always send a non-empty `User-Agent` header; the API answers 401 without one.

Read the post from the `status` object: `status.text` for the wording, `status.author` for the author, `status.created_at` for the date, and `status.media` for attachments. Counts live on the same object (`likes`, `reposts`, `replies`, `views`, `bookmarks`, `quotes`).

Details that matter:

- **Quote posts.** The quoted post is a full nested status at `status.quote`. Read it and present it separately from the outer post. If `status.quote` is a tombstone, say the quoted post is unavailable instead of guessing.
- **Trailing t.co link.** When a post carries media, a `https://t.co/...` link at the very end of the text is the media link, not part of the wording. Present the media separately.
- **Media.** Photos are under `media.photos` (and `media.all`); photo URLs take `?name=orig` for the original size. Videos carry direct mp4 URLs and thumbnails — look at the thumbnail first and fetch the mp4 only when the video itself is needed.
- **Polls.** A poll, when present, is at `status.poll` with choices, counts, and an end time.
- **Counts are a snapshot.** Every count is the value at retrieval time and grows between reads. Say so when a count matters.

Errors: 404 means the post is not public or not found on this backend — move to route 2. 429 means the documented limit (1000 requests per minute per IP) was hit — wait, or move to route 2.

### 2. vxTwitter (fallback)

`GET https://api.vxtwitter.com/{handle}/status/{id}` — this route needs the author's handle, so a link without one (an `/i/status/` link) skips straight to route 3.

Field names differ from FxTwitter: `text`, `user_screen_name`, `user_name`, `date`, `likes`, `retweets`, `replies`, `mediaURLs`, `media_extended`. There is no views count, and numbers can lag behind FxTwitter — confirm an exact count on route 1 when route 1 works.

A quote post is nested at `qrt` as a full post object with the same field set; `qrtURL` points at the quoted post, and a post without a quote returns `qrt: null`. vxTwitter reads one post at a time — it has no thread route.

### 3. Official oEmbed (last resort)

`GET https://publish.x.com/oembed?url={url-encoded post URL}` — follow redirects; the older `publish.twitter.com` host redirects here.

oEmbed returns the author and the post text inside an HTML blockquote, and nothing else: no counts, no structured media, and long posts may be truncated. Say so when the text ends with an ellipsis. It is the hardest route to block, which is why it closes the ladder.

### Profiles

Ask for a profile when the person, not a post, is the question. Try the FxTwitter profile route first, then vxTwitter's `GET https://api.vxtwitter.com/{handle}` (`screen_name`, `description`, `followers_count`, `following_count`, `tweet_count`, `created_at`). A status response also embeds a usable author object, so a profile question about a post's author can often be answered from the post read itself. Note: on 2026-12-15 the FxTwitter profile route answered 404 for handles whose posts read fine, while vxTwitter profiles worked — treat a profile 404 as a route failure and fall through, not as proof the account is gone.

## Presenting the result

- Answer in the user's language, with the author, the post text, and the date. Quote the post's wording verbatim and add no facts the reader did not return.
- Keep a quoted post visually separate from the post that quotes it.
- Cite the original x.com URL and name the route that answered.
- Media: link photos at original size when the user wants the image itself; for video, show the thumbnail and fetch the mp4 only on request.
- Public content only. If every route fails, say plainly that the post cannot be read — it may be protected, deleted, or not public, or every reader service may be down. Never fill the gap with a guess.

## Limits

- Read-only, always: never like, follow, reply, post, or log in through these routes.
- No search: the FxTwitter search endpoint is listed as unavailable in its OpenAPI and answered HTTP 503 in a live check on 2026-12-01. Do not build a search step on it.
- FxTwitter and vxTwitter are unofficial, volunteer-run services and can go down or tighten access; the ladder exists for exactly that. vxTwitter documents no rate-limit number — do not assume one.
- Rate limits and field shapes were checked against the live FxTwitter v2 OpenAPI and live reads on 2026-12-15 (a plain post, a quote post, a thread, and profiles on both routes).

## Helper script

`bin/read_post.py` in this package implements the whole ladder with the Python standard library only — no key, no account:

```text
python3 bin/read_post.py https://x.com/jack/status/20
python3 bin/read_post.py <url> --thread
python3 bin/read_post.py <url> --json
python3 bin/read_post.py @jack
```

It prints the post with its quote, media, and snapshot counts, names the route that answered, and exits non-zero with the collected route errors when every route fails.
