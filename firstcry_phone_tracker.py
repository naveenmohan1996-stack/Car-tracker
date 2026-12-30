"""Sends a Telegram message when FirstCry adds a new Hot Wheels or Matchbox car."""
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGES = {
    "Hot Wheels": "https://www.firstcry.com/hotwheels/5/0/113",
    "Matchbox": "https://www.firstcry.com/matchbox/5/0/161",
}
MAX_PRICE = 180
PINCODE = "603210"
SKIP = re.compile(r"\b(premium|pack|set|playset|track|monster|silver series|boulevard|car culture)\b", re.I)
SEEN_FILE = Path("seen_new.json")
TOKEN = os.environ.get("TOKEN", "")
CHAT = os.environ.get("CHAT", "")


def send(text):
    data = urllib.parse.urlencode({"chat_id": CHAT, "text": text}).encode()
    urllib.request.urlopen(f"https://api.telegram.org/bot{TOKEN}/sendMessage", data=data, timeout=30)
    time.sleep(3)  # Telegram limits how fast messages can be sent


def fetch_cars(page, url):
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector("a[href*='/product-detail']", state="attached", timeout=30000)
    last, same = 0, 0
    for _ in range(60):  # scroll until no more products load
        page.mouse.wheel(0, 20000)
        more = page.get_by_text("Show More Products", exact=True)
        if more.count() and more.first.is_visible():
            more.first.click()
        page.wait_for_timeout(1500)
        count = page.locator("a[href*='/product-detail']").count()
        same = same + 1 if count == last else 0
        last = count
        if same >= 4:
            break
    links = page.eval_on_selector_all(
        "a[href*='/product-detail']",
        "els => els.map(a => [a.href, a.title, a.textContent.trim()])",
    )
    titles, prices = {}, {}
    for href, title, text in links:
        match = re.search(r"/(\d+)/product-detail", href)
        if not match:
            continue
        pid = match.group(1)
        if title:
            titles[pid] = (title, href)
        if pid not in prices and re.fullmatch(r"\d+(\.\d+)?", text) and float(text) >= 50:
            prices[pid] = float(text)
    return {p: (t, prices[p], h) for p, (t, h) in titles.items() if p in prices}


def clean(text):
    return re.sub(r"[^a-z0-9]", "", text.lower())


def set_pincode(page):
    """Set the delivery pincode once; the browser remembers it."""
    try:
        page.goto("https://www.firstcry.com", wait_until="domcontentloaded", timeout=60000)
        opener = re.compile("enter pincode", re.I)
        page.get_by_text(opener).filter(visible=True).first.click(timeout=15000)
        box = page.get_by_placeholder(re.compile("delivery pincode", re.I))
        box.fill(PINCODE, timeout=10000)
        check = re.compile("^check$", re.I)
        page.get_by_text(check).filter(visible=True).first.click(timeout=5000)
        page.wait_for_timeout(5000)
        ok = PINCODE in page.inner_text("body")
        print("pincode set" if ok else "pincode not confirmed", PINCODE)
    except Exception as error:
        print("could not set pincode:", str(error)[:150])


def available(page, link, title):
    """True if a phone-sized page shows the same car with Add to Cart."""
    page.goto(link, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_timeout(8000)  # FirstCry may swap the car after loading
    top = page.inner_text("body")[:600]
    if clean(title) not in clean(top):
        print("different car on screen:", " ".join(top.split())[:200])
        return False
    text = page.inner_text("body").lower()
    bad = ("not deliverable", "undeliverable", "cannot be delivered", "not serviceable")
    if any(word in text for word in bad):
        print("not deliverable to", PINCODE, title)
        return False
    words = re.compile("^add to cart$", re.I)
    return page.get_by_text(words).filter(visible=True).count() > 0


def send_photo(page):
    photo = {"name": "seen.png", "mimeType": "image/png", "buffer": page.screenshot()}
    page.request.post(
        f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
        multipart={"chat_id": CHAT, "photo": photo},
    )


def main():
    if not (TOKEN and CHAT):
        raise SystemExit("Telegram secrets are missing")
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    failed = False
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        phone = browser.new_context(**p.devices["iPhone 13"]).new_page()
        set_pincode(phone)
        for brand, url in PAGES.items():
            try:
                cars = fetch_cars(page, url)
                matches = {k: v for k, v in cars.items()
                           if v[1] < MAX_PRICE and not SKIP.search(v[0])}
                print(brand, len(cars), "items,", len(matches), "match")
                if not cars:
                    raise RuntimeError("no cars read")
                if brand not in seen:  # first run: remember, don't flood
                    send(f"{brand} tracker started: {len(cars)} items read, {len(matches)} cars saved.")
                    seen[brand] = sorted(matches)
                else:
                    for pid, (title, price, link) in matches.items():
                        if pid in seen[brand]:
                            continue
                        found = available(phone, link, title)
                        print("available" if found else "not available", title, link)
                        if found:  # others are checked again next run
                            send(f"New {brand}: {title} - Rs {price}\n{link}")
                            seen[brand].append(pid)
                            send_photo(phone)
            except Exception as error:
                failed = True
                print(brand, "check failed:", error)
            SEEN_FILE.write_text(json.dumps(seen))
        browser.close()
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
