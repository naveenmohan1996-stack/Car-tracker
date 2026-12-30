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


def exact(words):
    return re.compile(rf"^\s*({words})\s*$", re.I)


def cart_check(browser, link, title):
    """Add to a temporary guest cart. Returns (status, screenshot)."""
    context = browser.new_context(viewport={"width": 1280, "height": 900})
    page = context.new_page()
    try:
        page.goto(link, wait_until="domcontentloaded", timeout=60000)
        page.wait_for_timeout(4000)
        if clean(title) not in clean(page.title()):
            return "different car", None
        try:  # enter pincode if a box is shown
            box = page.locator("input[placeholder*='incode' i]").first
            box.fill(PINCODE, timeout=3000)
            box.press("Enter")
            page.wait_for_timeout(3000)
        except Exception:
            print("pincode box not found")
        try:
            button = exact("add to cart")
            page.get_by_text(button).first.click(timeout=5000)
        except Exception:
            return "no add button", None
        page.wait_for_timeout(4000)
        try:
            link_text = exact("go to cart|view cart")
            page.get_by_text(link_text).first.click(timeout=5000)
            page.wait_for_timeout(6000)
        except Exception:
            return "unknown", page.screenshot()
        text = page.inner_text("body").lower()
        bad = ("out of stock", "sold out", "undeliverable", "not deliverable", "cannot be delivered")
        if any(word in text for word in bad):
            return "blocked", None
        status = "ok" if clean(title)[:20] in clean(text) else "unknown"
        return status, page.screenshot()
    finally:
        context.close()


def send_photo(page, image):
    page.request.post(
        f"https://api.telegram.org/bot{TOKEN}/sendPhoto",
        multipart={"chat_id": CHAT, "photo": {"name": "cart.png", "mimeType": "image/png", "buffer": image}},
    )


def main():
    if not (TOKEN and CHAT):
        raise SystemExit("Telegram secrets are missing")
    seen = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    failed = False
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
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
                    warned = seen.setdefault("warned", [])
                    for pid, (title, price, link) in matches.items():
                        if pid in seen[brand]:
                            continue
                        status, image = cart_check(browser, link, title)
                        print(status, title, link)
                        added = status == "ok"
                        if added or pid not in warned:
                            label = "ADDED TO CART OK" if added else "CHECK YOURSELF: " + status
                            send(f"New {brand} ({label}): {title} - Rs {price}\n{link}")
                            if added:
                                seen[brand].append(pid)
                            else:
                                warned.append(pid)
                            if image:
                                send_photo(page, image)
            except Exception as error:
                failed = True
                print(brand, "check failed:", error)
            SEEN_FILE.write_text(json.dumps(seen))
        browser.close()
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
