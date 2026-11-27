# ⚡ Monster-Alarm

Prüft jeden Morgen die Prospekt-Angebote deutscher Supermärkte und Discounter
(Lidl, Aldi, Rewe, Edeka, Kaufland, Penny, Netto, Norma, Globus, Getränkemärkte …,
gebündelt über [marktguru.de](https://www.marktguru.de/)) und schickt dir eine
**Push-Nachricht aufs Handy**, sobald **Monster Energy Ultra White** im Angebot ist.

Das Tool läuft kostenlos über GitHub Actions, dein PC muss also nicht an sein.
Jedes Angebot wird nur **einmal** gemeldet.

Beispiel-Nachricht:

```
⚡ Monster Ultra White im Angebot!
✅ White · Kaufland: 0,99 € statt 1,69 € (24.11.–30.11.)
   Monster Energy – Ultra White, 0,5 l Dose
🤔 versch. Sorten · Rewe: 1,11 € (24.11.–30.11.)
   Monster Energy – versch. Sorten, je 0,5-l-Dose
```

## Einrichtung (ca. 5 Minuten)

1. **ntfy-App installieren**: [Android](https://play.google.com/store/apps/details?id=io.heckel.ntfy) / [iOS](https://apps.apple.com/app/ntfy/id1625396347).
   In der App auf **+** tippen und ein Thema abonnieren, z. B. `monster-weiss-8f3k2q`.
   Nimm einen zufälligen Namen, denn jeder, der den Namen kennt, kann mitlesen.
2. **Thema als Secret hinterlegen**: im GitHub-Repo unter *Settings → Secrets and variables → Actions*
   - Tab **Secrets** → *New repository secret*: `NTFY_TOPIC` = dein Themenname
   - Tab **Variables** → *New repository variable*: `PLZ` = deine Postleitzahl (Angebote sind teils regional)
3. **Workflow auf den Hauptbranch bringen**: geplante Workflows laufen nur vom Default-Branch aus.
4. **Testen**: *Actions → Monster-Alarm → Run workflow*, Haken bei „Nur eine Test-Push-Nachricht senden“.
   Kommt die Nachricht an, ist alles fertig. Einmal ohne Haken starten macht den ersten echten Suchlauf.

## Optionale Einstellungen (Variables)

| Variable     | Bedeutung |
|--------------|-----------|
| `MATCH_MODE` | `loose` (Standard): meldet auch „Monster Energy, versch. Sorten“, denn da ist White meistens dabei (🤔). `strict`: nur Angebote, in denen White/Weiß ausdrücklich steht (✅). |
| `MAX_PRICE`  | Nur melden, wenn die Dose höchstens so viel kostet, z. B. `1.19`. |

## Lokal ausführen

```bash
cd tools/monster-alarm
PLZ=80331 python3 monster_alarm.py --dry-run         # zeigt Treffer, sendet nichts
NTFY_TOPIC=dein-thema python3 monster_alarm.py --test-notify
python3 -m unittest test_monster_alarm               # Tests
```

Nur Python 3.10+, keine zusätzlichen Pakete.

## Gut zu wissen

- Schlägt ein Lauf fehl (z. B. weil Marktguru seine Seite umgebaut hat), schickt dir GitHub
  automatisch eine E-Mail. Du verpasst also nicht unbemerkt Angebote.
- GitHub pausiert geplante Workflows in öffentlichen Repos nach 60 Tagen ohne Commits.
  Dann reicht ein Klick auf *Enable workflow* unter *Actions*.
- Die Angebotsdaten stammen von Marktguru. Das ist keine offizielle Schnittstelle, sie kann sich also ändern.
