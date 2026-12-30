"""Keeps an hourly list of available cars and alerts for cars not on it."""
import json
import os
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

from playwright.sync_api import sync_playwright

PAGES = {
    "Hot Wheels": "https://www.firstcry.com/hot-wheels/5/0/113",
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
    time.sleep(3)


def pincode_state(browser, device):
    """Enter the pincode on the home page and return the saved cookies."""
    context = browser.new_context(**device)
    page = context.new_page()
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
    state = context.storage_state()
    context.close()
    return state


def price_filter(page):
    try:
        option = page.get_by_text(re.compile(r"^\s*0 to 250")).first
        option.wait_for(state="attached", timeout=10000)
        option.evaluate("element => element.click()")
        page.wait_for_timeout(8000)
        print("price filter 0 to 250 clicked, items", item_count(page))
    except Exception:
        print("price filter not found")


def item_count(page):
    match = re.search(r"\((\d+)\s*Items?\)", page.inner_text("body"), re.I)
    return int(match.group(1)) if match else None


def hide_out_of_stock(page):
    before = item_count(page)
    option = page.get_by_text(re.compile("exclude out of stock", re.I)).first
    option.wait_for(state="attached", timeout=20000)
    option.evaluate("element => element.click()")
    page.wait_for_timeout(8000)
    after = item_count(page)
    print("out-of-stock filter: items before", before, "after", after)
    return bool(before and after and after < before)


def fetch_cars(page, url):
    """Return ({id: [title, price, link]}, filter_confirmed)."""
    page.goto(url, wait_until="domcontentloaded", timeout=60000)
    page.wait_for_selector("a[href*='/product-detail']", state="attached", timeout=30000)
    page.wait_for_timeout(5000)
    confirmed = hide_out_of_stock(page)
    price_filter(page)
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
        "els => els.filter(a => a.getClientRects().length).map(a => [a.href, a.title, a.textContent.trim()])",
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
    cars = {
        p: [t, prices[p], h]
        for p, (t, h) in titles.items()
        if p in prices and prices[p] < MAX_PRICE and not SKIP.search(t)
    }
    return cars, confirmed


def main():
    if not (TOKEN and CHAT):
        raise SystemExit("Telegram secrets are missing")
    data = json.loads(SEEN_FILE.read_text()) if SEEN_FILE.exists() else {}
    hourly = data.setdefault("hourly", {})
    failed = False
    with sync_playwright() as p:
        browser = p.chromium.launch()
        state = pincode_state(browser, p.devices["iPhone 13"])
        page = browser.new_page(viewport={"width": 1366, "height": 900}, storage_state=state)
        for brand, url in PAGES.items():
            try:
                cars, confirmed = fetch_cars(page, url)
                print(brand, len(cars), "available cars under", MAX_PRICE)
                if not cars:
                    raise RuntimeError("no cars read")
                note = "" if confirmed else " (stock not verified)"
                saved = hourly.get(brand)
                if saved:  # alert anything not on the hourly list
                    for pid, (title, price, link) in cars.items():
                        if pid not in saved["ids"]:
                            send(f"New {brand}{note}: {title} - Rs {price}\n{link}")
                            saved["ids"].append(pid)
                if not saved or time.time() - saved["time"] >= 3600:
                    hourly[brand] = {"time": time.time(), "ids": list(cars)}
            except Exception as error:
                failed = True
                print(brand, "check failed:", error)
            SEEN_FILE.write_text(json.dumps(data))
        browser.close()
    if failed:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
