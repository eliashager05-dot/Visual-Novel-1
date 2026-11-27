#!/usr/bin/env python3
"""Monster-Alarm: durchsucht deutsche Supermarkt-Prospekte (über Marktguru, das
Angebote von Lidl, Aldi, Rewe, Edeka, Kaufland, Penny, Netto u.v.m. bündelt)
nach Monster Energy Ultra White und schickt eine Push-Nachricht über ntfy.

Nur Python-Standardbibliothek, keine Abhängigkeiten.

Umgebungsvariablen:
  NTFY_TOPIC     (Pflicht zum Senden) Name deines ntfy-Themas, z.B. "monster-x7k2p9"
  NTFY_SERVER    ntfy-Server, Standard https://ntfy.sh
  NTFY_TOKEN     optionaler Zugriffstoken, falls dein ntfy-Thema geschützt ist
  PLZ            Postleitzahl für regionale Angebote, Standard 10115
  MATCH_MODE     "loose" (Standard): auch "Monster Energy, versch. Sorten" melden
                 "strict": nur Angebote, in denen White/Weiß ausdrücklich steht
  MAX_PRICE      optional: nur melden, wenn der Preis pro Dose <= diesem Wert ist (z.B. 1.29)
  QUERIES        optionale, kommagetrennte Suchbegriffe
  STATE_FILE     Datei für bereits gemeldete Angebote, Standard state.json neben diesem Skript
  MARKTGURU_API_KEY / MARKTGURU_CLIENT_KEY   optional, sonst automatisch von marktguru.de gelesen
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

HOME_URL = "https://www.marktguru.de/"
SEARCH_URL = "https://api.marktguru.de/api/v1/offers/search"
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
DEFAULT_QUERIES = ["monster energy", "monster ultra", "monster white"]

WHITE_RE = re.compile(r"(white|wei(ß|ss))", re.I)
ENERGY_RE = re.compile(r"(energy|ultra|drink)", re.I)
GENERIC_RE = re.compile(r"(sorten|sortiert|versch\.|verschiedene|diverse)", re.I)
# Andere Produkte mit "Monster" im Namen, die nichts mit dem Energy Drink zu tun haben.
NOT_DRINK_RE = re.compile(
    r"(munch|monster\s*high|truck|jam|hunter|cookie|krümel|monsterbacke|plüsch|puppe|lego)",
    re.I,
)


# --------------------------------------------------------------------------- HTTP

def http_get(url: str, headers: dict[str, str] | None = None) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, **(headers or {})})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _find_key(obj, name: str):
    """Sucht rekursiv nach einem Schlüssel in verschachteltem JSON."""
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == name and isinstance(v, str) and v:
                return v
            found = _find_key(v, name)
            if found:
                return found
    elif isinstance(obj, list):
        for v in obj:
            found = _find_key(v, name)
            if found:
                return found
    return None


def get_api_keys() -> tuple[str, str]:
    api_key = os.environ.get("MARKTGURU_API_KEY")
    client_key = os.environ.get("MARKTGURU_CLIENT_KEY")
    if api_key and client_key:
        return api_key, client_key

    html = http_get(HOME_URL)
    # Die Webseite liefert ihre Konfiguration (inkl. öffentlicher API-Schlüssel) als JSON-Script.
    for m in re.finditer(r"<script[^>]*application/json[^>]*>(.*?)</script>", html, re.S):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        a, c = _find_key(data, "apiKey"), _find_key(data, "clientKey")
        if a and c:
            return a, c

    a = re.search(r'"apiKey"\s*:\s*"([^"]+)"', html)
    c = re.search(r'"clientKey"\s*:\s*"([^"]+)"', html)
    if a and c:
        return a.group(1), c.group(1)
    raise RuntimeError(
        "Konnte die API-Schlüssel nicht auf marktguru.de finden – die Seite hat sich "
        "vermutlich geändert. Setze MARKTGURU_API_KEY und MARKTGURU_CLIENT_KEY manuell."
    )


def search_offers(query: str, plz: str, keys: tuple[str, str]) -> list[dict]:
    params = urllib.parse.urlencode(
        {"as": "web", "limit": 100, "offset": 0, "q": query, "zipCode": plz}
    )
    body = http_get(
        f"{SEARCH_URL}?{params}",
        headers={"x-apikey": keys[0], "x-clientkey": keys[1], "Accept": "application/json"},
    )
    data = json.loads(body)
    return data.get("results") or data.get("offers") or []


# --------------------------------------------------------------------------- Auswertung

def _strings(*values) -> list[str]:
    out = []
    for v in values:
        if isinstance(v, str):
            out.append(v)
        elif isinstance(v, dict):
            out.extend(_strings(v.get("name"), v.get("description"), v.get("brand")))
    return out


def offer_text(o: dict) -> str:
    product = o.get("product") or {}
    parts = _strings(
        o.get("brand"),
        product.get("brand") if isinstance(product, dict) else None,
        product,
        o.get("title"),
        o.get("name"),
        o.get("description"),
    )
    # Doppelte/überlappende Teile weglassen ("Monster" + "Monster Energy" -> "Monster Energy")
    kept: list[str] = []
    for p in (p.strip() for p in parts):
        if not p or any(p.lower() in k.lower() for k in kept):
            continue
        kept = [k for k in kept if k.lower() not in p.lower()] + [p]
    return " – ".join(kept)


def retailers(o: dict) -> str:
    names = [a.get("name") for a in (o.get("advertisers") or []) if isinstance(a, dict)]
    if not names and isinstance(o.get("retailer"), dict):
        names = [o["retailer"].get("name")]
    return ", ".join(n for n in names if n) or "Unbekannter Markt"


def _parse_date(s) -> date | None:
    if not isinstance(s, str) or len(s) < 10:
        return None
    try:
        return date.fromisoformat(s[:10])
    except ValueError:
        return None


def validity(o: dict) -> tuple[date | None, date | None]:
    dates = o.get("validityDates") or []
    if dates and isinstance(dates[0], dict):
        return _parse_date(dates[0].get("from")), _parse_date(dates[-1].get("to"))
    return _parse_date(o.get("validFrom")), _parse_date(o.get("validTo"))


def classify(o: dict, mode: str) -> str | None:
    """Gibt "white", "generic" oder None zurück."""
    text = offer_text(o)
    if "monster" not in text.lower() or NOT_DRINK_RE.search(text):
        return None
    if WHITE_RE.search(text):
        return "white"
    if mode == "loose" and ENERGY_RE.search(text) and GENERIC_RE.search(text):
        return "generic"
    return None


def fmt_price(p) -> str:
    return f"{p:.2f} €".replace(".", ",") if isinstance(p, (int, float)) else "?"


def describe(o: dict, kind: str) -> str:
    start, end = validity(o)
    when = ""
    if start and end:
        when = f" ({start:%d.%m.}–{end:%d.%m.})"
    elif end:
        when = f" (bis {end:%d.%m.})"
    old = f" statt {fmt_price(o.get('oldPrice'))}" if o.get("oldPrice") else ""
    name = (offer_text(o) or "Monster").strip()
    if len(name) > 80:
        name = name[:77] + "…"
    tag = "✅ White" if kind == "white" else "🤔 versch. Sorten"
    return f"{tag} · {retailers(o)}: {fmt_price(o.get('price'))}{old}{when}\n   {name}"


def find_matches(offers: list[dict], mode: str, max_price: float | None, today: date):
    matches = {}
    for o in offers:
        oid = str(o.get("id") or "")
        if not oid or oid in matches:
            continue
        kind = classify(o, mode)
        if not kind:
            continue
        _, end = validity(o)
        if end and end < today:
            continue
        price = o.get("price")
        if max_price is not None and isinstance(price, (int, float)) and price > max_price:
            continue
        matches[oid] = (kind, o)
    # Ausdrückliche White-Treffer zuerst, dann nach Preis
    return sorted(
        matches.items(),
        key=lambda kv: (kv[1][0] != "white", kv[1][1].get("price") or 99),
    )


# --------------------------------------------------------------------------- State & Push

def load_state(path: Path) -> dict[str, str]:
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return {}


def save_state(path: Path, state: dict[str, str], today: date) -> None:
    cutoff = (today - timedelta(days=60)).isoformat()
    pruned = {k: v for k, v in state.items() if v >= cutoff}
    path.write_text(json.dumps(pruned, indent=2, sort_keys=True))


def send_ntfy(title: str, message: str, priority: int = 4) -> None:
    topic = os.environ.get("NTFY_TOPIC")
    if not topic:
        raise RuntimeError("NTFY_TOPIC ist nicht gesetzt – wohin soll die Nachricht?")
    server = os.environ.get("NTFY_SERVER", "https://ntfy.sh").rstrip("/")
    payload = {
        "topic": topic,
        "title": title,
        "message": message,
        "tags": ["zap"],
        "priority": priority,
        "click": "https://www.marktguru.de/",
    }
    headers = {"Content-Type": "application/json", "User-Agent": "monster-alarm"}
    if os.environ.get("NTFY_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['NTFY_TOKEN']}"
    req = urllib.request.Request(
        server + "/", data=json.dumps(payload).encode(), headers=headers, method="POST"
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()


# --------------------------------------------------------------------------- Main

def _today() -> date:
    return datetime.now(timezone.utc).date()


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="nur ausgeben, nichts senden/speichern")
    ap.add_argument("--fixture", help="Angebote aus einer JSON-Datei statt von der API lesen")
    ap.add_argument("--test-notify", action="store_true", help="nur eine Test-Push-Nachricht senden")
    ap.add_argument("--all", action="store_true", help="auch bereits gemeldete Angebote erneut melden")
    args = ap.parse_args(argv)

    if args.test_notify:
        send_ntfy("Monster-Alarm ist eingerichtet ⚡", "Test erfolgreich – du bekommst hier Bescheid, "
                  "sobald Monster Ultra White im Angebot ist.", priority=3)
        print("Test-Nachricht gesendet.")
        return 0

    today = _today()
    mode = (os.environ.get("MATCH_MODE") or "loose").strip().lower()
    max_price = float(os.environ["MAX_PRICE"].replace(",", ".")) if os.environ.get("MAX_PRICE") else None
    plz = (os.environ.get("PLZ") or "10115").strip()
    queries = [q.strip() for q in (os.environ.get("QUERIES") or "").split(",") if q.strip()] or DEFAULT_QUERIES
    state_path = Path(os.environ.get("STATE_FILE") or Path(__file__).with_name("state.json"))

    offers: list[dict] = []
    if args.fixture:
        data = json.loads(Path(args.fixture).read_text())
        offers = data.get("results", data) if isinstance(data, dict) else data
    else:
        keys = get_api_keys()
        for q in queries:
            try:
                found = search_offers(q, plz, keys)
            except urllib.error.HTTPError as e:
                print(f"Suche '{q}' fehlgeschlagen: HTTP {e.code}", file=sys.stderr)
                continue
            print(f"Suche '{q}' (PLZ {plz}): {len(found)} Angebote")
            offers.extend(found)

    matches = find_matches(offers, mode, max_price, today)
    state = {} if args.all else load_state(state_path)
    new = [(oid, kind, o) for oid, (kind, o) in matches if oid not in state]

    print(f"{len(matches)} passende Angebote, davon {len(new)} neu.")
    for _, (kind, o) in matches:
        print(" -", describe(o, kind).replace("\n   ", " | "))

    if not new:
        return 0

    has_white = any(kind == "white" for _, kind, _ in new)
    title = "⚡ Monster Ultra White im Angebot!" if has_white else "⚡ Monster im Angebot (evtl. auch White)"
    message = "\n".join(describe(o, kind) for _, kind, o in new)

    if args.dry_run:
        print("\n[dry-run] Würde senden:\n" + title + "\n" + message)
        return 0

    send_ntfy(title, message, priority=4 if has_white else 3)
    print("Push-Nachricht gesendet.")
    for oid, _, o in new:
        _, end = validity(o)
        state[oid] = (end or today).isoformat()
    save_state(state_path, state, today)
    return 0


if __name__ == "__main__":
    sys.exit(main())
