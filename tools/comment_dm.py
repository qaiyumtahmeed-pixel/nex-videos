#!/usr/bin/env python3
"""Comment-to-DM (owner 0hc, 2026-12-16): someone comments PLAN on one of our reels -> they get ONE private DM
with the routine + our tracked link, and a public "Sent! Check your DMs" reply under their comment.

Free and run from our own account: Instagram API with Instagram Login (graph.instagram.com) "private replies".
Instagram allows one private reply per comment, within 7 days of the comment. Only people who comment the keyword
get a message (opt-in), so hard rule 1 (no mass/cold DMs) holds.

Stateless: a comment counts as done once our account has replied under it. So: DM first, then the public reply.
Runs in GitHub Actions every ~10 min (nex-videos repo, secret IG_TOKEN), or here with --dry-run.

Token: env IG_TOKEN (Actions secret). Without it, requests go out with a dummy bearer header and the session's
proxy fills in the saved credential for graph.instagram.com. Never print the token.

Usage:
  python3 comment_dm.py --dry-run        # list what it would send, send nothing
  python3 comment_dm.py --live           # send
Funnel stage: Watch-through -> Link click. Measure: utm_campaign=comment-dm in MarketingEvent.
"""
import argparse, json, os, re, sys, time, urllib.parse, urllib.request
from datetime import datetime, timedelta, timezone

API = "https://graph.instagram.com/v21.0"
KEYWORD = re.compile(r"\bplan\b", re.I)
WINDOW = timedelta(days=7)          # Instagram's private-reply limit
MAX_PER_RUN = 60
LINK = "https://trynex.app?utm_source=instagram&utm_medium=social&utm_campaign=comment-dm&utm_content=dm-{m}"

# Per-reel DM text (media id -> text). Anything else gets DEFAULT. Keep in sync with content/dm/comment-plan.md.
TEXT = {
    "18082001324584504": (  # tech-neck (3 moves), IG Dg-29eWvNyM
        "Here's your 5-minute tech-neck routine 👇\n\n1. Chin tucks x15\n2. Doorway stretch, 1 min\n3. Wall angels x10\n\n"
        "Every day for a month. Don't break the streak.\n\n"
        "Want it built into a plan made for you, with a video for every move and your streak tracked? "
        "That's Nex, your AI personal trainer:\n{link}"),
}
DEFAULT = ("Here you go 👇 Nex is your AI personal trainer: it builds your plan around you, with a video for every "
           "move, and tracks your streak.\n{link}")
PUBLIC = ["Sent! Check your DMs 📩", "Just sent it 👊", "In your DMs now 🙌"]
# Extra per-reel text can live in a JSON file next to this script: {"<media_id>": "text with {link}"}.
_extra = os.path.join(os.path.dirname(os.path.abspath(__file__)), "comment_dm_text.json")
if os.path.exists(_extra):
    TEXT.update(json.load(open(_extra)))


def call(method, path, params=None, body=None):
    params = dict(params or {})
    tok = os.environ.get("IG_TOKEN")
    headers = {"Content-Type": "application/json"}
    if tok:
        params["access_token"] = tok
    else:
        headers["Authorization"] = "Bearer dummy-token-filled-by-proxy"
    url = f"{API}/{path}" + ("?" + urllib.parse.urlencode(params) if params else "")
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        msg = e.read().decode(errors="replace")
        if tok:
            msg = msg.replace(tok, "***")
        raise RuntimeError(f"{method} {path} -> HTTP {e.code}: {msg[:400]}") from None


def pages(path, params):
    out, nxt = [], None
    while True:
        p = dict(params, **({"after": nxt} if nxt else {}))
        r = call("GET", path, p)
        out += r.get("data", [])
        nxt = (r.get("paging") or {}).get("cursors", {}).get("after") if (r.get("paging") or {}).get("next") else None
        if not nxt or len(out) > 500:
            return out


def ts(s):
    return datetime.strptime(s, "%Y-%m-%dT%H:%M:%S%z")


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--dry-run", action="store_true")
    g.add_argument("--live", action="store_true")
    a = ap.parse_args()
    me = call("GET", "me", {"fields": "user_id,username"})
    my_id = str(me.get("user_id") or me.get("id"))
    now = datetime.now(timezone.utc)
    media = [m for m in pages("me/media", {"fields": "id,timestamp,media_product_type", "limit": 50})
             if now - ts(m["timestamp"]) < timedelta(days=60)]
    sent = skipped = failed = 0
    for m in media:
        for c in pages(f"{m['id']}/comments", {"fields": "id,text,timestamp,from", "limit": 50}):
            if sent >= MAX_PER_RUN:
                break
            if str((c.get("from") or {}).get("id")) == my_id or not KEYWORD.search(c.get("text") or ""):
                continue
            if now - ts(c["timestamp"]) > WINDOW:
                skipped += 1
                continue
            reps = call("GET", f"{c['id']}/replies", {"fields": "from"}).get("data", [])
            if any(str((r.get("from") or {}).get("id")) == my_id for r in reps):
                continue  # already handled
            text = TEXT.get(m["id"], DEFAULT).format(link=LINK.format(m=m["id"][-6:]))
            if a.dry_run:
                print(f"would DM comment {c['id']} on media {m['id']} ({len(text)} chars)")
                sent += 1
                continue
            try:
                call("POST", f"{my_id}/messages", body={"recipient": {"comment_id": c["id"]}, "message": {"text": text}})
                call("POST", f"{c['id']}/replies", {"message": PUBLIC[sent % len(PUBLIC)]})
                sent += 1
                time.sleep(2)
            except RuntimeError as e:
                failed += 1
                print(f"comment {c['id']}: {e}", file=sys.stderr)
    print(json.dumps({"at": now.strftime("%Y-%m-%dT%H:%MZ"), "mode": "dry-run" if a.dry_run else "live",
                      "reels_checked": len(media), "sent": sent, "older_than_7d": skipped, "failed": failed}))
    return 1 if failed and not sent else 0


if __name__ == "__main__":
    sys.exit(main())
