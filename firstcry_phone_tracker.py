"""FirstCry car alerts."""
import json
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path

WANTED = ["porsche", "Benz", "ferrari", "bmw", "audi", "ford", "mclaren", "nissan"]
MAX_PRICE = 180  # only cars priced below this
WATCH_PAGES = [
    "https://www.firstcry.com/hotwheels/5/0/113",
]
USER_AGENT = "Mozilla/5.0 (Linux; Android 14) Chrome/120.0 Mobile Safari/537.36"
NOT_MAINLINE = re.compile(
    r"\b(premium|pack|set|playset|track|monster|silver series|boulevard|car culture)\b",
    re.I,
)
CHECK_EVERY_SECONDS = 600
SEEN_FILE = Path(__file__).with_name("seen_cars.json")

# Leave these empty. GitHub fills them from your secrets.
TELEGRAM_BOT_TOKEN = ""
TELEGRAM_CHAT_ID = ""


class Links(HTMLParser):
    """Collect [href, title, text] for every product link."""

    def __init__(self):
        super().__init__()
        self.links, self.current = [], None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        href = attrs.get("href") or ""
        if tag == "a" and "/product-detail" in href:
            self.current = [href, attrs.get("title") or "", ""]

    def handle_data(self, data):
        if self.current:
            self.current[2] += data

    def handle_endtag(self, tag):
        if tag == "a" and self.current:
            self.links.append(self.current)
            self.current = None


def fetch_cars(url):
    """Return {product_id: (title, price, link)} from a listing page."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        html = response.read().decode("utf-8", "ignore")
    print("size", len(html), "links", html.count("/product-detail"), html[:200])
    parser = Links()
    parser.feed(html)
    titles, prices = {}, {}
    for href, title, text in parser.links:
        match = re.search(r"/(\d+)/product-detail", href)
        if not match:
            continue
        pid, text = match.group(1), text.strip()
        if title:
            titles[pid] = (title, urllib.parse.urljoin(url, href))
        if pid not in prices and re.fullmatch(r"\d+(\.\d+)?", text) and float(text) >= 50:
            prices[pid] = float(text)
    return {
        pid: (title, prices[pid], link)
        for pid, (title, link) in titles.items()
        if pid in prices
    }


def wanted(title, price):
    if price >= MAX_PRICE or NOT_MAINLINE.search(title):
        return False
    return any(name in title.lower() for name in WANTED)


def alert(title, price, link):
    message = f"Found: {title} - Rs {price}\n{link}"
    print(message)
    if TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID:
        data = urllib.parse.urlencode(
            {"chat_id": TELEGRAM_CHAT_ID, "text": message}
        ).encode()
        api = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
        urllib.request.urlopen(api, data=data, timeout=30)


def main():
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    while True:
        for url in WATCH_PAGES:
            try:
                cars = fetch_cars(url)
                matches = {k: v for k, v in cars.items() if wanted(v[0], v[1])}
                print(datetime.now().strftime("%H:%M"), len(cars), "items,",
                      len(matches), "match")
                known = set(seen.get(url, []))
                for pid, car in matches.items():
                    if pid not in known:
                        alert(*car)
                        known.add(pid)
                seen[url] = sorted(known)
                SEEN_FILE.write_text(json.dumps(seen))
            except Exception as error:
                print("Check failed:", error)
        time.sleep(CHECK_EVERY_SECONDS)


if __name__ == "__main__":
    main()
