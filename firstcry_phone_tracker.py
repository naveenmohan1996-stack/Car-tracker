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
    page.wait_for_selector("a[href*='/product-detail']
