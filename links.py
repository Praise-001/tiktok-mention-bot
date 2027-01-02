"""Sends checked TikTok, Facebook, Instagram and X links to Telegram, 5 per message, never the same post twice.
The links come from links.txt (or the file named in LINKS_FILE, for a second bot), one per line.
TikTok: link | short description
Facebook, Instagram and X: link | name | short description
Add " || reply" at the end of a line to send a tap-to-copy reply under that post.
Start a TikTok line with "AGAIN2 " (then AGAIN3, and so on) to send an old post once more."""
import html
import json
import os
import re
import sys
import time

import bot

PER_MESSAGE = 5


def main():
    if not bot.TOKEN or not bot.CHAT_ID:
        sys.exit("The Telegram token or chat ID is not set.")
    state = {}
    if os.path.exists(bot.STATE_FILE):
        with open(bot.STATE_FILE, encoding="utf-8") as f:
            state = json.load(f)
    done = set(state.get("done", []))
    commented = state.get("commented", {})
    waiting = {}
    with open(os.environ.get("LINKS_FILE", "links.txt"), encoding="utf-8") as f:
        for line in f:
            line, _, reply = line.strip().partition(" || ")
            m = re.search(r"tiktok\.com/@([^/?\s]+)/(video|photo)/(\d+)", line)
            again = re.match(r"AGAIN(\d+) ", line)
            key = m[3] + (f"-{again[1]}" if again else "") if m else ""
            if m and key not in done:
                note = line.split(" | ", 1)[1].strip() if " | " in line else ""
                waiting[key] = ("@" + m[1], f"{bot.TIKTOK}/@{m[1]}/{m[2]}/{m[3]}", note, reply)
            f_ = re.search(r"https://www\.facebook\.com/(?:[\w./-]+/(?:posts|photos)|reel)/(\d+)", line)
            if f_ and f_[1] not in done:
                parts = [p.strip() for p in line.split(" | ", 2)] + ["", ""]
                waiting[f_[1]] = (f"{parts[1]} (Facebook)", f_[0], parts[2], reply)
            i_ = re.search(r"https://www\.instagram\.com/(?:p|reel)/([\w-]+)/", line)
            if i_ and i_[1] not in done:
                parts = [p.strip() for p in line.split(" | ", 2)] + ["", ""]
                waiting[i_[1]] = (f"{parts[1]} (Instagram)", i_[0], parts[2], reply)
            x_ = re.search(r"https://x\.com/\w+/status/(\d+)", line)
            if x_ and x_[1] not in done:
                parts = [p.strip() for p in line.split(" | ", 2)] + ["", ""]
                waiting[x_[1]] = (f"{parts[1]} (X)", x_[0], parts[2], reply)
    ids = list(waiting)
    sent = 0
    for start in range(0, len(ids), PER_MESSAGE):
        batch = ids[start:start + PER_MESSAGE]
        rows = [f"{n}. <b>{html.escape(user)}</b>: {html.escape(note)}\n<a href='{url}'>▶️ Open post</a>"
                + (f"\n💬 <code>{html.escape(reply)}</code>" if reply else "")
                for n, (user, url, note, reply) in enumerate((waiting[i] for i in batch), 1)]
        text = f"🐐 <b>{len(batch)} {'repeat' if any('-' in i and i.split('-')[0].isdigit() for i in batch) else 'new'} GFT posts</b>\n\n" + "\n\n".join(rows)
        if any(waiting[i][3] for i in batch):
            text += "\n\n👆 Tap a reply to copy it"
        if bot.telegram("sendMessage", chat_id=bot.CHAT_ID, text=text, parse_mode="HTML",
                        link_preview_options={"is_disabled": True}).get("ok"):
            done.update(batch)
            sent += len(batch)
        time.sleep(1.2)
    bot.save_commented(commented)
    with open(bot.STATE_FILE, "w", encoding="utf-8") as f:
        json.dump({"done": sorted(done, key=lambda i: (not i.isdigit(), len(i), i)), "commented": commented}, f, indent=0)
    print(f"Waiting {len(ids)}, sent {sent}")
    if ids and not sent:
        sys.exit("Telegram accepted none of the messages.")


if __name__ == "__main__":
    main()
