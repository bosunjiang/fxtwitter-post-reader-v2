#!/usr/bin/env python3
"""Read a public X post, thread, or profile without login or a browser.

Fallback ladder (in order; a failed route is never repeated):
  1. FxTwitter API v2   https://api.fxtwitter.com/2/...
  2. vxTwitter API      https://api.vxtwitter.com/...
  3. Official oEmbed    https://publish.x.com/oembed

Standard library only. No account, no API key, no cookie is used.
Counts in the output are a snapshot taken at retrieval time.

Usage:
  read_post.py <x.com URL | numeric post id | @handle>
  read_post.py <url> --thread          read the whole thread (FxTwitter v2)
  read_post.py <url> --json            print normalized JSON
  read_post.py <url> --route vx        force one route (for testing)
  read_post.py <url> --lang en         ask FxTwitter for a language
"""

import argparse
import html as html_lib
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

USER_AGENT = "fxtwitter-post-reader-v2/1.0 (public-read)"
TIMEOUT = 30
FX_BASE = "https://api.fxtwitter.com/2"
VX_BASE = "https://api.vxtwitter.com"
OEMBED_URL = "https://publish.x.com/oembed"

STATUS_RE = re.compile(r"(?:x\.com|twitter\.com)/(?:(?P<handle>[A-Za-z0-9_]{1,15})/)?status/(?P<id>\d+)")
PROFILE_RE = re.compile(r"(?:x\.com|twitter\.com)/(?P<handle>[A-Za-z0-9_]{1,15})/?$")
TRAILING_TCO_RE = re.compile(r"\s*(https://t\.co/\S+)\s*$")


class RouteError(Exception):
    pass


def fetch_json(url, timeout_retry=True):
    """GET JSON. One retry on timeout/network error only (reads are side-effect free)."""
    last_error = None
    attempts = 2 if timeout_retry else 1
    for _ in range(attempts):
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
                body = resp.read().decode("utf-8", "replace")
            try:
                return json.loads(body)
            except json.JSONDecodeError as e:
                raise RouteError(f"non-JSON response: {body[:200]!r}") from e
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", "replace")[:300] if e.fp else ""
            raise RouteError(f"HTTP {e.code} {body}".strip()) from e
        except (urllib.error.URLError, TimeoutError) as e:
            last_error = e
            continue
    raise RouteError(f"network error: {last_error}")


def split_trailing_media_link(text, has_media):
    """A trailing t.co link on a post with media is the media link, not body text."""
    if not text or not has_media:
        return text, None
    match = TRAILING_TCO_RE.search(text)
    if not match:
        return text, None
    return text[: match.start()].rstrip(), match.group(1)


def fx_media(media):
    items = []
    if not isinstance(media, dict):
        return items
    raw = media.get("all") or (media.get("photos") or []) + (media.get("videos") or [])
    if media.get("external"):
        raw = list(raw) + [media["external"]]
    for item in raw:
        if not isinstance(item, dict):
            continue
        url = item.get("url")
        if not url and item.get("variants"):
            variants = [v for v in item["variants"] if isinstance(v, dict) and v.get("url")]
            if variants:
                url = max(variants, key=lambda v: v.get("bitrate") or 0)["url"]
        if not url:
            continue
        items.append(
            {
                "type": item.get("type") or "media",
                "url": url,
                "thumbnail_url": item.get("thumbnail_url"),
                "width": item.get("width"),
                "height": item.get("height"),
            }
        )
    return items


def normalize_fx_status(status, route="fxtwitter-v2"):
    if not isinstance(status, dict) or status.get("type") == "tombstone" or not status.get("text") and not status.get("id"):
        return {"unavailable": True, "reason": "tombstone or missing status"}
    author = status.get("author") or {}
    media = fx_media(status.get("media"))
    text, trailing = split_trailing_media_link(status.get("text") or "", bool(media))
    quote = None
    raw_quote = status.get("quote")
    if isinstance(raw_quote, dict):
        if raw_quote.get("type") == "tombstone" or not raw_quote.get("text"):
            quote = {"unavailable": True, "reason": "quoted post unavailable (tombstone)"}
        else:
            quote = normalize_fx_status(raw_quote, route=route)
    return {
        "source_route": route,
        "id": str(status.get("id") or ""),
        "url": status.get("url"),
        "author": {
            "name": author.get("name"),
            "screen_name": author.get("screen_name"),
            "url": author.get("url"),
            "followers": author.get("followers"),
        },
        "created_at": status.get("created_at"),
        "text": text,
        "trailing_media_link": trailing,
        "counts": {
            "likes": status.get("likes"),
            "reposts": status.get("reposts"),
            "replies": status.get("replies"),
            "views": status.get("views"),
            "bookmarks": status.get("bookmarks"),
            "quotes": status.get("quotes"),
        },
        "media": media,
        "quote": quote,
        "poll": status.get("poll"),
        "lang": status.get("lang"),
    }


def normalize_vx_status(data, route="vxtwitter"):
    media = []
    for u in data.get("mediaURLs") or []:
        # pbs.twimg.com photo URLs serve the original size with ?name=orig
        if "pbs.twimg.com/media/" in u and "name=" not in u:
            u = u + ("&" if "?" in u else "?") + "name=orig"
        media.append({"type": "media", "url": u})
    for item in data.get("media_extended") or []:
        if isinstance(item, dict) and item.get("url"):
            for existing in media:
                if existing["url"].split("?")[0] == item["url"].split("?")[0]:
                    existing["type"] = item.get("type") or existing["type"]
                    existing["thumbnail_url"] = item.get("thumbnail_url")
    text, trailing = split_trailing_media_link(data.get("text") or "", bool(media))
    quote = None
    raw_quote = data.get("qrt")
    if isinstance(raw_quote, dict) and raw_quote:
        quote = normalize_vx_status(raw_quote, route=route)
        quote["url"] = quote.get("url") or data.get("qrtURL")
    return {
        "source_route": route,
        "id": str(data.get("tweetID") or ""),
        "url": data.get("tweetURL"),
        "author": {
            "name": data.get("user_name"),
            "screen_name": data.get("user_screen_name"),
            "url": f"https://x.com/{data.get('user_screen_name')}" if data.get("user_screen_name") else None,
        },
        "created_at": data.get("date"),
        "text": text,
        "trailing_media_link": trailing,
        "counts": {
            "likes": data.get("likes"),
            "reposts": data.get("retweets"),
            "replies": data.get("replies"),
            "views": None,  # vxTwitter does not return a views count
        },
        "media": media,
        "quote": quote,
        "poll": data.get("pollData"),
        "lang": data.get("lang"),
        "counts_may_be_stale": True,
    }


def read_fx(post_id, lang=None, thread=False):
    if thread:
        data = fetch_json(f"{FX_BASE}/thread/{post_id}")
        posts = []
        seen = set()
        candidates = data.get("thread") or []
        if data.get("status"):
            candidates = [data["status"]] + [p for p in candidates if isinstance(p, dict) and str(p.get("id")) != str(data["status"].get("id"))]
        for item in candidates:
            normalized = normalize_fx_status(item)
            pid = normalized.get("id")
            if pid and pid not in seen:
                seen.add(pid)
                posts.append(normalized)
        if not posts:
            raise RouteError("FxTwitter thread returned no posts")
        result = posts[0]
        result["thread"] = posts
        return result
    url = f"{FX_BASE}/status/{post_id}"
    if lang:
        url += "?" + urllib.parse.urlencode({"lang": lang})
    data = fetch_json(url)
    if not data.get("status"):
        raise RouteError(f"FxTwitter returned no status (code={data.get('code')})")
    return normalize_fx_status(data["status"])


def read_vx(handle, post_id):
    if not handle:
        raise RouteError("vxTwitter needs the author's handle, which this link does not carry")
    data = fetch_json(f"{VX_BASE}/{handle}/status/{post_id}")
    if not data.get("tweetID"):
        raise RouteError("vxTwitter returned no post")
    return normalize_vx_status(data)


def read_oembed(post_url):
    data = fetch_json(OEMBED_URL + "?url=" + urllib.parse.quote(post_url, safe=""))
    block = data.get("html") or ""
    paragraph = re.search(r"<p[^>]*>(.*?)</p>", block, re.DOTALL)
    raw_text = paragraph.group(1) if paragraph else block
    text = html_lib.unescape(re.sub(r"<[^>]+>", "", raw_text)).strip()
    date_match = re.search(r">([^<>]+)</a>\s*</blockquote>", block)
    return {
        "source_route": "oembed",
        "id": (STATUS_RE.search(post_url).group("id") if STATUS_RE.search(post_url) else None),
        "url": post_url,
        "author": {"name": data.get("author_name"), "screen_name": None, "url": data.get("author_url")},
        "created_at": date_match.group(1).strip() if date_match else None,
        "text": text,
        "trailing_media_link": None,
        "counts": {"likes": None, "reposts": None, "replies": None, "views": None},
        "media": [],
        "quote": None,
        "poll": None,
        "notes": "oEmbed returns text and author only; counts and direct media URLs are unavailable, and long posts may be truncated.",
    }


def read_profile(handle):
    errors = []
    try:
        data = fetch_json(f"{FX_BASE}/profile/{handle}")
        user = data.get("user") or data.get("author") or {}
        if user:
            return {
                "source_route": "fxtwitter-v2",
                "screen_name": user.get("screen_name"),
                "name": user.get("name"),
                "description": user.get("description"),
                "followers": user.get("followers"),
                "following": user.get("following"),
                "statuses": user.get("statuses"),
                "joined": user.get("joined"),
                "url": user.get("url") or f"https://x.com/{handle}",
            }
        errors.append("fxtwitter-v2: profile returned no user")
    except RouteError as e:
        errors.append(f"fxtwitter-v2: {e}")
    try:
        data = fetch_json(f"{VX_BASE}/{handle}")
        return {
            "source_route": "vxtwitter",
            "screen_name": data.get("screen_name"),
            "name": data.get("name"),
            "description": data.get("description"),
            "followers": data.get("followers_count"),
            "following": data.get("following_count"),
            "statuses": data.get("tweet_count"),
            "joined": data.get("created_at"),
            "url": f"https://x.com/{handle}",
            "route_errors": errors,
        }
    except RouteError as e:
        errors.append(f"vxtwitter: {e}")
    raise RouteError("; ".join(errors))


def parse_target(raw):
    raw = raw.strip()
    if raw.isdigit():
        return {"kind": "post", "id": raw, "handle": None, "url": f"https://x.com/i/status/{raw}"}
    match = STATUS_RE.search(raw)
    if match:
        handle = match.group("handle")
        if handle and handle.lower() == "i":
            handle = None
        post_id = match.group("id")
        return {"kind": "post", "id": post_id, "handle": handle, "url": f"https://x.com/{handle or 'i'}/status/{post_id}"}
    handle = raw.lstrip("@")
    profile_match = PROFILE_RE.search(raw)
    if profile_match:
        handle = profile_match.group("handle")
    if re.fullmatch(r"[A-Za-z0-9_]{1,15}", handle):
        return {"kind": "profile", "handle": handle, "url": f"https://x.com/{handle}"}
    raise ValueError(f"could not parse target: {raw!r} (expected an x.com URL, a numeric post id, or a handle)")


def read_post(target, lang=None, thread=False, route="auto"):
    routes = ["fx", "vx", "oembed"] if route == "auto" else [route]
    errors = []
    for name in routes:
        try:
            if name == "fx":
                result = read_fx(target["id"], lang=lang, thread=thread)
            elif name == "vx":
                if thread:
                    raise RouteError("vxTwitter has no thread route; use FxTwitter for threads")
                result = read_vx(target.get("handle"), target["id"])
            else:
                if thread:
                    raise RouteError("oEmbed has no thread route; use FxTwitter for threads")
                result = read_oembed(target["url"])
            result["retrieved_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
            if errors:
                result["route_errors"] = errors
            return result
        except RouteError as e:
            errors.append(f"{name}: {e}")
    raise RouteError("; ".join(errors))


def format_counts(counts):
    parts = []
    for label in ("likes", "reposts", "replies", "views", "bookmarks", "quotes"):
        value = (counts or {}).get(label)
        if value is not None:
            parts.append(f"{label} {value:,}")
    return ", ".join(parts)


def format_post(post, indent=""):
    lines = []
    author = post.get("author") or {}
    who = author.get("name") or "unknown"
    if author.get("screen_name"):
        who += f" (@{author['screen_name']})"
    lines.append(f"{indent}{who}")
    if post.get("created_at"):
        lines.append(f"{indent}{post['created_at']}")
    if post.get("url"):
        lines.append(f"{indent}{post['url']}")
    lines.append("")
    lines.append(f"{indent}{post.get('text') or ''}")
    counts = format_counts(post.get("counts"))
    if counts:
        note = " (as of retrieval"
        note += "; vxTwitter counts may be stale)" if post.get("counts_may_be_stale") else ")"
        lines.append("")
        lines.append(f"{indent}{counts}{note}")
    for item in post.get("media") or []:
        label = item.get("type") or "media"
        lines.append(f"{indent}[{label}] {item['url']}")
        if item.get("thumbnail_url") and item["thumbnail_url"].split("?")[0] != item["url"].split("?")[0]:
            lines.append(f"{indent}[thumbnail] {item['thumbnail_url']}")
    quote = post.get("quote")
    if quote:
        lines.append("")
        if quote.get("unavailable"):
            lines.append(f"{indent}Quoted post: unavailable")
        else:
            lines.append(f"{indent}Quoted post:")
            lines.append(format_post(quote, indent=indent + "  "))
    if post.get("notes"):
        lines.append("")
        lines.append(f"{indent}Note: {post['notes']}")
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description="Read a public X post, thread, or profile without login.")
    parser.add_argument("target", help="x.com URL, numeric post id, or @handle")
    parser.add_argument("--thread", action="store_true", help="read the whole thread (FxTwitter v2 only)")
    parser.add_argument("--lang", help="language code to request from FxTwitter, e.g. en")
    parser.add_argument("--route", choices=("auto", "fx", "vx", "oembed"), default="auto", help="force one route (testing)")
    parser.add_argument("--json", action="store_true", help="print normalized JSON")
    args = parser.parse_args()

    try:
        target = parse_target(args.target)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 2

    try:
        if target["kind"] == "profile":
            result = read_profile(target["handle"])
            result["retrieved_at_utc"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        else:
            result = read_post(target, lang=args.lang, thread=args.thread, route=args.route)
    except RouteError as e:
        print(f"could not read this target: {e}", file=sys.stderr)
        print("The post or profile may be protected, deleted, or not public, or every reader service is down.", file=sys.stderr)
        return 3

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if target["kind"] == "profile":
        print(f"{result.get('name')} (@{result.get('screen_name')})")
        if result.get("description"):
            print(result["description"])
        details = []
        if result.get("followers") is not None:
            details.append(f"followers {result['followers']:,}")
        if result.get("following") is not None:
            details.append(f"following {result['following']:,}")
        if result.get("statuses") is not None:
            details.append(f"posts {result['statuses']:,}")
        if result.get("joined"):
            details.append(f"joined {result['joined']}")
        if details:
            print(", ".join(details) + " (as of retrieval)")
        print(f"Source: {result['source_route']} · {result['url']}")
        return 0

    if result.get("thread"):
        for index, post in enumerate(result["thread"], 1):
            print(f"--- {index}/{len(result['thread'])} ---")
            print(format_post(post))
            print()
    else:
        print(format_post(result))
    print(f"\nSource: {result['source_route']} · retrieved {result['retrieved_at_utc']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
