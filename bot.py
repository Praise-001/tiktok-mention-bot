"""Finds public TikTok posts about a brand and sends them to Telegram with
two suggested replies each. It never logs in to TikTok and never comments."""
import datetime as dt
import html
import json
import os
import random
import re
import sys
import time

import requests
from playwright.sync_api import sync_playwright

# ---------------- SETTINGS YOU CAN CHANGE ----------------
HASHTAGS = ["goatfundedtrader", "goatfundedtraders", "goatfunded", "goatfundedfutures",
            "goatfundedtraderhq", "goatfundedtraderspayouts", "goatfundedtraderpayout",
            "gofundedtrader"]
TOPIC_PAGES = ["how-to-withdraw-from-goat-funded-trader", "goat-funded-instant-prop-firm",
               "how-i-made-my-withdrawal-from-goat-funded-trader-prop-firm",
               "how-to-withdraw-from-goat-funded-acc", "goat-funded-trader-payout"]
BRAND = "Goat Funded"
BRAND_PATTERN = r"goat\s*-?\s*funded|\bgft\b|go\s?-?funded?\s?trader"
OWN_ACCOUNTS = {"goatfundedtraderhq", "goatfundedtrader_", "goatfundedtrader",
                "goat.funded.trader"}
PARTNER_TAG = ""        # paid by or an affiliate of the brand? use " (GFT partner)"
MAX_PER_RUN = 10        # posts sent per scan; the rest wait for the next scan
SCROLLS = 4             # how far down each hashtag page to look
# ---------------------------------------------------------

TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
CHAT_ID = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
TIKTOK = os.environ.get("TIKTOK_BASE", "https://www.tiktok.com")
TELEGRAM = os.environ.get("TELEGRAM_BASE", "https://api.telegram.org")
STATE_FILE = "seen.json"
QUEUE_FILE = "queue.txt"    # extra post links to send, one per line

COMPLAINT = (r"scam|fraud|denied|denying|reject|blocked|banned|breach|\blost\b|\bfailed\b|"
             r"hard way|avoid|beware|unfair|refus|not pay|n.t pay|stole|warning|blew|cooked|trenches")
PENDING = r"request|waiting|eligible|let.?s get|wish me luck|road to|day \d+|challenge accepted"
WIN = (r"paid out|got paid|i did it|let.?s goo|(another|first|my) (payout|withdrawal)|"
       r"another week, another|passed|crossing \$|payout (proof|certificate)|"
       r"(received|got) .{0,25}(payout|funded)|withdrew|finally")
GIVEAWAY = r"giveaway|giving away|free .{0,20}account"
REVIEW = r"review|honest|explained|rules?\b|worth it|\?"

# Each reply is one opening plus one ending. {b} becomes the brand name.
REPLIES = {
    "win": (["Congrats, you earned this 👏", "Huge win 🔥", "Look at that 🐐",
             "Well deserved 💪", "This is what discipline looks like 🙌", "Big moment, congrats 🎉"],
            ["Love seeing {b} traders win.", "{b} traders showing up again!",
             "Here's to many more with {b}.", "What helped you most along the way?",
             "Great one for the {b} community.", "How long did it take you to get here?"]),
    "pending": (["Good luck 🤞", "Rooting for you 💪", "You've got this 🔥",
                 "Love the energy 🙌", "Stay patient, stay sharp 🎯"],
                ["Keep us posted on how it goes!", "Hope the next post is the good news 🐐",
                 "Looking forward to the update.", "Wishing you a smooth run with {b}.",
                 "Which account size did you go for?"]),
    "giveaway": (["Love this 🎁", "Generous one 👏", "What a gift 🙌"],
                 ["Good luck to everyone entering!", "Someone is about to have a great day.",
                  "Nice one for the {b} community."]),
    "review": (["Thanks for breaking this down 🙌", "Really useful 👏", "Good to hear a real take 💯",
                "Appreciate the detail here 🙏"],
               ["What stood out most to you about {b}?", "Which {b} account type did you use?",
                "What would you tell someone just starting?", "Which part surprised you most?"]),
    "neutral": (["Love the consistency 🔥", "Keep going 💪", "Nice one 🙌", "Solid work 👏",
                 "Enjoying these updates 📈"],
                ["What are you trading most right now?", "Good to see more {b} traders sharing.",
                 "How long have you been trading?", "Looking forward to the next one.",
                 "What's your main focus this month?"]),
    "unsure": (["Interesting one 👀", "Thanks for sharing 🙌", "Good post 👏"],
               ["What made you go this route?", "How has it been so far?",
                "Looking forward to an update."]),
    "complaint": (["Sorry to hear this 🙏", "That sounds really frustrating.", "Tough one, sorry 🙏"],
                  ["Hope you get a clear answer soon.", "Hope it gets sorted out quickly.",
                   "Thanks for being open about it."]),
}
LABELS = {
    "win": "🏆 Win", "pending": "🤞 On the way", "giveaway": "🎁 Giveaway",
    "review": "📝 Review or question", "neutral": "💬 General post",
    "unsure": "❔ Brand not named in the caption, check it first",
    "complaint": "⚠️ Complaint: don't hype this. Be kind or skip it",
    "unread": "👀 Caption hidden by TikTok. Watch it, then pick. Skip if it's a complaint",
}

# Collects each video link with the best caption found on its card.
COLLECT_JS = r"""
() => {
  const idOf = a => ((a.href || '').match(/\/@([^/?]+)\/(video|photo)\/(\d+)/) || []);
  const out = {};
  const clean = t => t.replace(/ created by [\s\S]*$/, '').trim();
  for (const a of document.querySelectorAll('a[href*="/video/"], a[href*="/photo/"]')) {
    const m = idOf(a);
    if (!m[3]) continue;
    let card = a;
    while (card.parentElement && card.parentElement !== document.body) {
      const ids = new Set([...card.parentElement.querySelectorAll(
        'a[href*="/video/"], a[href*="/photo/"]')].map(x => idOf(x)[3]).filter(Boolean));
      if (ids.size > 1) break;
      card = card.parentElement;
    }
    const texts = [];
    for (const el of [card, ...card.querySelectorAll('*')])
      for (const k of ['alt', 'title', 'aria-label'])
        if (el.getAttribute(k)) texts.push(el.getAttribute(k));
    texts.push(a.textContent || '');
    const best = texts.map(clean)
      .filter(t => !/^watch (in full|more)/i.test(t))
      .sort((x, y) => y.length - x.length)[0] || '';
    if (!out[m[3]] || best.length > out[m[3]].caption.length)
      out[m[3]] = {id: m[3], user: m[1], url: a.href.split('?')[0], caption: best,
                   text: texts.map(clean).join(' ')};
  }
  return Object.values(out);
}
"""


def telegram(method, **data):
    for _ in range(3):
        try:
            r = requests.post(f"{TELEGRAM}/bot{TOKEN}/{method}", json=data, timeout=30)
            body = r.json()
        except (requests.RequestException, ValueError):
            # Never print the error itself: it holds the bot token.
            print(f"Telegram could not be reached for {method}")
            time.sleep(3)
            continue
        if r.status_code == 429:
            time.sleep(body.get("parameters", {}).get("retry_after", 5) + 1)
            continue
        if not body.get("ok"):
            print(f"Telegram refused {method}: {body.get('description')}")
        return body
    return {"ok": False}


def help_find_chat_id():
    """Before the chat ID is saved, tell anyone who messaged the bot their own ID."""
    chats = {u["message"]["chat"]["id"] for u in telegram("getUpdates").get("result", [])
             if "message" in u}
    for chat in chats:
        telegram("sendMessage", chat_id=chat, text=f"Your chat ID is {chat}\n\n"
                 "Save it on GitHub as the secret TELEGRAM_CHAT_ID, then run the bot again.")
    print(f"TELEGRAM_CHAT_ID is not set. Sent the ID to {len(chats)} chat(s)."
          if chats else "Send your bot a message in Telegram first, then run this again.")


def classify(caption):
    text = caption.lower()
    if re.search(COMPLAINT, text):
        return "complaint"
    if not re.search(BRAND_PATTERN, text):
        return "unsure"
    for kind, pattern in (("giveaway", GIVEAWAY), ("pending", PENDING),
                          ("win", WIN), ("review", REVIEW)):
        if re.search(pattern, text):
            return kind
    return "neutral"


def suggest(kind, recent):
    """Two different replies, avoiding ones suggested lately."""
    starts, ends = REPLIES[kind]
    pairs = [(s, e) for s in starts for e in ends]
    random.shuffle(pairs)
    pairs.sort(key=lambda p: " ".join(p) in recent)
    first = pairs[0]
    second = next(p for p in pairs[1:] if p[0] != first[0] and p[1] != first[1])
    recent.extend([" ".join(first), " ".join(second)])
    del recent[:-40]
    out = []
    for pair in (first, second):
        text = " ".join(pair)
        if "{b}" in text:
            text = text.replace("{b}", BRAND) + PARTNER_TAG
        out.append(text[:256])
    return out


def official_caption(url):
    """The caption from TikTok's public embed service, or None."""
    try:
        r = requests.get(f"{TIKTOK}/oembed", params={"url": url}, timeout=20)
        return r.json().get("title") if r.ok else None
    except (requests.RequestException, ValueError):
        return None


def read_page(page, path, scrolls=0):
    try:
        page.goto(TIKTOK + path, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_selector('a[href*="/video/"]', timeout=15000)
        for _ in range(scrolls):
            page.mouse.wheel(0, 3000)
            page.wait_for_timeout(1500)
        posts = page.evaluate(COLLECT_JS)
    except Exception as error:
        print(f"{path}: nothing loaded ({type(error).__name__})")
        return []
    page.wait_for_timeout(2000)
    return posts


def scan():
    found = {}

    def add(path, posts, must_name_brand):
        if must_name_brand:
            posts = [p for p in posts if re.search(BRAND_PATTERN, p["text"].lower())]
        for post in posts:
            # Embed cards carry only a play icon and a view count, not a caption.
            if re.fullmatch(r"(play-button)?\s*[\d.,]*\s*[KMB]?", post["caption"]):
                post["caption"] = ""
            found.setdefault(post["id"], post)
        print(f"{path}: {len(posts)} posts")

    with sync_playwright() as p:
        browser = p.chromium.launch(channel="chrome")
        page = browser.new_page(locale="en-US")
        page.route("**/*", lambda r: r.abort()
                   if r.request.resource_type in ("image", "media", "font") else r.continue_())
        for tag in HASHTAGS:
            path = f"/embed/tag/{tag}"
            add(path, read_page(page, path), False)
        for topic in TOPIC_PAGES:
            path = f"/discover/{topic}"
            posts = read_page(page, path)
            add(path, posts, True)
            if not posts:       # topic pages are closed to the bot right now
                break
        for tag in HASHTAGS:
            path = f"/tag/{tag}"
            posts = read_page(page, path, SCROLLS)
            add(path, posts, True)
            if not posts:       # full hashtag pages are closed to the bot right now
                break
        browser.close()
    return found


def read_queue():
    posts = {}
    if os.path.exists(QUEUE_FILE):
        with open(QUEUE_FILE) as f:
            for line in f:
                m = re.search(r"tiktok\.com/@([^/?\s]+)/(video|photo)/(\d+)\s*(.*)", line)
                if m:
                    posts[m[3]] = {"id": m[3], "user": m[1], "caption": m[4].strip(),
                                   "url": f"https://www.tiktok.com/@{m[1]}/{m[2]}/{m[3]}"}
    return posts


def send_post(post, recent):
    # The first 32 bits of a TikTok video ID are the time it was posted.
    posted = dt.datetime.fromtimestamp(int(post["id"]) >> 32, dt.timezone.utc)
    caption = official_caption(post["url"]) or post["caption"]
    names = ("Reply 1", "Reply 2")
    if caption.strip():
        kind = classify(caption)
        one, two = suggest(kind, recent)
    else:       # the bot can't tell a win from a loss here, so the reader picks
        kind = "unread"
        names = ("If it's a win", "Any other good post")
        one, two = suggest("win", recent)[0], suggest("neutral", recent)[0]
    caption = caption[:500] or "(caption not available)"
    text = (f"<b>{html.escape(LABELS[kind])}</b>\n"
            f"@{html.escape(post['user'])} · {posted:%d %b %Y}\n\n"
            f"{html.escape(caption)}\n\n"
            f"<b>{names[0]}</b>\n<code>{html.escape(one)}</code>\n\n"
            f"<b>{names[1]}</b>\n<code>{html.escape(two)}</code>")
    open_row = [{"text": "▶️ Open post", "url": post["url"]}]
    copy_row = [{"text": f"📋 {names[0]}", "copy_text": {"text": one}},
                {"text": f"📋 {names[1]}", "copy_text": {"text": two}}]
    message = dict(chat_id=CHAT_ID, text=text, parse_mode="HTML",
                   link_preview_options={"is_disabled": True})
    return telegram("sendMessage", **message,
                    reply_markup={"inline_keyboard": [copy_row, open_row]}).get("ok", False)


def main():
    if not TOKEN:
        sys.exit("TELEGRAM_BOT_TOKEN is not set.")
    if not CHAT_ID:
        help_find_chat_id()
        return
    state = {"seen": [], "recent": [], "empty_scans": 0}
    if os.path.exists(STATE_FILE):
        with open(STATE_FILE) as f:
            state.update(json.load(f))
    seen = set(state["seen"])
    first_run = not seen and not state["empty_scans"]
    if first_run:
        telegram("sendMessage", chat_id=CHAT_ID,
                 text="✅ Bot connected. Running the first TikTok scan now.")

    found = scan()
    if found:
        state["empty_scans"] = 0
    else:
        state["empty_scans"] += 1
        if state["empty_scans"] in (1, 48):
            telegram("sendMessage", chat_id=CHAT_ID,
                     text="⚠️ TikTok showed the bot no posts on this scan. It may be blocking "
                          "the bot. It will try again on the next scan.")

    for i, post in read_queue().items():
        if not found.setdefault(i, post)["caption"]:
            found[i]["caption"] = post["caption"]
    fresh = [p for i, p in found.items()
             if i not in seen and p["user"].lower() not in OWN_ACCOUNTS]
    fresh.sort(key=lambda p: int(p["id"]), reverse=True)
    sent = 0
    for post in fresh[:MAX_PER_RUN]:
        if send_post(post, state["recent"]):
            seen.add(post["id"])
            sent += 1
        time.sleep(1.2)
    state["seen"] = sorted(seen, key=int)
    with open(STATE_FILE, "w") as f:
        json.dump(state, f, ensure_ascii=False, indent=0)
    print(f"Found {len(found)}, new {len(fresh)}, sent {sent}")
    if fresh and not sent:
        sys.exit("Telegram accepted none of the messages. Check the two secrets.")


if __name__ == "__main__":
    main()
