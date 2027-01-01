"""AI news alerts on Telegram. Python standard library only."""
import json
import os
import re
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

GNEWS = "https://news.google.com/rss/search?q={}+when:1d&hl=en-IN&gl=IN&ceid=IN:en"
YT = "https://www.youtube.com/feeds/videos.xml?channel_id={}"

# Add or remove sources here. Order = priority.
FEEDS = {
    "Hackathon": GNEWS.format("AI+hackathon+India+prize"),
    "Grant/Credits": GNEWS.format("AI+startup+grant+OR+%22free+credits%22+apply"),
    "Contest": GNEWS.format("AI+challenge+OR+competition+prize+money+apply"),
    "Creator earning": GNEWS.format("AI+creator+program+monetization+launch"),
    "OpenAI": "https://openai.com/news/rss.xml",
    "Google DeepMind": "https://deepmind.google/blog/rss.xml",
    "Hugging Face": "https://huggingface.co/blog/feed.xml",
    "Anthropic (news)": GNEWS.format("Anthropic+Claude"),
    "AI launches (news)": GNEWS.format("AI+model+launch"),
    "Hacker News": "https://hnrss.org/newest?q=AI&points=50",
    "TechCrunch AI": "https://techcrunch.com/category/artificial-intelligence/feed/",
    "Reddit LocalLLaMA": "https://www.reddit.com/r/LocalLLaMA/top/.rss?t=day",
    "YouTube OpenAI": YT.format("UCXZCJLdBC09xxGZ6gcdrc6A"),
    "YouTube Two Minute Papers": YT.format("UCbfYPyITQ-7l4upoX8nvctg"),
}

# Titles containing these are skipped (noise and likely scams).
BLOCK = ["stock", "shares", "opinion", "top 10", "price target", "market size",
         "guaranteed", "get rich", "earn lakhs", "daily income", "casino", "betting"]
# Titles matching this get a money tag and are sent first.
MONEY = re.compile(r"\b(hackathon|prize|grant|bounty|contest|free credits|fellowship|"
                   r"monetization|creator (fund|program))\b", re.I)
SEEN_FILE = "seen.json"
MAX_PER_RUN = 15
PER_SOURCE = 3
ATOM = "{http://www.w3.org/2005/Atom}"


def parse_date(text):
    if not text:
        return None
    text = text.strip()
    try:
        d = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            d = parsedate_to_datetime(text)
        except (TypeError, ValueError):
            return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def parse_feed(data):
    """Return (title, link, date) for RSS or Atom."""
    root = ET.fromstring(data)
    items = []
    for i in root.iter("item"):
        items.append((i.findtext("title"), i.findtext("link"), parse_date(i.findtext("pubDate"))))
    for e in root.iter(ATOM + "entry"):
        link = next((l.get("href") for l in e.findall(ATOM + "link")
                     if l.get("rel", "alternate") == "alternate"), None)
        date = e.findtext(ATOM + "published") or e.findtext(ATOM + "updated")
        items.append((e.findtext(ATOM + "title"), link, parse_date(date)))
    return [(t.strip(), l.strip(), d) for t, l, d in items if t and l]


def fetch(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 ai-news-bot"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return r.read()


def words(title):
    # Google News adds " - Publisher" at the end.
    title = title.rsplit(" - ", 1)[0].lower()
    return set(re.findall(r"\w+", title))


def duplicate(title, old):
    w = words(title)
    return any(w and len(w & o) / len(w | o) >= 0.5 for o in old)


def blocked(title):
    return any(re.search(rf"\b{re.escape(b)}\b", title, re.I) for b in BLOCK)


def collect(seen, fetcher=fetch):
    cutoff = datetime.now(timezone.utc) - timedelta(hours=48)
    fresh, used = [], set(seen)
    titles = [words(x[2:]) for x in seen if x.startswith("t:")]
    for name, url in FEEDS.items():
        try:
            items = parse_feed(fetcher(url))
        except Exception as e:
            print(f"SKIP {name}: {e}")
            continue
        count = 0
        for title, link, date in items:
            if link in used or (date and date < cutoff):
                continue
            if blocked(title) or duplicate(title, titles):
                continue
            titles.append(words(title))
            fresh.append((name, title, link))
            used.add(link)
            count += 1
            if count == PER_SOURCE:
                break
        print(f"OK {name}: {count} new")
    fresh.sort(key=lambda x: not MONEY.search(x[1]))  # money items first
    return fresh[:MAX_PER_RUN]


def send(token, chat_id, text):
    body = urllib.parse.urlencode({"chat_id": chat_id, "text": text}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{token}/sendMessage", body, timeout=20).read()


def main():
    token, chat_id = os.environ["TELEGRAM_TOKEN"], os.environ["TELEGRAM_CHAT_ID"]
    try:
        with open(SEEN_FILE) as f:
            seen = json.load(f)
    except FileNotFoundError:
        seen = []
    try:
        for name, title, link in collect(seen):
            tag = "💰 " if MONEY.search(title) else ""
            send(token, chat_id, f"{tag}[{name}] {title}\n{link}")
            seen += [link, "t:" + title]
            time.sleep(1.5)
    finally:
        with open(SEEN_FILE, "w") as f:
            json.dump(seen[-4000:], f)


if __name__ == "__main__":
    main()
