#!/usr/bin/env python3
"""Messaggio del mattino: seduta del giorno con i carichi suggeriti.

Legge allenamenti e routine da Hevy (solo GET), applica le regole di ciclo.py
e invia il messaggio su Telegram. Se il calcolo fallisce, manda su Telegram
una riga con il motivo. Nessun modello linguistico, solo libreria standard.

Uso:
    python agent/morning.py                 # calcola e invia
    python agent/morning.py --dry-run       # stampa senza inviare
    python agent/morning.py --dry-run --fixture prova.json --today 2026-11-30
"""

import argparse
import datetime as dt
import json
import math
import os
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SCHEDA_PATH = os.path.join(HERE, "scheda.json")

HEVY_HOST = "api.hevyapp.com"
TELEGRAM_HOST = "api.telegram.org"
ALLOWED_HOSTS = {HEVY_HOST, TELEGRAM_HOST}

MAX_PAGES = 10  # 10 pagine x 10 allenamenti: storico più che sufficiente
MAX_CHARS = 3500
WEEKDAYS = ["lunedì", "martedì", "mercoledì", "giovedì", "venerdì", "sabato", "domenica"]


# --------------------------------------------------------------------------
# Fuso orario
# --------------------------------------------------------------------------

def _rome_tz():
    try:
        from zoneinfo import ZoneInfo
        return ZoneInfo("Europe/Rome")
    except Exception:
        return None


ROME = _rome_tz()


def _last_sunday(year, month):
    d = dt.date(year, month, 31 if month in (3, 10) else 30)
    return d - dt.timedelta(days=(d.weekday() - 6) % 7)


def to_rome(ts):
    """Converte un orario ISO di Hevy (UTC) in Europe/Rome."""
    t = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
    if t.tzinfo is None:
        t = t.replace(tzinfo=dt.timezone.utc)
    if ROME is not None:
        return t.astimezone(ROME)
    # Ripiego senza tzdata: CEST dall'ultima domenica di marzo a quella di ottobre (01:00 UTC).
    u = t.astimezone(dt.timezone.utc)
    start = dt.datetime.combine(_last_sunday(u.year, 3), dt.time(1), dt.timezone.utc)
    end = dt.datetime.combine(_last_sunday(u.year, 10), dt.time(1), dt.timezone.utc)
    offset = 2 if start <= u < end else 1
    return u.astimezone(dt.timezone(dt.timedelta(hours=offset)))


def today_rome():
    return to_rome(dt.datetime.now(dt.timezone.utc).isoformat()).date()


# --------------------------------------------------------------------------
# Rete: solo api.hevyapp.com (GET) e api.telegram.org (sendMessage)
# --------------------------------------------------------------------------

class FetchError(Exception):
    pass


def _check_host(url):
    host = urllib.parse.urlsplit(url).hostname
    if host not in ALLOWED_HOSTS:
        raise FetchError("host non consentito: %s" % host)


def hevy_get(path, params):
    """Unica funzione che parla con Hevy: costruisce solo richieste GET.
    La chiave API è aggiunta dal proxy, lo script non la gestisce."""
    url = "https://%s%s?%s" % (HEVY_HOST, path, urllib.parse.urlencode(params))
    _check_host(url)
    req = urllib.request.Request(url, method="GET", headers={"Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise FetchError("Hevy ha risposto HTTP %s su %s" % (e.code, path))
    except urllib.error.URLError as e:
        raise FetchError("Hevy non raggiungibile: %s" % e.reason)


def fetch_workouts():
    workouts = []
    page, page_count = 1, 1
    while page <= page_count and page <= MAX_PAGES:
        data = hevy_get("/v1/workouts", {"page": page, "pageSize": 10})
        workouts.extend(data.get("workouts", []))
        page_count = int(data.get("page_count", 1) or 1)
        page += 1
    return workouts


def fetch_routines():
    routines = []
    page, page_count = 1, 1
    while page <= page_count and page <= MAX_PAGES:
        data = hevy_get("/v1/routines", {"page": page, "pageSize": 10})
        routines.extend(data.get("routines", []))
        page_count = int(data.get("page_count", 1) or 1)
        page += 1
    return routines


def telegram_send(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "")
    if not token or not chat_id:
        raise FetchError("TELEGRAM_BOT_TOKEN o TELEGRAM_CHAT_ID mancanti nell'ambiente")
    url = "https://%s/bot%s/sendMessage" % (TELEGRAM_HOST, token)
    _check_host(url)
    body = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "disable_web_page_preview": "true",
    }).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        # Mai riportare l'URL: contiene il token.
        raise FetchError("Telegram ha risposto HTTP %s" % e.code)
    except urllib.error.URLError as e:
        raise FetchError("Telegram non raggiungibile: %s" % str(e.reason).replace(token, "***"))
    if not data.get("ok"):
        raise FetchError("Telegram: invio non riuscito (%s)" % data.get("description", "?"))
    return data.get("result", {}).get("message_id")


# --------------------------------------------------------------------------
# Utilità usate da ciclo.py ed export_coach.py
# --------------------------------------------------------------------------

def norm(title):
    return " ".join((title or "").lower().split())


def ignored_workout(w, scheda):
    """Allenamenti fuori dal calcolo: core (titolo che inizia per...) e sedute
    ricostruite a posteriori (titolo che contiene...)."""
    title = norm(w.get("title"))
    return (any(title.startswith(norm(k)) for k in scheda.get("ignore_workout_titles_starting_with", []))
            or any(norm(k) in title for k in scheda.get("ignore_workout_titles_containing", [])))


def _w(s):
    return float(s.get("weight_kg") or 0)


def round_step(x, step):
    if not step:
        return round(x * 2) / 2
    n = x / step
    k = math.floor(n)
    if n - k > 0.5 + 1e-9:
        k += 1
    return k * step


def fmt_num(x):
    if x is None:
        return "?"
    x = round(float(x), 2)
    s = ("%d" % x) if x == int(x) else ("%g" % x)
    return s.replace(".", ",")


# --------------------------------------------------------------------------

def load_scheda(path=SCHEDA_PATH):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _deliver(msg, args):
    if args.prova:
        msg = "[PROVA] " + msg
    if args.dry_run:
        print(msg)
        print("\n[dry run: %d caratteri, non inviato]" % len(msg))
        return 0
    message_id = telegram_send(msg)
    print("OK: messaggio inviato (%d caratteri, message_id %s)" % (len(msg), message_id))
    return 0


def _redact(text):
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    return text.replace(token, "***") if token else text


def notify_error(reason, args):
    """Se il messaggio non si può calcolare, avvisa Luca con una riga su Telegram
    (non in dry run). Nessun dato sensibile: solo il motivo, già ripulito."""
    if args.dry_run:
        return
    text = "Messaggio del mattino non calcolato: %s. Riprovo domani alle 07:54." % reason
    if args.prova:
        text = "[PROVA] " + text
    try:
        telegram_send(text)
        print("Avviso di errore inviato su Telegram.", file=sys.stderr)
    except FetchError as e:
        print("ERRORE: anche l'avviso su Telegram non è partito: %s" % _redact(str(e)), file=sys.stderr)


def build(args):
    """Calcola il messaggio: la scheda sono le routine della cartella Hevy (ciclo.py)."""
    import ciclo
    scheda = load_scheda()
    today = dt.date.fromisoformat(args.today) if args.today else today_rome()
    if args.fixture:
        with open(args.fixture, encoding="utf-8") as f:
            fixture = json.load(f)
        workouts, routines = fixture["workouts"], fixture["routines"]
    else:
        workouts, routines = fetch_workouts(), fetch_routines()
    return ciclo.build_message(workouts, routines, scheda, today)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="stampa il messaggio senza inviarlo")
    ap.add_argument("--fixture", help="file JSON con allenamenti e routine di prova (al posto di Hevy)")
    ap.add_argument("--today", help="data di riferimento AAAA-MM-GG (default: oggi, Europe/Rome)")
    ap.add_argument("--prova", action="store_true", help="aggiunge [PROVA] all'inizio del messaggio")
    args = ap.parse_args(argv)

    try:
        msg = build(args)
    except FetchError as e:
        reason = _redact(str(e))
        print("ERRORE: %s" % reason, file=sys.stderr)
        notify_error(reason, args)
        return 1
    except Exception as e:  # nessun traceback: potrebbe contenere dati sensibili
        reason = _redact("%s: %s" % (type(e).__name__, e))
        print("ERRORE imprevisto: " + reason, file=sys.stderr)
        notify_error("errore imprevisto (%s)" % reason, args)
        return 1
    try:
        return _deliver(msg, args)
    except FetchError as e:
        print("ERRORE: %s" % _redact(str(e)), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
