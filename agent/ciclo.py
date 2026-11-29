"""Scheda dal 30/11/2026: le routine della cartella Hevy sono la scheda.

- Esercizi, serie, rep_range e note si leggono dalle routine della cartella
  (scheda.json -> folder_id). scheda.json tiene solo le regole: gradini per
  esercizio (codice Hevy), rotazione, scarico.
- Rotazione a cicli: 1 -> 5, la prossima seduta è quella dopo l'ultima
  registrata. Riposo se oggi sarebbe il quarto giorno di fila.
- Doppia progressione per esercizio, sulle sole sedute della scheda nuova
  non di scarico: tutte le serie di lavoro al massimo del range -> +1 gradino;
  sotto il minimo (più di metà delle serie) per 2 sedute di fila -> -1 gradino;
  altrimenti stesso carico, +1 ripetizione.
- Scarico: un ciclo ogni 4 pesanti, oppure nei periodi fissati in scheda.json.

Nessun calcolo con modelli linguistici: solo regole. Hevy si legge in GET
tramite morning.py.
"""
import datetime as dt
import re
from collections import Counter

import morning as m

TITLE_NUM = re.compile(r"^\s*\d{1,2}/\d{1,2}\s*-\s*(\d+)\b")


class SchedaError(Exception):
    pass


# --------------------------------------------------------------------------
# Routine e sedute
# --------------------------------------------------------------------------

def folder_routines(routines, scheda):
    """{numero: routine} dalle routine della cartella della scheda."""
    out = {}
    for r in routines or []:
        if r.get("folder_id") != scheda["folder_id"]:
            continue
        mt = TITLE_NUM.match(r.get("title") or "")
        if mt:
            out[int(mt.group(1))] = r
    missing = [n for n in range(1, scheda["rotation_size"] + 1) if n not in out]
    if missing:
        raise SchedaError("routine %s non trovate nella cartella Hevy %s"
                          % (", ".join(map(str, missing)), scheda["folder_id"]))
    return out


def routine_label(r):
    """"30/11 - 1 Upper pesante" -> "1 Upper pesante"."""
    return re.sub(r"^\s*\d{1,2}/\d{1,2}\s*-\s*", "", r.get("title") or "").strip()


def _in_periods(scheda, day):
    for p in scheda["deload"].get("periods", []):
        if dt.date.fromisoformat(p["start"]) <= day <= dt.date.fromisoformat(p["end"]):
            return True
    return False


def _reset_date(scheda):
    r = scheda["deload"].get("cycle_count_reset")
    return dt.date.fromisoformat(r) if r else None


def _is_deload_cycle(scheda, cycle):
    return cycle % (scheda["deload"]["heavy_cycles"] + 1) == 0


def sessions(workouts, by_num, scheda):
    """Sedute della scheda nuova, in ordine: dict(w, num, day, cycle, deload).
    Una seduta è della scheda se l'allenamento viene da una sua routine
    (routine_id) o se il titolo inizia come le sue routine ("30/11 - 3 ...")."""
    ids = {r["id"]: n for n, r in by_num.items()}
    size = scheda["rotation_size"]
    reset = _reset_date(scheda)
    out = []
    for w in sorted(workouts, key=lambda w: w["start_time"]):
        if m.ignored_workout(w, scheda):
            continue
        n = ids.get(w.get("routine_id"))
        if n is None:
            mt = TITLE_NUM.match(w.get("title") or "")
            n = int(mt.group(1)) if mt and 1 <= int(mt.group(1)) <= size else None
        if n is None:
            continue
        out.append({"w": w, "num": n, "day": m.to_rome(w["start_time"]).date()})
    cycle, prev, reset_done = 0, None, False
    for s in out:
        if reset and not reset_done and s["day"] >= reset:
            cycle, prev, reset_done = 0, None, True
        if prev is None or s["num"] <= prev:
            cycle += 1
        prev = s["num"]
        s["cycle"] = cycle
        s["deload"] = _in_periods(scheda, s["day"]) or _is_deload_cycle(scheda, cycle)
    return out


def next_session(sess, scheda, today):
    """(numero, ciclo, scarico) della prossima seduta."""
    size = scheda["rotation_size"]
    reset = _reset_date(scheda)
    if not sess:
        num, cycle = 1, 1
    else:
        last = sess[-1]
        num = last["num"] % size + 1
        if reset and today >= reset and last["day"] < reset:
            cycle = 1
        else:
            cycle = last["cycle"] + (1 if num <= last["num"] else 0)
    return num, cycle, _in_periods(scheda, today) or _is_deload_cycle(scheda, cycle)


def training_days(workouts, scheda):
    return sorted({m.to_rome(w["start_time"]).date() for w in workouts if not m.ignored_workout(w, scheda)})


def consecutive_days_before(days, today):
    """Giorni di allenamento di fila che finiscono ieri."""
    have, n, d = set(days), 0, today - dt.timedelta(days=1)
    while d in have:
        n += 1
        d -= dt.timedelta(days=1)
    return n


# --------------------------------------------------------------------------
# Progressione
# --------------------------------------------------------------------------

def work_load(ws):
    """Carico di lavoro della seduta: il più frequente, a parità il più alto."""
    c = Counter(m._w(x) for x in ws)
    best = max(c.values())
    return max(l for l, k in c.items() if k == best)


def history(tid, sess, scheda):
    """Sedute valide (non di scarico) con l'esercizio, dalla più recente: [(day, ws)]."""
    types = set(scheda["progression"]["count_set_types"])
    out = []
    for s in reversed(sess):
        if s["deload"]:
            continue
        ws = [x for e in s["w"].get("exercises", []) if e.get("exercise_template_id") == tid
              for x in e.get("sets", []) if x.get("type") in types and x.get("reps")]
        if ws:
            out.append((s["day"], ws))
    return out


def deload_load(load, step, scheda):
    """-15/20%: il gradino più alto tra -20% e -15%, altrimenti il più vicino a -17,5%."""
    d = scheda["deload"]
    lo, hi = load * d["min_factor"], load * d["max_factor"]
    k = int(hi / step + 1e-9)
    if k * step >= lo - 1e-9 and k > 0:
        return k * step
    return max(step, m.round_step(load * (d["min_factor"] + d["max_factor"]) / 2, step))


def fmt_load(load, unit):
    t = m.fmt_num(load) + " kg"
    if unit == "manubri":
        return "%s totali (%s per mano)" % (t, m.fmt_num(load / 2))
    if unit == "dischi":
        return t + " di dischi"
    if unit == "multipower":
        return t + " di dischi (barra esclusa)"
    if unit == "bilanciere":
        return t + " (barra compresa)"
    if unit == "un braccio":
        return t + " per braccio"
    return t


def _last_txt(day, ws):
    reps = [x["reps"] for x in ws]
    loads = [m._w(x) for x in ws]
    r = "%d" % reps[0] if len(set(reps)) == 1 else "/".join(map(str, reps))
    l = m.fmt_num(loads[0]) if len(set(loads)) == 1 else "/".join(m.fmt_num(x) for x in loads)
    return "ultima volta %s: %dx%s a %s kg" % (day.strftime("%d/%m"), len(ws), r, l)


def advise(rex, sess, scheda, names, deload):
    """Riga di un esercizio della routine e, se serve, l'aggiornamento della routine."""
    tid = rex.get("exercise_template_id")
    cfg = scheda["exercises"].get(tid, {})
    name = cfg.get("name") or names.get(tid) or rex.get("title")
    work = [x for x in rex.get("sets", []) if x.get("type") != "warmup"]
    rr = next((x["rep_range"] for x in work if x.get("rep_range") and x["rep_range"].get("start")), None)
    n = len(work)
    out = {"name": name, "update": None, "no_step": False}

    if cfg.get("core") or rr is None:
        reps = [x.get("reps") for x in work if x.get("reps")]
        r = ("%d" % reps[0] if len(set(reps)) == 1 else "/".join(map(str, reps))) if reps else "?"
        out["line"] = "- %s — %dx%s (solo serie e ripetizioni, niente progressione)" % (name, n, r)
        return out

    lo, hi = int(rr["start"]), int(rr["end"])
    if "step_kg" not in cfg:
        out["no_step"] = True
    step = cfg.get("step_kg", scheda["default_step_kg"])
    unit = cfg.get("unit")
    rloads = [m._w(x) for x in work if x.get("weight_kg")]
    rload = Counter(rloads).most_common(1)[0][0] if rloads else None
    hist = history(tid, sess, scheda)
    head = "- %s — %dx%d-%d — " % (name, n, lo, hi)
    last = "; " + _last_txt(*hist[0]) if hist else ""

    if not hist and (rload is None or cfg.get("calibrate")):
        hint = " (in routine %s)" % fmt_load(rload, unit) if rload else ""
        rpe = "RPE 6" if deload else "RPE 8"
        out["line"] = head + "da tarare: scegli il carico con %s%s; il carico usato diventa la base" % (rpe, hint)
        return out
    base = work_load(hist[0][1]) if hist else rload

    if deload:
        new = deload_load(base, step, scheda)
        pct = round((1 - new / base) * 100) if base else 0
        out["line"] = head + "%s (SCARICO: -%d%% da %s, RPE 6, niente cedimento%s)" % (
            fmt_load(new, unit), pct, m.fmt_num(base) + " kg", last)
        return out

    if not hist:
        out["line"] = head + "%s (carico della routine, prima seduta: obiettivo %d-%d ripetizioni)" % (
            fmt_load(base, unit), lo, hi)
        return out

    ws = hist[0][1]
    top = all(x["reps"] >= hi and m._w(x) >= base for x in ws)

    def below(item):
        _d, w2 = item
        return work_load(w2) == base and sum(1 for x in w2 if x["reps"] < lo) * 2 > len(w2)

    k = scheda["progression"]["down_after_sessions_below_min"]
    if top:
        new = base + step
        goal = "GRADINO +%s kg: tutte le serie a %d, riparti da %d ripetizioni" % (m.fmt_num(step), hi, lo)
        out["update"] = new
    elif len(hist) >= k and all(below(h) for h in hist[:k]):
        new = max(step, base - step)
        goal = "-1 gradino: %d sedute sotto le %d ripetizioni" % (k, lo)
        out["update"] = new
    else:
        new = base
        goal = "stesso carico, obiettivo +1 ripetizione (fino a %d)" % hi
        if rload is not None and rload != base:
            goal += "; in routine c'è %s" % (m.fmt_num(rload) + " kg")
    out["line"] = head + "%s (%s%s)" % (fmt_load(new, unit), goal, last)
    return out


# --------------------------------------------------------------------------
# Messaggio
# --------------------------------------------------------------------------

def italian_names(workouts):
    names = {}
    for w in sorted(workouts, key=lambda w: w["start_time"]):
        for e in w.get("exercises", []):
            names[e.get("exercise_template_id")] = e.get("title")
    return names


def build_message(workouts, routines, scheda, today):
    by_num = folder_routines(routines, scheda)
    sess = sessions(workouts, by_num, scheda)
    num, cycle, deload = next_session(sess, scheda, today)
    names = italian_names(workouts)
    date_txt = "%s %s" % (m.WEEKDAYS[today.weekday()], today.strftime("%d/%m/%Y"))
    out = ["Buongiorno Luca — " + date_txt]
    notes = []
    size = scheda["rotation_size"]
    nxt = "%s (ciclo %d, seduta %d di %d%s)" % (routine_label(by_num[num]), cycle, num, size,
                                                 ", SCARICO" if deload else "")

    yesterday = today - dt.timedelta(days=1)
    if any(s["day"] == yesterday and s["num"] == scheda["walk_after_routine"] for s in sess):
        notes.append(scheda["walk_line"])

    days = training_days(workouts, scheda)
    today_done = [w for w in workouts if not m.ignored_workout(w, scheda)
                  and m.to_rome(w["start_time"]).date() == today]
    streak = consecutive_days_before(days, today)
    footer = None
    if today_done:
        out.append("Oggi: allenamento già registrato (%s). Prossima seduta: %s." % (today_done[-1]["title"].strip(), nxt))
    elif streak >= scheda["rest_after_consecutive_days"]:
        out.append("Oggi: riposo (%d giorni di allenamento di fila). Prossima seduta: %s." % (streak, nxt))
    else:
        out.append(("Oggi: SCARICO — " if deload else "Oggi: ") + nxt)
        updates, no_step = [], []
        for rex in by_num[num].get("exercises", []):
            a = advise(rex, sess, scheda, names, deload)
            line = a["line"]
            if rex.get("notes"):
                line += " [%s]" % rex["notes"].strip()
            out.append(line)
            if a["update"] is not None:
                unit = scheda["exercises"].get(rex.get("exercise_template_id"), {}).get("unit")
                updates.append("%s a %s" % (a["name"], m.fmt_num(a["update"]) + " kg"
                                            + (" totali" if unit == "manubri" else "")))
            if a["no_step"]:
                no_step.append(a["name"])
        if deload:
            notes.insert(0, scheda["deload"]["note"])
            footer = "Routine Hevy: non toccarle durante lo scarico."
        else:
            footer = "Routine da aggiornare in Hevy: " + ("; ".join(updates) if updates else "nessuna")
        if no_step:
            notes.append("Gradino non definito in scheda (uso %s kg): %s." % (
                m.fmt_num(scheda["default_step_kg"]), ", ".join(no_step)))
    notes += scheda.get("general_notes", [])
    if notes:
        out.append("Note: " + " ".join(notes))
    if footer:
        out.append(footer)
    return "\n".join(out)
