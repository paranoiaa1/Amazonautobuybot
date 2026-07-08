#!/usr/bin/env python3
"""
AmazonAutoBuyBot
================
Watches one or more Amazon products and adds them to the cart (and optionally
places the order) the moment the price drops below a limit you set.

Highlights
----------
* No passwords stored anywhere. You log in once, by hand, in the browser the
  bot opens. The session is remembered in a local Chrome profile, so every
  later run starts already signed in. This also lets you clear 2FA / captcha
  yourself, which a script cannot reliably do.
* Everything is configured in ``config.json`` -- no need to touch the code.
* Resilient price reading (tries several selectors, understands both
  "1.234,56" and "1,234.56" number formats).
* Clear, timestamped logging to the console and to ``autobuy.log``.

Run it with ``python main.py`` (or double-click ``run.bat`` on Windows).
"""

from __future__ import annotations

import json
import logging
import re
import sys
import time
from pathlib import Path

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.common.exceptions import WebDriverException

# --------------------------------------------------------------------------- #
#  Paths & configuration
# --------------------------------------------------------------------------- #
BASE_DIR = Path(__file__).resolve().parent
CONFIG_PATH = BASE_DIR / "config.json"
CONFIG_EXAMPLE_PATH = BASE_DIR / "config.example.json"
PROFILE_DIR = BASE_DIR / "chrome_profile"
LOG_PATH = BASE_DIR / "autobuy.log"

DEFAULT_CONFIG = {
    "domain": "amazon.it",
    "affiliate_tag": "",
    "poll_interval_seconds": 3,
    "headless": False,
    "products": [
        {
            "asin": "B0CX5K5HKC",
            "max_price": 360.0,
            "autocheckout": False,
            "label": "Example product 1",
        },
        {
            "asin": "B07W6GNXZG",
            "max_price": 10.0,
            "autocheckout": False,
            "label": "Example product 2",
        },
    ],
}


def setup_logging() -> logging.Logger:
    logger = logging.getLogger("autobuy")
    logger.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s", "%H:%M:%S")

    console = logging.StreamHandler(sys.stdout)
    console.setFormatter(fmt)
    logger.addHandler(console)

    try:
        file_handler = logging.FileHandler(LOG_PATH, encoding="utf-8")
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s  %(levelname)-7s  %(message)s")
        )
        logger.addHandler(file_handler)
    except OSError:
        pass  # logging to file is a nice-to-have, never fatal

    return logger


log = setup_logging()


def load_config() -> dict:
    """Load config.json, creating a starter file on first run."""
    if not CONFIG_PATH.exists():
        CONFIG_PATH.write_text(
            json.dumps(DEFAULT_CONFIG, indent=2), encoding="utf-8"
        )
        log.warning("No config.json found -- I created one with example products.")
        log.warning("Edit %s with your products, then run me again.", CONFIG_PATH.name)
        sys.exit(0)

    try:
        cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        log.error("Could not read config.json: %s", exc)
        sys.exit(1)

    # Merge defaults so missing keys don't crash us.
    merged = {**DEFAULT_CONFIG, **cfg}
    if not merged.get("products"):
        log.error("config.json has no products to watch.")
        sys.exit(1)
    return merged


# --------------------------------------------------------------------------- #
#  Price parsing
# --------------------------------------------------------------------------- #
def parse_price(text: str | None) -> float | None:
    """
    Turn a formatted price string into a float.

    Handles both European ("1.234,56 EUR") and US ("$1,234.56") notation, as
    well as thousands separators without decimals ("1.234").
    """
    if not text:
        return None
    match = re.search(r"[0-9][0-9.,]*", text)
    if not match:
        return None
    s = match.group(0)
    has_dot, has_comma = "." in s, "," in s

    if has_dot and has_comma:
        # Whichever separator appears last is the decimal separator.
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif has_comma:
        parts = s.split(",")
        # A single comma with 1-2 trailing digits is a decimal; otherwise it's
        # a thousands separator.
        if len(parts) == 2 and len(parts[1]) in (1, 2):
            s = s.replace(",", ".")
        else:
            s = s.replace(",", "")
    elif has_dot:
        parts = s.split(".")
        # "1.234" (3 trailing digits) or several dots => thousands separators.
        if len(parts) > 2 or (len(parts) == 2 and len(parts[1]) == 3):
            s = s.replace(".", "")

    try:
        return float(s)
    except ValueError:
        return None


# --------------------------------------------------------------------------- #
#  Selectors (multiple fallbacks each, tried in order)
# --------------------------------------------------------------------------- #
PRICE_SELECTORS = [
    "#corePriceDisplay_desktop_feature_div .a-price .a-offscreen",
    "#corePrice_feature_div .a-price .a-offscreen",
    "#aod-price-0 .a-offscreen",
    "#price_inside_buybox",
    "#priceblock_ourprice",
    "#priceblock_dealprice",
    ".a-price .a-offscreen",
]

ADD_TO_CART_SELECTORS = [
    "#add-to-cart-button",
    "input[name='submit.add-to-cart']",
    "#aod-pinned-offer input[name='submit.addToCart']",
    "#buy-now-button",
]

PROCEED_TO_CHECKOUT_SELECTORS = [
    "input[name='proceedToRetailCheckout']",
    "#sc-buy-box-ptc-button input",
    "#hlb-ptc-btn-native",
    "a[href*='checkout']",
]

PLACE_ORDER_SELECTORS = [
    "#submitOrderButtonId input",
    "#placeYourOrder",
    "input[name='placeYourOrder1']",
    "#bottomSubmitOrderButtonId input",
    "#placeOrder",
]


# --------------------------------------------------------------------------- #
#  The bot
# --------------------------------------------------------------------------- #
class AutoBuyBot:
    def __init__(self, config: dict):
        self.cfg = config
        self.domain = config["domain"].lstrip("www.")
        self.tag = config.get("affiliate_tag", "")
        self.interval = max(1, int(config.get("poll_interval_seconds", 3)))
        self.driver: webdriver.Chrome | None = None

    # ---- browser lifecycle ------------------------------------------------ #
    def start_browser(self, headless: bool) -> None:
        options = Options()
        options.add_argument(f"--user-data-dir={PROFILE_DIR}")
        options.add_argument("--disable-blink-features=AutomationControlled")
        options.add_argument("--disable-notifications")
        options.add_argument("--start-maximized")
        options.add_experimental_option("excludeSwitches", ["enable-automation"])
        options.add_experimental_option("useAutomationExtension", False)
        if headless:
            options.add_argument("--headless=new")
            options.add_argument("--window-size=1920,1080")

        self.driver = webdriver.Chrome(options=options)
        # Hide the most obvious "I'm a bot" signal.
        try:
            self.driver.execute_cdp_cmd(
                "Page.addScriptToEvaluateOnNewDocument",
                {
                    "source": "Object.defineProperty(navigator,'webdriver',"
                    "{get:()=>undefined})"
                },
            )
        except WebDriverException:
            pass

    def stop_browser(self) -> None:
        if self.driver:
            try:
                self.driver.quit()
            except WebDriverException:
                pass
            self.driver = None

    # ---- helpers ---------------------------------------------------------- #
    def _first_element(self, selectors):
        """Return the first visible element matching any CSS selector, or None."""
        for sel in selectors:
            for el in self.driver.find_elements(By.CSS_SELECTOR, sel):
                if el.is_displayed():
                    return el
        return None

    def product_url(self, asin: str) -> str:
        url = f"https://www.{self.domain}/dp/{asin}"
        if self.tag:
            url += f"?tag={self.tag}"
        return url

    # ---- login ------------------------------------------------------------ #
    def is_logged_in(self) -> bool:
        """The 'Your Account' page redirects to sign-in when logged out."""
        self.driver.get(f"https://www.{self.domain}/gp/css/homepage.html")
        time.sleep(2)
        url = self.driver.current_url
        return "/ap/signin" not in url and "/ap/" not in url

    def ensure_logged_in(self) -> None:
        if self.is_logged_in():
            log.info("Already signed in (using saved browser session).")
            return

        log.warning("=" * 60)
        log.warning("  Please LOG IN in the Chrome window that just opened.")
        log.warning("  Complete any 2FA / captcha yourself.")
        log.warning("  Your session will be remembered for next time.")
        log.warning("=" * 60)
        self.driver.get(f"https://www.{self.domain}/ap/signin")

        # Wait (up to ~5 min) until the account page stops redirecting to login.
        for _ in range(150):
            time.sleep(2)
            if self.is_logged_in():
                log.info("Login detected -- thank you. Starting to watch prices.")
                return
        log.error("Timed out waiting for login. Exiting.")
        sys.exit(1)

    # ---- price checking & buying ------------------------------------------ #
    def read_price(self) -> float | None:
        # NOTE: the ".a-offscreen" price is intentionally rendered off-screen
        # (it's the accessibility price), so we must NOT filter by visibility
        # here -- we read textContent from the first selector that parses.
        for sel in PRICE_SELECTORS:
            for el in self.driver.find_elements(By.CSS_SELECTOR, sel):
                price = parse_price(el.get_attribute("textContent"))
                if price is not None:
                    return price
        return None

    def _click_first(self, selectors, what: str) -> bool:
        el = self._first_element(selectors)
        if el is None:
            log.error("Could not find the '%s' button.", what)
            return False
        try:
            el.click()
        except WebDriverException:
            self.driver.execute_script("arguments[0].click();", el)
        time.sleep(1.5)
        return True

    def buy(self, product: dict, price: float) -> bool:
        label = product.get("label") or product["asin"]
        log.info("PRICE DROP on '%s' at %.2f -- attempting to buy!", label, price)

        if not self._click_first(ADD_TO_CART_SELECTORS, "Add to Cart"):
            return False
        log.info("Added to cart.")

        self.driver.get(f"https://www.{self.domain}/gp/cart/view.html")
        time.sleep(1.5)
        if not self._click_first(PROCEED_TO_CHECKOUT_SELECTORS, "Proceed to Checkout"):
            return False
        log.info("Proceeded to checkout.")

        if product.get("autocheckout"):
            if self._click_first(PLACE_ORDER_SELECTORS, "Place Order"):
                self._alert("ORDER PLACED for '%s' at %.2f!" % (label, price))
                return True
            log.error("Reached checkout but could not place the order.")
            return False

        self._alert(
            "'%s' is in your cart at %.2f. Autocheckout is OFF -- "
            "finish the order yourself." % (label, price)
        )
        return True

    @staticmethod
    def _alert(message: str) -> None:
        log.info("*" * 60)
        log.info("  %s", message)
        log.info("*" * 60)
        try:  # audible beep on Windows; harmless elsewhere
            import winsound

            for _ in range(3):
                winsound.Beep(880, 250)
        except Exception:
            print("\a", end="", flush=True)

    # ---- main loop -------------------------------------------------------- #
    def run(self) -> None:
        products = self.cfg["products"]
        done: set[str] = set()  # ASINs we've already bought

        log.info("Watching %d product(s) every %ds. Press Ctrl+C to stop.",
                 len(products), self.interval)

        while len(done) < len(products):
            for product in products:
                asin = product["asin"]
                if asin in done:
                    continue
                label = product.get("label") or asin
                try:
                    self.driver.get(self.product_url(asin))
                    time.sleep(1.5)
                    price = self.read_price()

                    if price is None:
                        log.warning("[%s] Could not read a price (out of stock / "
                                    "layout changed). Retrying next cycle.", label)
                    elif price <= product["max_price"]:
                        if self.buy(product, price):
                            done.add(asin)
                    else:
                        log.info("[%s] %.2f  (waiting for <= %.2f)",
                                 label, price, product["max_price"])
                except WebDriverException as exc:
                    log.warning("[%s] Browser error: %s", label, str(exc).split("\n")[0])

                time.sleep(self.interval)

        log.info("All watched products handled. Done.")


# --------------------------------------------------------------------------- #
#  Entry point
# --------------------------------------------------------------------------- #
def main() -> None:
    config = load_config()
    bot = AutoBuyBot(config)

    # First login must be visible so you can type credentials / 2FA.
    # After that, saved sessions let it run headless if you configured it.
    headless_ok = bool(config.get("headless")) and PROFILE_DIR.exists()

    try:
        bot.start_browser(headless=False if not headless_ok else True)
        bot.ensure_logged_in()
        bot.run()
    except KeyboardInterrupt:
        log.info("Stopped by user.")
    finally:
        bot.stop_browser()


if __name__ == "__main__":
    main()
