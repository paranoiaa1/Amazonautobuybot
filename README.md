# AmazonAutoBuyBot

Watches one or more Amazon products and adds them to your cart — and optionally
places the order — the instant the price drops below a limit you choose. Handy
for catching restocks, lightning deals, and price mistakes.

## What makes this version easy

- **No passwords in files.** You log in once, by hand, in the browser the bot
  opens. The session is saved locally, so future runs start already signed in.
  This also means **2FA and captchas just work** — you clear them yourself.
- **All settings live in `config.json`.** You never edit the code.
- **Resilient.** It tries several price selectors, understands both `1.234,56`
  and `1,234.56` number formats, and keeps going if a page hiccups.
- **Logs** everything to the console and to `autobuy.log`, and beeps when it buys.

---

## Quick start (Windows)

1. **Double-click `run.bat`.**
   The first run builds a virtual environment and installs dependencies
   automatically, then starts the bot.
2. On the very first run it creates a `config.json` for you and exits — **edit
   that file** (see below), then run `run.bat` again.
3. A Chrome window opens. **Log in to Amazon** (do any 2FA). The bot waits for
   you, then starts watching prices. Next time, you're already logged in.

### Manual start (any OS)

```bash
pip install -r requirements.txt
python main.py
```

---

## Configuring `config.json`

```jsonc
{
  "domain": "amazon.it",          // amazon.com, amazon.co.uk, amazon.de, ...
  "affiliate_tag": "",            // optional
  "poll_interval_seconds": 3,     // how often to re-check each product
  "headless": false,              // true = no visible window (only AFTER first login)
  "products": [
    {
      "asin": "B0CX5K5HKC",       // the product's ASIN (find it in the URL)
      "max_price": 360.0,         // buy if price <= this
      "autocheckout": false,      // false = stop at cart; true = actually place the order
      "label": "Nintendo Switch"  // a friendly name for the logs
    }
  ]
}
```

- **`autocheckout: false`** (recommended to start): the bot adds the item to
  your cart and takes you to checkout, then **you** confirm the order. Much
  safer while you're testing.
- **`autocheckout: true`**: the bot places the order by itself. Make sure your
  default address and payment method are correct on Amazon first.

To reset your saved login, delete the `chrome_profile/` folder.

---

## ⚠️ Please read before using

Automated purchasing is **against Amazon's Conditions of Use**. Accounts that
run buying scripts — especially against pricing-error listings — are routinely
suspended and their orders cancelled. Use this on **your own account, at your
own risk**, and start with `autocheckout: false`. This tool is provided for
educational purposes.

## Dependencies

- Python 3.9+
- Google Chrome (Selenium 4 downloads the matching driver automatically)

## License

MIT — see [LICENSE](LICENSE).
