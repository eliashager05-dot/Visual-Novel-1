import json
import os
import sys
import tempfile
import unittest
from datetime import date
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent))
import monster_alarm as ma  # noqa: E402

TODAY = date(2026, 11, 27)


def offer(id, desc, price=0.99, shop="Lidl", to="2026-11-30", product="Monster Energy", old=None):
    return {
        "id": id,
        "price": price,
        "oldPrice": old,
        "description": desc,
        "product": {"name": product, "brand": {"name": "Monster"}},
        "advertisers": [{"name": shop}],
        "validityDates": [{"from": "2026-11-24T00:00:00Z", "to": f"{to}T23:59:59Z"}],
    }


OFFERS = [
    offer(1, "Ultra White, 0,5 l Dose", 0.99, "Kaufland", old=1.69),
    offer(2, "versch. Sorten, je 0,5-l-Dose", 1.11, "Rewe"),
    offer(3, "Mango Loco, 0,5 l", 1.05, "Penny"),
    offer(4, "Monster Munch Chips", 1.49, "Edeka", product="Monster Munch"),
    offer(5, "Ultra Weiß 0,5 l", 0.89, "Aldi Süd", to="2026-11-20"),  # abgelaufen
    offer(6, "Ultra White, 0,5 l", 1.39, "Netto"),
]


class MatchTests(unittest.TestCase):
    def test_loose_mode(self):
        got = ma.find_matches(OFFERS, "loose", None, TODAY)
        self.assertEqual([oid for oid, _ in got], ["1", "6", "2"])
        self.assertEqual(got[0][1][0], "white")
        self.assertEqual(got[2][1][0], "generic")

    def test_strict_mode(self):
        got = ma.find_matches(OFFERS, "strict", None, TODAY)
        self.assertEqual([oid for oid, _ in got], ["1", "6"])

    def test_max_price(self):
        got = ma.find_matches(OFFERS, "loose", 1.20, TODAY)
        self.assertEqual([oid for oid, _ in got], ["1", "2"])

    def test_describe(self):
        text = ma.describe(OFFERS[0], "white")
        self.assertIn("Kaufland", text)
        self.assertIn("0,99 €", text)
        self.assertIn("statt 1,69 €", text)
        self.assertIn("24.11.–30.11.", text)

    def test_key_extraction(self):
        html = ('<html><script type="application/json">{"config":{"apiKey":"AAA",'
                '"clientKey":"BBB"}}</script></html>')
        with mock.patch.object(ma, "http_get", return_value=html), mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("MARKTGURU_API_KEY", None)
            self.assertEqual(ma.get_api_keys(), ("AAA", "BBB"))


class EndToEndTests(unittest.TestCase):
    def test_notifies_only_once(self):
        with tempfile.TemporaryDirectory() as d:
            fixture = Path(d, "offers.json")
            fixture.write_text(json.dumps({"results": OFFERS}))
            env = {"STATE_FILE": str(Path(d, "state.json")), "NTFY_TOPIC": "t", "MATCH_MODE": "loose"}
            with mock.patch.dict(os.environ, env), mock.patch.object(ma, "send_ntfy") as send, \
                    mock.patch.object(ma, "_today", return_value=TODAY):
                ma.main(["--fixture", str(fixture)])
                ma.main(["--fixture", str(fixture)])
            self.assertEqual(send.call_count, 1)
            title, message = send.call_args.args[:2]
            self.assertIn("Ultra White", title)
            self.assertIn("Kaufland", message)
            self.assertIn("Rewe", message)


if __name__ == "__main__":
    unittest.main()
