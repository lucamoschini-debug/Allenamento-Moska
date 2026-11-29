#!/usr/bin/env python3
"""Messaggio del mattino: prossima seduta della scheda con i carichi suggeriti.

Legge gli allenamenti da Hevy (solo GET), applica regole deterministiche e
invia il messaggio su Telegram. Nessun modello linguistico, solo libreria
standard.

Uso:
    python agent/morning.py                 # calcola e invia
    python agent/morning.py --dry-run       # stampa senza inviare
    python agent/morning.py --dry-run --fixture agent/tests/fixture_workouts.json --today 2026-10-11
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
TARATURA = "taratura: scegli un carico con RPE 7-8 (2-3 ripetizioni in riserva)"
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
# Riconoscimento sedute
# --------------------------------------------------------------------------

def norm(title):
    return " ".join((title or "").lower().split())


def session_titles(scheda):
    """{seduta: set di titoli normalizzati (scheda + legacy)}"""
    out = {}
    for name, s in scheda["sessions"].items():
        titles = set(norm(t) for t in s.get("legacy_titles", []))
        for ex in s["exercises"]:
            titles.update(norm(t) for t in ex.get("hevy_titles", []))
        out[name] = titles
    return out


def known_titles(scheda):
    k = set()
    for t in session_titles(scheda).values():
        k |= t
    return k


def workout_titles(workout, scheda):
    ignore = set(norm(t) for t in scheda.get("ignore_titles", []))
    return [e.get("title", "") for e in workout.get("exercises", []) if norm(e.get("title")) not in ignore]


def next_in_rotation(scheda, name):
    rot = scheda["rotation"]
    return rot[(rot.index(name) + 1) % len(rot)]


def ignored_workout(w, scheda):
    """Allenamenti fuori dal calcolo: core (titolo che inizia per...) e sedute
    ricostruite a posteriori (titolo che contiene...)."""
    title = norm(w.get("title"))
    return (any(title.startswith(norm(k)) for k in scheda.get("ignore_workout_titles_starting_with", []))
            or any(norm(k) in title for k in scheda.get("ignore_workout_titles_containing", [])))


def total_from(exercise):
    """Data da cui in Hevy c'è il totale dei due manubri (None se mai).
    hevy_total: true = tutto lo storico."""
    if exercise.get("hevy_total"):
        return dt.date.min
    if exercise.get("hevy_total_from"):
        return dt.date.fromisoformat(exercise["hevy_total_from"])
    return None


def classify(workouts, scheda):
    """Assegna una seduta a ogni allenamento (ordine cronologico).

    Punteggio = numero di esercizi registrati che compaiono negli hevy_titles
    della seduta (legacy compresi). A parità vince la seduta attesa in
    rotazione dopo la precedente riconosciuta, poi l'ordine della rotazione.
    """
    st = session_titles(scheda)
    rot = scheda["rotation"]
    result = []
    prev = None
    workouts = [w for w in workouts if not ignored_workout(w, scheda)]
    for w in sorted(workouts, key=lambda w: w["start_time"]):
        titles = set(norm(t) for t in workout_titles(w, scheda))
        scores = {name: len(titles & st[name]) for name in rot}
        best = max(scores.values()) if scores else 0
        label = None
        if best > 0:
            cands = [n for n in rot if scores[n] == best]
            expected = next_in_rotation(scheda, prev) if prev else None
            label = expected if expected in cands else cands[0]
            prev = label
        result.append((w, label))
    return result


# --------------------------------------------------------------------------
# Serie e carichi
# --------------------------------------------------------------------------

def _w(s):
    return float(s.get("weight_kg") or 0)


def _r(s):
    return int(s.get("reps") or 0)


def group_per_leg(sets):
    """Step-up: Hevy registra una riga per gamba; due righe consecutive = una serie."""
    out = []
    for i in range(0, len(sets), 2):
        pair = sets[i:i + 2]
        types = [p.get("type") for p in pair]
        out.append({
            "type": "warmup" if "warmup" in types else pair[0].get("type"),
            "weight_kg": min(_w(p) for p in pair),
            "reps": min(_r(p) for p in pair),
        })
    return out


def working_sets_info(sets):
    """(serie di lavoro, riscaldamento implicito?). Escluse le warmup. Se nessuna è
    marcata warmup e la prima ha carico < 85% di tutte le altre, la prima è
    riscaldamento (implicito). failure e dropset contano come lavoro."""
    sets = [s for s in sets if s.get("reps")]
    if any(s.get("type") == "warmup" for s in sets):
        return [s for s in sets if s.get("type") != "warmup"], False
    if len(sets) >= 2:
        others = min(_w(s) for s in sets[1:])
        if _w(sets[0]) < 0.85 * others:
            return sets[1:], True
    return sets, False


def working_sets(sets):
    return working_sets_info(sets)[0]


class Done(tuple):
    """Un'esecuzione dell'esercizio. Indici 0-3 come prima (data, serie di lavoro,
    inizio, seduta); in più .deload (settimana di scarico) e .implicit (prima serie
    trattata come riscaldamento con la regola dell'85%)."""
    def __new__(cls, day, ws, started, label, deload=False, implicit=False):
        o = super().__new__(cls, (day, ws, started, label))
        o.deload, o.implicit = deload, implicit
        return o


def history_for(exercise, classified, scheda):
    """Tutte le esecuzioni dell'esercizio, dalla più recente: [Done].
    Si usano solo gli hevy_titles (e hevy_template_ids) dell'esercizio; i legacy
    servono solo al riconoscimento della seduta. Le sedute di scarico ci sono,
    marcate .deload: valid_history() le toglie."""
    titles = set(norm(t) for t in exercise.get("hevy_titles", []))
    tids = set(exercise.get("hevy_template_ids", []))
    if not titles and not tids:
        return []
    hist = []
    for w, _label in sorted(classified, key=lambda x: x[0]["start_time"], reverse=True):
        sets = []
        for e in w.get("exercises", []):
            if norm(e.get("title")) in titles or (tids and e.get("exercise_template_id") in tids):
                sets.extend(e.get("sets", []))
        if not sets:
            continue
        started = to_rome(w["start_time"])
        tf = total_from(exercise)
        if tf and started.date() >= tf:
            # In Hevy è segnato il totale dei due manubri: si riporta al peso per mano.
            sets = [dict(x, weight_kg=_w(x) / 2) for x in sets]
        if exercise.get("per_leg"):
            sets = group_per_leg(sets)
        ws, implicit = working_sets_info(sets)
        if ws:
            hist.append(Done(started.date(), ws, started, _label,
                             in_deload(scheda, started.date()), implicit))
    return hist


def valid_history(hist):
    """Esecuzioni valide per la progressione: senza le sedute di scarico.
    Ritorna [(posizione nella storia completa, Done)]."""
    return [(i, h) for i, h in enumerate(hist) if not getattr(h, "deload", False)]


def at_top(ws, rep_max):
    return bool(ws) and all(_r(s) >= rep_max for s in ws)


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


def fmt_loads(loads, unit):
    if all(l == 0 for l in loads):
        return "corpo libero"
    if len(set(loads)) == 1:
        txt = fmt_num(loads[0])
    else:
        txt = "/".join(fmt_num(l) for l in loads)
    if unit == "kg per mano":
        return txt + " kg per mano"
    if unit == "kg per mano, totale in Hevy":
        tot = "/".join(fmt_num(l * 2) for l in loads) if len(set(loads)) > 1 else fmt_num(loads[0] * 2)
        return txt + " kg per mano (in Hevy %s kg totali)" % tot
    if unit == "kg totali dischi":
        return txt + " kg totali di dischi (%s per lato)" % "/".join(fmt_num(l / 2) for l in sorted(set(loads), key=loads.index))
    if unit == "kg di dischi":
        return txt + " kg di dischi (%s per lato)" % "/".join(fmt_num(l / 2) for l in sorted(set(loads), key=loads.index))
    return txt + " kg"


def fmt_last(day, ws, per_leg):
    reps = [_r(s) for s in ws]
    loads = [_w(s) for s in ws]
    r = str(reps[0]) if len(set(reps)) == 1 else "/".join(str(x) for x in reps)
    if per_leg:
        r += " per gamba"
    if all(l == 0 for l in loads):
        l = "corpo libero"
    elif len(set(loads)) == 1:
        l = fmt_num(loads[0]) + " kg"
    else:
        l = "/".join(fmt_num(x) for x in loads) + " kg"
    return "ultima volta %s: %dx%s a %s" % (day.strftime("%d/%m"), len(ws), r, l)


def week_of(scheda, day):
    """Settimana del ciclo che contiene il giorno, o None."""
    for wk in scheda["cycle"].get("weeks", []):
        if dt.date.fromisoformat(wk["start"]) <= day <= dt.date.fromisoformat(wk["end"]):
            return wk
    return None


def in_deload(scheda, day):
    wk = week_of(scheda, day)
    return bool(wk) and wk["type"] == "deload"


def phase(scheda, day):
    """"deload", "no_progression", "ended" oppure "normal"."""
    if day > dt.date.fromisoformat(scheda["cycle"]["end_date"]):
        return "ended"
    wk = week_of(scheda, day)
    if wk and wk["type"] in ("deload", "no_progression"):
        return wk["type"]
    return "normal"


def deload(load, step, factor):
    if load == 0:
        return 0
    new = round_step(load * factor, step)
    if step and new >= load and load - step > 0:
        new = load - step
    return max(new, 0)


def start_loads(exercise):
    """Carico di partenza della scheda come lista per serie, o None se non numerico."""
    n_sets = exercise["sets"]
    start = exercise.get("start_load")
    if isinstance(start, list):
        loads = [float(x) for x in start[:n_sets]]
        while len(loads) < n_sets:
            loads.append(loads[-1])
        return loads
    if isinstance(start, (int, float)):
        return [float(start)] * n_sets
    if start == "corpo libero":
        return [0.0] * n_sets
    return None


def advise(exercise, history, ph, factor, version_dt=None, rloads=None, session=None):
    """Consiglio per un esercizio. Ritorna un dict:
    load (testo), goal, last (testo "ultima volta"), new (senza storico),
    update (carico da scrivere nella routine Hevy, o None), implicit (data di una
    seduta con riscaldamento implicito, o None).

    Base del carico: la routine Hevy (rloads) se c'è; altrimenti, alla prima seduta
    dopo version_dt, il carico di partenza della scheda; altrimenti l'ultima seduta
    valida. Le sedute di scarico non contano: né per la base né per lo step, e due
    sedute valide separate da una seduta di scarico non sono consecutive."""
    step = exercise.get("step_kg")
    unit = exercise.get("unit", "kg totali")
    rmax = exercise["rep_max"]
    per_leg = exercise.get("per_leg", False)
    out = {"load": "", "goal": "", "last": None, "new": False, "update": None, "implicit": None}
    valid = valid_history(history)

    if valid:
        pos0, h0 = valid[0]
        out["last"] = fmt_last(h0[0], h0[1], per_leg)
        skipped = [h for h in history[:pos0]]
        if skipped:
            out["last"] += " (scarico del %s escluso)" % ", ".join(h[0].strftime("%d/%m") for h in skipped)
        if getattr(h0, "implicit", False):
            out["implicit"] = h0[0]

    # Carico "da definire" con un testo di taratura: finché non ci sono due sedute
    # valide registrate con un carico, niente step e si propone la taratura.
    if exercise.get("taratura") and start_loads(exercise) is None:
        loaded = [h for _i, h in valid if any(_w(x) for x in h[1])]
        if len(loaded) < 2:
            out["load"] = exercise["taratura"]
            return out

    # Base del carico
    if rloads:
        loads = list(rloads)
        from_routine = True
    elif not valid:
        start = start_loads(exercise)
        if start is None:
            out.update(load=TARATURA, new=True)
            return out
        if ph == "deload":
            start = [deload(l, step, factor) for l in start]
        out["new"] = True
        out["load"] = "corpo libero" if not any(start) else "partenza " + fmt_loads(start, unit) + ", poi tara a RPE 7-8"
        return out
    else:
        from_routine = False
        loads = _loads_of(valid[0][1][1], exercise["sets"])
        start = start_loads(exercise)
        if version_dt is not None and valid[0][1][2] < version_dt and start is not None and any(start):
            loads = start
    n = len(loads)
    short = "kg per mano" if unit == "kg per mano, totale in Hevy" else unit
    keep = "mantieni %s" % fmt_loads(loads, short)

    if not valid and from_routine:
        out.update(load=fmt_loads(loads, unit), goal="carico della routine, poi tara a RPE 7-8", new=True)
        if ph == "deload":
            out.update(load=fmt_loads([deload(l, step, factor) for l in loads], unit), goal="scarico: una serie in meno e -10% (almeno un gradino), RPE 6")
        return out
    if ph == "deload":
        out.update(load=fmt_loads([deload(l, step, factor) for l in loads], unit),
                   goal="scarico: una serie in meno e -10% (almeno un gradino), RPE 6")
        return out
    if ph == "ended":
        out.update(load=fmt_loads(loads, unit), goal=keep + ", nessuna progressione")
        return out
    if exercise.get("progression_suspended"):
        out.update(load=fmt_loads(loads, unit), goal=keep + " (progressione sospesa)")
        return out
    if ph == "no_progression":
        out.update(load=fmt_loads(loads, unit), goal=keep + ", obiettivo +1-2 ripetizioni (settimana di ripetizioni)")
        return out

    # Routine ferma: l'ultima seduta valida della stessa routine è già almeno un
    # gradino sopra. Si parte da quella, per non salire due volte.
    h0 = valid[0][1]
    stale = False
    if from_routine and step and any(loads) and (session is None or h0[3] == session):
        done = _loads_of(h0[1], n)
        if done and all(d >= l + step for d, l in zip(done, loads)):
            loads, stale = done, True
            keep = "mantieni %s" % fmt_loads(loads, short)

    def ok(ws):  # tutte le serie al tetto, con almeno il carico di base
        return at_top(ws, rmax) and all(h >= r for h, r in zip(_loads_of(ws, n), loads))
    top_now = ok(h0[1])
    top_prev = (len(valid) >= 2 and valid[1][0] == valid[0][0] + 1 and ok(valid[1][1][1]))
    if top_now and top_prev and step and any(loads):
        new = [l + step for l in loads]
        out.update(load=fmt_loads(new, unit), update=hevy_value(new, exercise),
                   goal="STEP CONFERMATO: porta la routine a %s" % hevy_value(new, exercise))
        return out
    out["load"] = fmt_loads(loads, unit)
    if stale:
        out.update(update=hevy_value(loads, exercise),
                   goal="routine Hevy non aggiornata: portala a %s" % hevy_value(loads, exercise))
    elif top_now and step:
        out["goal"] = keep + ": al tetto, se si ripete nella prossima seduta valida scatta lo step"
    elif top_now:
        out["goal"] = keep + ", al tetto"
    else:
        out["goal"] = keep + ", obiettivo +1-2 ripetizioni"
    return out


def suggest(exercise, history, ph, factor, version_dt=None):
    """Compatibilità: (carico, obiettivo, ultima volta, nuovo?) dalla sola scheda."""
    a = advise(exercise, history, ph, factor, version_dt)
    return a["load"], a["goal"], a["last"], a["new"]


# --------------------------------------------------------------------------
# Routine Hevy: controllo della scheda (in caso di differenza vale la routine)
# --------------------------------------------------------------------------

def template_map(classified):
    """{titolo italiano normalizzato: codice esercizio Hevy} dagli allenamenti registrati.
    Le routine arrivano con i nomi inglesi: il codice è il collegamento."""
    out = {}
    for w, _l in classified:
        for e in w.get("exercises", []):
            if e.get("exercise_template_id"):
                out.setdefault(norm(e.get("title")), e["exercise_template_id"])
    return out


def routine_for(session, routines, prefix=None):
    """Routine Hevy della seduta, dal nome (es. "Upper A"). Con prefix si
    guardano solo le routine il cui titolo inizia così (es. "Giorno"), per non
    prendere le routine di una scheda futura con lo stesso nome di seduta."""
    import re
    pat = re.compile(r"\b%s\b" % re.escape(norm(session)))
    for r in routines or []:
        if prefix and not norm(r.get("title")).startswith(norm(prefix)):
            continue
        if pat.search(norm(r.get("title"))):
            return r
    return None


def exercise_tids(exercise, tmap):
    tids = set(exercise.get("hevy_template_ids", []))
    tids.update(tmap[norm(t)] for t in exercise.get("hevy_titles", []) if norm(t) in tmap)
    return tids


def routine_loads(exercise, rex):
    """Carichi delle serie di lavoro (non warmup) dell'esercizio nella routine."""
    sets = [dict(x, reps=x.get("reps") or 1) for x in rex.get("sets", [])]
    if exercise.get("per_leg"):
        sets = group_per_leg(sets)
    loads = [_w(x) for x in sets if x.get("type") != "warmup"]
    if total_from(exercise):
        loads = [l / 2 for l in loads]
    return loads


def _loads_of(ws, n):
    loads = [_w(x) for x in ws][:n]
    while loads and len(loads) < n:
        loads.append(loads[-1])
    return loads


def hevy_value(loads, exercise):
    """Carico come va scritto nella routine Hevy (totale dei manubri dove serve)."""
    if total_from(exercise):
        loads = [l * 2 for l in loads]
    txt = fmt_num(loads[0]) if len(set(loads)) == 1 else "/".join(fmt_num(l) for l in loads)
    return txt + " kg"


# --------------------------------------------------------------------------
# Piano del giorno
# --------------------------------------------------------------------------

def plan_day(classified, scheda, today):
    """Decide cosa fare oggi.
    Ritorna dict: mode in {"train", "rest", "done", "start"}, session, tomorrow, last."""
    recognized = [(w, l) for (w, l) in classified if l]
    if not recognized:
        return {"mode": "start", "session": scheda["rotation"][0], "last": None}
    last_w, last_label = recognized[-1]
    last_day = to_rome(last_w["start_time"]).date()
    nxt = next_in_rotation(scheda, last_label)
    info = {"last": (last_label, last_day), "next": nxt, "rested_before": None}
    if last_label == scheda["rest_after"]:
        # Riposo già fatto prima del Lower B: almeno un giorno libero dalla seduta precedente.
        prev_days = [to_rome(w["start_time"]).date() for w, _l in recognized[:-1]]
        prev_days = [d for d in prev_days if d < last_day]
        if prev_days and (last_day - prev_days[-1]).days >= 2:
            info["rested_before"] = prev_days[-1]
    if last_day >= today:
        info["mode"] = "done"
        info["session"] = last_label
        return info
    if last_label == scheda["rest_after"] and (today - last_day).days <= 1 and not info["rested_before"]:
        info["mode"] = "rest"
        info["session"] = nxt
        return info
    info["mode"] = "train"
    info["session"] = nxt
    return info


def skipped_sessions(classified, scheda):
    """Sedute saltate nella rotazione: dopo l'ultima volta della seduta che le
    precede è stata fatta un'altra seduta, e loro non sono state fatte dopo.
    Ritorna [(seduta, data dell'ultima volta o None)]."""
    rec = [(to_rome(w["start_time"]).date(), l) for w, l in classified if l]
    rot = scheda["rotation"]
    out = []
    for name in rot:
        prev = rot[(rot.index(name) - 1) % len(rot)]
        idx = [i for i, (_d, l) in enumerate(rec) if l == prev]
        if not idx or idx[-1] + 1 >= len(rec):
            continue
        i = idx[-1]
        if any(l == name for _d, l in rec[i + 1:]):
            continue
        done = [d for d, l in rec if l == name]
        out.append((name, done[-1] if done else None))
    return out


def unrecognized(classified, scheda, today, days=14):
    known = known_titles(scheda)
    seen = []
    for w, _l in classified:
        if (today - to_rome(w["start_time"]).date()).days > days:
            continue
        for t in workout_titles(w, scheda):
            if norm(t) not in known and t not in seen:
                seen.append(t)
    return seen


def session_block(name, classified, scheda, today, ph, routines=None, extra=None):
    """Righe della seduta. Ritorna (righe, nuovi esercizi, senza titolo Hevy, differenze con la routine).
    Se extra è un dict, ci aggiunge "updates" ([(esercizio, carico Hevy)]: routine da
    aggiornare) e "implicit" ([(esercizio, data)]: prima serie trattata come riscaldamento).
    Con le routine Hevy (routines non None): dove la routine non coincide con la
    scheda valgono serie e carichi della routine, e la differenza viene segnalata."""
    s = scheda["sessions"][name]
    factor = scheda["cycle"].get("deload_factor", 0.9)
    version_dt = dt.datetime.fromisoformat(scheda["version_datetime"]) if scheda.get("version_datetime") else None
    lines = []
    new_ex, no_title, diffs = [], [], []
    routine = routine_for(name, routines, scheda.get("routine_title_prefix")) if routines is not None else None
    if routines is not None and routine is None:
        diffs.append("routine '%s' non trovata in Hevy" % name)
    tmap = template_map(classified)
    matched = set()
    for ex in s["exercises"]:
        reps = "%d" % ex["rep_min"] if ex["rep_min"] == ex["rep_max"] else "%d-%d" % (ex["rep_min"], ex["rep_max"])
        rex = None
        if routine:
            tids = exercise_tids(ex, tmap)
            rex = next((e for e in routine.get("exercises", []) if e.get("exercise_template_id") in tids), None)
            if rex:
                matched.add(rex.get("exercise_template_id"))
        if ex.get("suspended"):
            if rex:
                diffs.append("%s è sospeso ma è ancora nella routine" % ex["name"])
            start = start_loads(ex)
            again = " (se lo reintroduci: %dx%s da %s)" % (ex["sets"], reps, fmt_loads(start, ex.get("unit"))) if start else ""
            lines.append("- %s — SOSPESO %s%s" % (ex["name"], ex["suspended"], again))
            continue
        hist = history_for(ex, classified, scheda)
        a = advise(ex, hist, ph, factor, version_dt)
        n_sets = ex["sets"]
        rl = routine_loads(ex, rex) if rex else []
        if rl:
            r = advise(ex, hist, ph, factor, version_dt, rloads=rl, session=name)
            plain = a["load"]
            if plain.startswith("partenza ") and ", poi tara" in plain:
                plain = plain[len("partenza "):plain.index(", poi tara")]
            undefined = start_loads(ex) is None  # "da definire" in scheda: decide la routine
            load_diff = r["load"] != plain and a["load"] != TARATURA and not undefined and ph != "deload"
            if load_diff or len(rl) != n_sets:
                diffs.append("%s %dx %s (scheda %dx %s)" % (ex["name"], len(rl), r["load"], n_sets, a["load"]))
            a = r
            n_sets = len(rl)
        elif routine:
            diffs.append("%s manca nella routine" % ex["name"])
        load, goal, last, is_new = a["load"], a["goal"], a["last"], a["new"]
        if ph == "deload":
            n_sets = max(1, n_sets - 1)  # scarico: una serie in meno
        if extra is not None:
            if a["update"]:
                extra.setdefault("updates", []).append((ex["name"], a["update"]))
            if a["implicit"]:
                extra.setdefault("implicit", []).append((ex["name"], a["implicit"]))
        if ex.get("per_leg"):
            reps += " per gamba"
        line = "- %s — %dx%s — %s" % (ex["name"], n_sets, reps, load)
        detail = [x for x in (goal, last) if x]
        if detail:
            line += " (" + "; ".join(detail) + ")"
        if ex.get("notes") and ex["notes"] not in line:
            line += " [" + ex["notes"] + "]"
        lines.append(line)
        if is_new:
            new_ex.append(ex["name"])
        if not ex.get("hevy_titles"):
            no_title.append(ex["name"])
    if routine:
        it_title = {}
        for w, _l in classified:
            for e in w.get("exercises", []):
                it_title.setdefault(e.get("exercise_template_id"), e.get("title"))
        ignore = set(norm(t) for t in scheda.get("ignore_titles", []))
        for e in routine.get("exercises", []):
            tid = e.get("exercise_template_id")
            if tid not in matched and norm(it_title.get(tid, e.get("title"))) not in ignore:
                diffs.append("%s è nella routine ma non in scheda" % it_title.get(tid, e.get("title")))
    return lines, new_ex, no_title, diffs


def build_message(classified, scheda, today, routines=None):
    ph = phase(scheda, today)
    plan = plan_day(classified, scheda, today)
    date_txt = "%s %s" % (WEEKDAYS[today.weekday()], today.strftime("%d/%m/%Y"))
    out = ["Buongiorno Luca — " + date_txt]
    notes = []
    footer = None
    gn = scheda["general_notes"]

    wk = week_of(scheda, today)
    if ph == "ended":
        notes.append(scheda["cycle"]["end_note"])
    elif wk:
        notes.append("Settimana %s (%s-%s): %s." % (
            wk["code"], dt.date.fromisoformat(wk["start"]).strftime("%d/%m"),
            dt.date.fromisoformat(wk["end"]).strftime("%d/%m"), wk["focus"]))
    if ph == "deload":
        notes.append(scheda["cycle"]["deload_note"])
    for name, last in skipped_sessions(classified, scheda):
        when = "ultima volta %s" % last.strftime("%d/%m") if last else "mai registrata"
        notes.append("Seduta saltata nella rotazione: %s (%s)." % (name, when))

    if plan["mode"] in ("rest", "done"):
        if plan["mode"] == "rest":
            lbl, d = plan["last"]
            out.append("Oggi riposo consigliato (ultimo allenamento: %s del %s)." % (lbl, d.strftime("%d/%m")))
            out.append("Recupero: idratazione, sonno, mobilità leggera.")
            out.append("Domani: %s (%s)" % (plan["session"], scheda["sessions"][plan["session"]]["duration"]))
        else:
            lbl, _d = plan["last"]
            out.append("Oggi hai già registrato un allenamento: %s." % lbl)
            if lbl == scheda["rest_after"] and not plan.get("rested_before"):
                out.append("Prossima seduta: %s, dopo 1-2 giorni di riposo." % plan["next"])
            else:
                out.append("Prossima seduta: %s (%s)" % (plan["next"], scheda["sessions"][plan["next"]]["duration"]))
        if plan["mode"] == "rest":
            for line in scheda.get("rest_day_lines", [scheda["rest_day_line"]] if scheda.get("rest_day_line") else []):
                out.append(line)
    else:
        name = plan["session"]
        s = scheda["sessions"][name]
        out.append("Oggi: %s (%s)" % (name, s["duration"]))
        if plan.get("rested_before") and plan["last"][0] == scheda["rest_after"]:
            notes.append("Riposo già fatto prima del %s (allenamento precedente: %s)." % (
                plan["last"][0], plan["rested_before"].strftime("%d/%m")))
        extra = {}
        lines, new_ex, no_title, diffs = session_block(name, classified, scheda, today, ph, routines, extra)
        out.extend(lines)
        if ph != "deload":
            ups = extra.get("updates", [])
            footer = "Routine da aggiornare in Hevy: " + ("; ".join("%s a %s" % u for u in ups) if ups else "nessuna")
        for rem in s.get("reminders", []):
            if (not rem.get("from") or today >= dt.date.fromisoformat(rem["from"])) and \
               (not rem.get("until") or today <= dt.date.fromisoformat(rem["until"])):
                notes.append(rem["text"])
        if extra.get("implicit"):
            notes.append("Prima serie contata come riscaldamento (non segnata warmup in Hevy): " +
                         ", ".join("%s %s" % (n, d.strftime("%d/%m")) for n, d in extra["implicit"]) + ".")
        if diffs:
            notes.append("Differenze con la routine Hevy (vale Hevy): " + "; ".join(diffs) + ".")
        if new_ex:
            notes.append("Nuovi esercizi (senza storico): " + ", ".join(new_ex) + ".")
        if no_title:
            notes.append("Dopo la prima volta dimmi il nome in Hevy di: " + ", ".join(no_title) + ".")
        notes.append(gn["upper"] if name.startswith("Upper") else gn["lower"])
        notes.append(gn["always"])

    unk = unrecognized(classified, scheda, today)
    if unk:
        notes.append("Esercizi non riconosciuti: " + ", ".join(unk) + ".")
    if notes:
        out.append("Note: " + " ".join(notes))
    if footer:
        out.append(footer)

    msg = "\n".join(out)
    if len(msg) > MAX_CHARS:
        msg = msg[:MAX_CHARS - 20].rstrip() + "\n[...troncato]"
    return msg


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


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--dry-run", action="store_true", help="stampa il messaggio senza inviarlo")
    ap.add_argument("--fixture", help="file JSON con allenamenti di prova (al posto di Hevy)")
    ap.add_argument("--today", help="data di riferimento AAAA-MM-GG (default: oggi, Europe/Rome)")
    ap.add_argument("--prova", action="store_true", help="aggiunge [PROVA] all'inizio del messaggio")
    args = ap.parse_args(argv)

    try:
        scheda = load_scheda()
        today = dt.date.fromisoformat(args.today) if args.today else today_rome()
        fixture = None
        if args.fixture:
            with open(args.fixture, encoding="utf-8") as f:
                fixture = json.load(f)
            workouts = fixture["workouts"]
        else:
            workouts = fetch_workouts()
        if scheda.get("source") == "hevy_folder":
            # Scheda dal 30/11/2026: la scheda sono le routine della cartella Hevy.
            import ciclo
            routines = fixture["routines"] if fixture else fetch_routines()
            msg = ciclo.build_message(workouts, routines, scheda, today)
            return _deliver(msg, args)
        classified = classify(workouts, scheda)
        routines = None
        if not args.fixture:
            try:
                routines = fetch_routines()
            except FetchError as e:
                print("AVVISO: routine Hevy non lette (%s): uso solo la scheda" % e, file=sys.stderr)
        msg = build_message(classified, scheda, today, routines)
        return _deliver(msg, args)
    except FetchError as e:
        print("ERRORE: %s" % e, file=sys.stderr)
        return 1
    except Exception as e:  # nessun traceback: potrebbe contenere dati sensibili
        text = "%s: %s" % (type(e).__name__, e)
        token = os.environ.get("TELEGRAM_BOT_TOKEN")
        if token:
            text = text.replace(token, "***")
        print("ERRORE imprevisto: " + text, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
