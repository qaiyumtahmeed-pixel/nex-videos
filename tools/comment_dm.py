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
# Short form (owner 12-16 "make the tracking link smaller"): the site stores each utm_* key on its own; we count by
# utm_source + utm_content. Check the first real click records utm_content before trusting it.
LINK = "trynex.app/?utm_source=instagram&utm_content=dm-{m}"

# Per-reel DM (owner 12-16: "make it like a more extensive exercise plan like a real coach would"): a 4-week plan that
# builds week by week. Matched by media id, else by a phrase in the reel's caption; anything else gets DEFAULT.
# Instagram DMs cap at 1,000 characters, so every plan stays under it. Keep in sync with content/dm/comment-plan.md.
OUTRO = ("\n\nWant it adjusted to you, with a video for every move and your streak tracked? "
         "That's Nex, your AI personal trainer 👇\n{link}")
PLANS = [  # (media id or None, caption phrase, utm name, plan)
    ("18082001324584504", "Chin tucks", "techneck",
     "Your 4-week tech-neck plan 👇\nDaily, 5-8 min. Stop if anything hurts sharply.\n\n"
     "WEEK 1: loosen up\n• Chin tucks 2x10 (hold 3s)\n• Doorway stretch 2x30s\n• Wall angels 2x8, slow\n\n"
     "WEEK 2: hold longer\n• Chin tucks 2x12 (hold 5s)\n• Doorway stretch 2x45s\n• Wall angels 2x10\n\n"
     "WEEK 3: build strength\n• Chin tucks 3x12 (hold 5s)\n• Doorway stretch 3x45s, arms a bit higher\n• Wall angels 3x10\n"
     "• NEW: Y raises lying face down 2x10\n\n"
     "WEEK 4: make it stick\n• Chin tucks 3x15\n• Doorway stretch 3x60s\n• Wall angels 3x12\n• Y raises 3x12\n\n"
     "At your desk: screen at eye level, 5 chin tucks every hour."),
    (None, "Kneeling lunge stretch", "hips",
     "Your 4-week tight-hips plan 👇\nDaily, 6-10 min. Stop if anything hurts sharply.\n\n"
     "WEEK 1: loosen up\n• Kneeling lunge stretch 2x30s/side\n• Glute bridges 2x12\n• Slow squats 2x8 (to a chair is fine)\n\n"
     "WEEK 2: squeeze and hold\n• Lunge stretch 2x45s/side, squeeze the back glute\n• Glute bridges 3x12, hold 2s at the top\n"
     "• Slow squats 2x10\n\n"
     "WEEK 3: one leg at a time\n• Lunge stretch 3x45s/side, reach the same-side arm up\n• Single-leg bridges 2x8/side\n"
     "• Squats 3x10, 3s down\n\n"
     "WEEK 4: make it stick\n• Lunge stretch 3x60s/side\n• Single-leg bridges 3x10/side\n• Squats 3x12, pause 2s at the bottom\n\n"
     "At your desk: stand up and walk for a minute every 30-45 min."),
    (None, "Child's pose", "back",
     "Your 4-week lower-back plan 👇\nDaily, 6-10 min. If pain is sharp, runs down a leg or comes with numbness, see a doctor first.\n\n"
     "WEEK 1: get moving\n• Child's pose 2x30s\n• Cat-cows 2x8, slow\n• Bird dogs 2x6/side (hold 2s)\n\n"
     "WEEK 2: hold longer\n• Child's pose 2x45s, walk hands side to side\n• Cat-cows 2x10\n• Bird dogs 2x8/side (hold 3s)\n\n"
     "WEEK 3: build support\n• Child's pose 3x45s\n• Cat-cows 3x10\n• Bird dogs 3x8/side (hold 5s)\n• NEW: Glute bridges 2x12\n\n"
     "WEEK 4: make it stick\n• Child's pose 3x60s\n• Cat-cows 3x12\n• Bird dogs 3x10/side (hold 5s)\n• Glute bridges 3x15\n\n"
     "At your desk: feet flat, back against the chair, stand up every 30-45 min."),
    (None, "Puppy pose", "hunch",
     "Your 4-week rounded-back plan 👇\nDaily, 6-10 min. Stop if anything hurts sharply.\n\n"
     "WEEK 1: open up\n• Puppy pose 2x30s\n• Y raises lying face down 2x8, thumbs up\n• Open books 2x6/side\n\n"
     "WEEK 2: hold longer\n• Puppy pose 2x45s\n• Y raises 2x10, hold 2s at the top\n• Open books 2x8/side\n\n"
     "WEEK 3: build strength\n• Puppy pose 3x45s\n• Y raises 3x10, hold 3s\n• Open books 3x8/side\n• NEW: Chin tucks 2x10\n\n"
     "WEEK 4: make it stick\n• Puppy pose 3x60s\n• Y raises 3x12, hold 3s\n• Open books 3x10/side\n• Chin tucks 3x12\n\n"
     "At your desk: screen at eye level, elbows close to your sides."),
]
TEXT = {}
DEFAULT = ("Here you go 👇 Nex is your AI personal trainer: it builds your plan around you, with a video for every "
           "move, and tracks your streak.\n{link}")


def dm_text(m):
    """The DM for a reel: its own text (comment_dm_text.json, by media id), else its 4-week plan, else DEFAULT."""
    if m["id"] in TEXT:
        return TEXT[m["id"]].format(link=LINK.format(m=m["id"][-6:]))
    for mid, phrase, utm, plan in PLANS:
        if m["id"] == mid or phrase.lower() in (m.get("caption") or "").lower():
            return (plan + OUTRO).format(link=LINK.format(m=utm))
    return DEFAULT.format(link=LINK.format(m=m["id"][-6:]))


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
    media = [m for m in pages("me/media", {"fields": "id,timestamp,media_product_type,caption", "limit": 50})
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
            text = dm_text(m)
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
