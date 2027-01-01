"""Scheda dal 30/11/2026: le routine della cartella Hevy sono la scheda.

- Esercizi, serie e rep_range si leggono dalle 5 routine della scheda in Hevy,
  riconosciute dal codice (scheda.json -> routine_ids). scheda.json tiene le
  regole: gradini e range per data di ogni esercizio, rotazione, scarico.
- Rotazione a cicli: 1 -> 5, la prossima seduta è quella dopo l'ultima
  registrata. Riposo se oggi sarebbe il quarto giorno di fila.
- Doppia progressione per esercizio, sulle sole sedute della scheda nuova
  non di scarico: almeno 2 serie al carico di lavoro, tutte al massimo del
  range -> +1 gradino; una sola serie al carico di lavoro -> "consolida";
  sotto il minimo (più di metà delle serie) per 2 sedute di fila -> -1 gradino;
  altrimenti stesso carico, +1 ripetizione. Se il range cambia, la prima seduta
  usa il carico della routine. Gli esercizi aggiunti fuori routine non contano.
- Scarico a sedute: dopo 20 sedute pesanti, 5 sedute di scarico; poi il
  conteggio riparte. Le date previste seguono lo schema 3-1-2-1.

Nessun calcolo con modelli linguistici: solo regole. Hevy si legge in GET
tramite morning.py.
"""
import datetime as dt
import html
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
    """{numero: routine} della scheda. Le routine si riconoscono dal codice Hevy
    (scheda.json -> routine_ids), che non cambia se Luca le sposta o le rinomina;
    per un numero senza codice valgono il titolo "30/11 - N ..." oppure la
    cartella (folder_id, se indicata). La cartella non è obbligatoria."""
    by_id = {r.get("id"): r for r in routines or []}
    out = {}
    for n, rid in scheda.get("routine_ids", {}).items():
        if rid in by_id:
            out[int(n)] = by_id[rid]
    prefix = scheda.get("routine_title_prefix")
    for r in routines or []:
        mt = TITLE_NUM.match(r.get("title") or "")
        if not mt or int(mt.group(1)) in out:
            continue
        title_ok = prefix and (r.get("title") or "").strip().startswith(prefix)
        folder_ok = scheda.get("folder_id") and r.get("folder_id") == scheda["folder_id"]
        if title_ok or folder_ok:
            out[int(mt.group(1))] = r
    missing = [n for n in range(1, scheda["rotation_size"] + 1) if n not in out]
    if missing:
        raise SchedaError("routine %s della scheda non trovate in Hevy (né per codice né per titolo)"
                          % ", ".join(map(str, missing)))
    return out


def routine_label(r):
    """"30/11 - 1 Upper pesante" -> "1 Upper pesante"."""
    return re.sub(r"^\s*\d{1,2}/\d{1,2}\s*-\s*", "", r.get("title") or "").strip()


def sessions(workouts, by_num, scheda, events=()):
    """Sedute della scheda nuova, in ordine: dict(w, num, day, tids, deload, deload_idx, deload_last).
    tids = esercizi previsti dalla routine della seduta: gli altri sono aggiunte.
    Una seduta è della scheda se l'allenamento viene da una sua routine
    (routine_id) o se il titolo inizia come le sue routine ("30/11 - 3 ...").
    Lo scarico si conta a sedute (vedi DeloadPlan); events sono i comandi
    (giorno, "anticipa"|"ritarda"|"riparti"), validi dal giorno dopo."""
    prescribed = {n: {e.get("exercise_template_id") for e in r.get("exercises", [])} for n, r in by_num.items()}
    ids = {r["id"]: n for n, r in by_num.items()}
    size = scheda["rotation_size"]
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
        out.append({"w": w, "num": n, "day": m.to_rome(w["start_time"]).date(), "tids": prescribed[n]})
    plan = DeloadPlan(scheda)
    pending = sorted(events)
    for s in out:
        while pending and pending[0][0] < s["day"]:
            plan.command(pending.pop(0)[1])
        plan.add_session(s)
    return out, plan, pending


class DeloadPlan:
    """Scarico a sedute: dopo `heavy_sessions` sedute pesanti, `length` sedute
    di scarico, poi il conteggio riparte. /anticipascarico: lo scarico parte
    dalla prossima seduta. /ritardascarico: +`delay_sessions` sedute pesanti,
    al massimo `max_delays` volte di fila. Durante lo scarico i comandi si ignorano."""

    def __init__(self, scheda):
        d = scheda["deload"]
        self.heavy, self.length = d["heavy_sessions"], d["length"]
        self.delay_step, self.max_delays = d["delay_sessions"], d["max_delays"]
        self.restart()

    def restart(self):
        self.count, self.target, self.delays = 0, self.heavy, 0
        self.forced, self.idx = False, 0          # idx > 0: scarico in corso, sedute fatte

    def in_deload(self):
        return self.idx > 0

    def next_is_deload(self):
        return self.in_deload() or self.forced or self.count >= self.target

    def remaining(self):
        """Sedute pesanti ancora da fare prima dello scarico (0 = la prossima è di scarico)."""
        return 0 if self.next_is_deload() else self.target - self.count

    def next_index(self):
        return self.idx + 1 if self.in_deload() else 1

    def add_session(self, s):
        if self.next_is_deload():
            self.idx += 1
            s["deload"], s["deload_idx"], s["deload_last"] = True, self.idx, self.idx == self.length
            if self.idx == self.length:
                self.restart()
        else:
            self.count += 1
            s["deload"], s["deload_idx"], s["deload_last"] = False, 0, False

    def command(self, cmd):
        """Applica un comando; restituisce "ok", "in_corso" o "limite"."""
        if cmd == "riparti":              # una pausa vale come scarico: si riconta da zero
            self.restart()
            return "ok"
        if self.in_deload():
            return "in_corso"
        if cmd == "anticipa":
            self.forced = True
            return "ok"
        if cmd == "ritarda":
            if self.delays >= self.max_delays:
                return "limite"
            self.forced = False
            self.target += self.delay_step
            self.delays += 1
            return "ok"
        raise ValueError(cmd)


def next_session_num(sess, scheda, today):
    """Numero della prossima routine: quella dopo l'ultima registrata, oppure la prima
    non ancora fatta dell'ultimo cambio d'ordine in corso (order_overrides)."""
    active = [o for o in scheda.get("order_overrides", []) if dt.date.fromisoformat(o["from"]) <= today]
    if active:
        o = max(active, key=lambda x: x["from"])
        done = {s["num"] for s in sess if s["day"] >= dt.date.fromisoformat(o["from"])}
        left = [n for n in o["order"] if n not in done]
        if left:
            return left[0]
    return sess[-1]["num"] % scheda["rotation_size"] + 1 if sess else 1


def training_days(workouts, scheda):
    return sorted({m.to_rome(w["start_time"]).date() for w in workouts if not m.ignored_workout(w, scheda)})


def _runs(days, until):
    """Lunghezze dei blocchi di giorni consecutivi di allenamento fino a `until` compreso."""
    runs, prev = [], None
    for d in sorted(x for x in days if x <= until):
        if prev is not None and d == prev + dt.timedelta(days=1):
            runs[-1] += 1
        else:
            runs.append(1)
        prev = d
    if runs and prev != until:
        runs.append(0)            # blocco in corso: nessun allenamento in `until`
    return runs


def predict_days(days, today, trains_today, n, pattern=(3, 2)):
    """Date delle prossime n sedute con lo schema abituale (3 allenamenti, 1 riposo,
    2 allenamenti, 1 riposo). Parte dai blocchi davvero registrati."""
    done_today = today in set(days)
    ref = today if done_today else today - dt.timedelta(days=1)
    runs = _runs(days, ref) or [0]
    cur = runs[-1]
    before = runs[-2] if len(runs) > 1 else 0
    big, small = max(pattern), min(pattern)
    target = small if before >= big else big   # dopo un blocco da 3 ne viene uno da 2, e viceversa
    out, run, d = [], cur, today + dt.timedelta(days=1) if done_today else today
    while len(out) < n:
        train = trains_today if (d == today and not done_today) else run < target
        if train:
            out.append(d)
            run += 1
        else:
            if run:
                target = small if target == big else big
            run = 0
        d += dt.timedelta(days=1)
    return out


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
    """Sedute valide (non di scarico) con l'esercizio, dalla più recente: [(day, ws)].
    Conta solo se la routine della seduta prevede l'esercizio (non se è un'aggiunta).
    Con "only_routines" in scheda.json contano solo le sedute di quelle routine;
    con "history_ids" valgono anche le sedute fatte sotto altri codici Hevy
    (stesso esercizio con un altro attrezzo, stesso carico totale)."""
    types = set(scheda["progression"]["count_set_types"])
    cfg = scheda["exercises"].get(tid, {})
    only = cfg.get("only_routines")
    tids = {tid} | set(cfg.get("history_ids", []))
    out = []
    for s in reversed(sess):
        if s["deload"] or not (tids & s["tids"]) or (only and s["num"] not in only):
            continue
        ws = [x for e in s["w"].get("exercises", []) if e.get("exercise_template_id") in tids
              for x in e.get("sets", []) if x.get("type") in types and x.get("reps")]
        if ws:
            out.append((s["day"], ws))
    return out


def range_at(cfg, day):
    """Range ("6-8") in vigore quel giorno secondo scheda.json -> ranges, None se non si sa."""
    dates = [x for x in cfg.get("ranges", {}) if dt.date.fromisoformat(x) <= day]
    return cfg["ranges"][max(dates)] if dates else None


def deload_load(load, step, scheda, min_load=0):
    """-15/20%: il gradino più alto tra -20% e -15%, altrimenti il più vicino a -17,5%.
    Mai sotto min_load (macchina scarica)."""
    d = scheda["deload"]
    lo, hi = load * d["min_factor"], load * d["max_factor"]
    k = int(hi / step + 1e-9)
    if k * step >= lo - 1e-9 and k > 0:
        return max(min_load, k * step)
    return max(min_load, step, m.round_step(load * (d["min_factor"] + d["max_factor"]) / 2, step))


def fmt_load(load, unit, base_kg=0):
    t = m.fmt_num(load) + " kg"
    if unit == "macchina e dischi":
        plates = " + %s di dischi" % m.fmt_num(load - base_kg) if load > base_kg else " scarica"
        return "%s (macchina %s%s)" % (t, m.fmt_num(base_kg), plates)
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


def _bold_load(load, unit, base_kg=0):
    """Come fmt_load, con i kg in grassetto: "<b>55 kg</b> (macchina 35 + 20 di dischi)"."""
    kg = m.fmt_num(load) + " kg"
    return "<b>%s</b>%s" % (kg, html.escape(fmt_load(load, unit, base_kg)[len(kg):], quote=False))


def _card(sets, load, icon, goal, last=None):
    """Blocco formattato di un esercizio, sotto il nome: serie e carico, cosa fare, ultima volta."""
    rows = ["%s · %s" % (sets, load), "%s %s" % (icon, html.escape(goal, quote=False))]
    if last:
        rows.append("<i>%s</i>" % _last_txt(*last).replace("ultima volta ", "", 1))
    return "\n".join(rows)


def advise(rex, sess, scheda, names, deload):
    """Riga di un esercizio della routine (line: testo semplice, html: formattato) e, se
    serve, l'aggiornamento della routine."""
    tid = rex.get("exercise_template_id")
    cfg = scheda["exercises"].get(tid, {})
    name = cfg.get("name") or names.get(tid) or rex.get("title")
    work = [x for x in rex.get("sets", []) if x.get("type") != "warmup"]
    rr = next((x["rep_range"] for x in work if x.get("rep_range") and x["rep_range"].get("start")), None)
    n = len(work)
    out = {"name": name, "update": None, "no_step": False, "load": None, "rload": None, "range_drift": None}

    if cfg.get("core") or rr is None:
        reps = [x.get("reps") for x in work if x.get("reps")]
        r = ("%d" % reps[0] if len(set(reps)) == 1 else "/".join(map(str, reps))) if reps else "?"
        out["line"] = "- %s — %d serie da %s ripetizioni (niente progressione)" % (name, n, r)
        out["html"] = "%d × %s · nessuna progressione" % (n, r)
        return out

    lo, hi = int(rr["start"]), int(rr["end"])
    if "step_kg" not in cfg:
        out["no_step"] = True
    step = cfg.get("step_kg", scheda["default_step_kg"])
    unit = cfg.get("unit")
    base_kg = cfg.get("base_kg", 0)          # peso della macchina scarica, compreso nel carico
    rloads = [m._w(x) for x in work if x.get("weight_kg")]
    c = Counter(rloads)                      # carico della routine: il più frequente, a parità il più alto
    rload = max(c, key=lambda l: (c[l], l)) if c else None
    out["rload"] = rload
    done = history(tid, sess, scheda)
    hist, rng = done, "%d-%d" % (lo, hi)
    if cfg.get("ranges"):                    # valgono solo le ultime sedute fatte con il range attuale
        n_same = next((i for i, (d, _w) in enumerate(done) if range_at(cfg, d) != rng), len(done))
        hist = done[:n_same]
        known = cfg["ranges"][max(cfg["ranges"])]
        if known != rng:
            out["range_drift"] = "%s %s -> %s" % (name, known, rng)
    per_leg = " (%d per gamba)" % (n // 2) if cfg.get("per_leg") else ""
    head = "- %s — %d serie%s da %d-%d ripetizioni — " % (name, n, per_leg, lo, hi)
    last = "; " + _last_txt(*done[0]) if done else ""
    sets, prev = "%d × %s%s" % (n, rng, per_leg), done[0] if done else None

    if not hist and (rload is None or (cfg.get("calibrate") and not done)):
        hint = " (in routine %s)" % fmt_load(rload, unit, base_kg) if rload else ""
        rpe = "RPE 6" if deload else "RPE 8"
        out["line"] = head + "da tarare: scegli il carico con %s%s; il carico usato diventa la base" % (rpe, hint)
        out["html"] = _card(sets, "<b>da tarare</b>", "🎯", "Scegli il carico con %s%s: diventa la base" % (rpe, hint), prev)
        return out
    base = work_load(hist[0][1]) if hist else rload

    if deload:
        new = deload_load(base, step, scheda, base_kg)
        pct = round((1 - new / base) * 100) if base else 0
        out["line"] = head + "%s (SCARICO: -%d%% da %s, RPE 6, niente cedimento%s)" % (
            fmt_load(new, unit, base_kg), pct, m.fmt_num(base) + " kg", last)
        out["html"] = _card(sets, _bold_load(new, unit, base_kg), "🟦",
                            "SCARICO -%d%% da %s kg: RPE 6, niente cedimento" % (pct, m.fmt_num(base)), prev)
        return out

    if not hist:
        why = "carico della routine, prima seduta"
        if done:
            before = range_at(cfg, done[0][0])
            why = ("range nuovo, prima %s: si parte dal carico della routine" % before if before
                   else "si riparte dal carico della routine")
        out["line"] = head + "%s (%s%s)" % (fmt_load(base, unit, base_kg), why, last)
        out["html"] = _card(sets, _bold_load(base, unit, base_kg), "🆕", why[0].upper() + why[1:], prev)
        out["load"] = base
        return out

    def at_load(w2):
        return [x for x in w2 if m._w(x) == work_load(w2)]   # le serie a un altro carico si ignorano

    last_sets = at_load(hist[0][1])
    # 2 serie (per gamba: 2 a gamba, cioè 4 righe); con meno serie in routine bastano quelle
    min_sets = min(4 if cfg.get("per_leg") else 2, n)
    top = len(last_sets) >= min_sets and all(x["reps"] >= hi for x in last_sets)
    single = len(last_sets) < min_sets   # troppo poche serie al carico di lavoro: si consolida

    def below(item):
        _d, w2 = item
        s2 = at_load(w2)
        return work_load(w2) == base and sum(1 for x in s2 if x["reps"] < lo) * 2 > len(s2)

    k = scheda["progression"]["down_after_sessions_below_min"]
    if top:
        new = base + step
        goal = "GRADINO +%s kg: tutte le serie a %d, riparti da %d ripetizioni" % (m.fmt_num(step), hi, lo)
        icon, short = "⬆️", "GRADINO +%s kg: riparti da %d ripetizioni" % (m.fmt_num(step), lo)
        out["update"] = new
    elif single:
        new = base
        goal = "consolida %s kg su tutte le serie" % m.fmt_num(base)
        icon, short = "🔁", "Consolida %s kg su tutte le serie" % m.fmt_num(base)
    elif len(hist) >= k and all(below(h) for h in hist[:k]):
        new = max(step, base_kg, base - step)
        goal = "-1 gradino: %d sedute sotto le %d ripetizioni" % (k, lo)
        icon, short = "⬇️", goal
        out["update"] = new
    else:
        new = base
        goal = "stesso carico, obiettivo +1 ripetizione (fino a %d)" % hi
        icon, short = "➡️", "Stesso carico, +1 ripetizione (fino a %d)" % hi
    out["line"] = head + "%s (%s%s)" % (fmt_load(new, unit, base_kg), goal, last)
    out["html"] = _card(sets, _bold_load(new, unit, base_kg), icon, short, prev)
    out["load"] = new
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


def scheda_events(scheda):
    """Comandi di scarico scritti in scheda.json: [(giorno, "anticipa"|"ritarda"|"riparti")]."""
    return [(dt.date.fromisoformat(d), c) for d, c in scheda["deload"].get("commands", [])]


def routine_updates(by_num, sess, scheda, names):
    """[(routine, [esercizi])]: per ogni routine, gli esercizi il cui carico da usare (ultimo
    carico di lavoro valido, o il gradino nuovo) è diverso dal carico scritto nella routine."""
    out = []
    for num in sorted(by_num):
        items = []
        for rex in by_num[num].get("exercises", []):
            a = advise(rex, sess, scheda, names, False)
            if a["load"] is None or a["load"] == a["rload"]:
                continue
            unit = scheda["exercises"].get(rex.get("exercise_template_id"), {}).get("unit")
            tot = " totali" if unit == "manubri" else ""
            now = "ora %s" % m.fmt_num(a["rload"]) if a["rload"] is not None else "ora senza carico"
            items.append("%s %s kg%s (%s)" % (a["name"], m.fmt_num(a["load"]), tot, now))
        if items:
            out.append((routine_label(by_num[num]), items))
    return out


def build_message(workouts, routines, scheda, today, events=None):
    """Messaggio in testo semplice."""
    return compose(workouts, routines, scheda, today, events)[0]


def compose(workouts, routines, scheda, today, events=None):
    """(testo semplice, testo formattato in HTML di Telegram) dello stesso messaggio."""
    if events is None:
        events = scheda_events(scheda)
    by_num = folder_routines(routines, scheda)
    sess, plan, pending = sessions(workouts, by_num, scheda, events)
    for _d, cmd in pending:               # comandi dopo l'ultima seduta: valgono dal giorno dopo
        if _d < today:
            plan.command(cmd)
    num = next_session_num(sess, scheda, today)
    deload = plan.next_is_deload()
    names = italian_names(workouts)
    weekday = m.WEEKDAYS[today.weekday()]
    out = ["Buongiorno Luca — %s %s" % (weekday, today.strftime("%d/%m/%Y"))]
    notes = []                            # [(simbolo, testo)]
    size, length = scheda["rotation_size"], scheda["deload"]["length"]
    label = routine_label(by_num[num])
    nxt = "%s (seduta %d di %d)" % (label, num, size)
    if deload:
        nxt = "SCARICO %d/%d — %s" % (plan.next_index(), length, nxt)

    def esc(s):
        return html.escape(s, quote=False)

    mt = re.match(r"^(.*?)\s*\((.*)\)$", label)       # "5 Lower B (femorali e glutei)"
    short, focus = mt.groups() if mt else (label, "")
    day_txt = "%s %s" % (weekday.capitalize(), today.strftime("%d/%m"))
    load_tag = "🟦 <b>SCARICO %d/%d</b> · " % (plan.next_index(), length) if deload else ""
    place = "seduta %d di %d%s" % (num, size, " · " + esc(focus) if focus else "")

    yesterday = today - dt.timedelta(days=1)
    if any(s["day"] == yesterday and s["num"] == scheda["walk_after_routine"] for s in sess):
        notes.append(("🚶", scheda["walk_line"]))

    days = training_days(workouts, scheda)
    today_done = [w for w in workouts if not m.ignored_workout(w, scheda)
                  and m.to_rome(w["start_time"]).date() == today]
    streak = consecutive_days_before(days, today)
    rest = not today_done and streak >= scheda["rest_after_consecutive_days"]
    remaining = plan.remaining()
    future = predict_days(days, today, not rest, remaining + 1)
    when = future[remaining].strftime("%d/%m")
    footer = []
    next_html = "Prossima seduta: %s<b>%s</b> (%s)" % (load_tag, esc(short), place)
    if today_done:
        title = today_done[-1]["title"].strip()
        out.append("Oggi: allenamento già registrato (%s). Prossima seduta: %s." % (title, nxt))
        blocks = ["<b>%s · Allenamento già registrato</b>\n%s" % (day_txt, esc(title)), next_html]
    elif rest:
        out.append("Oggi: riposo (%d giorni di allenamento di fila). Prossima seduta: %s." % (streak, nxt))
        blocks = ["<b>%s · Riposo</b>\n%d giorni di allenamento di fila" % (day_txt, streak), next_html]
        if scheda.get("pool_line") and num not in scheda.get("pool_not_before_routines", []):
            notes.append(("🏊", scheda["pool_line"]))
    else:
        out.append("Oggi: " + nxt)
        blocks = ["<b>%s · %s</b>\n%s%s" % (day_txt, esc(short), load_tag, place if load_tag else place[0].upper() + place[1:])]
        no_step, drift = [], []
        for i, rex in enumerate(by_num[num].get("exercises", []), 1):
            a = advise(rex, sess, scheda, names, deload)
            out.append(a["line"])  # le note delle routine sono già in Hevy
            blocks.append("<b>%d. %s</b>\n%s" % (i, esc(a["name"]), a["html"]))
            if a["no_step"]:
                no_step.append(a["name"])
            if a["range_drift"]:
                drift.append(a["range_drift"])
        if num in scheda.get("cardio_after_routines", []):
            out.append("- " + scheda["cardio_line"])
            blocks.append("🏃 " + esc(scheda["cardio_line"]))
        if deload:
            notes.insert(0, ("🟦", scheda["deload"]["note"]))
        if no_step:
            notes.append(("⚠️", "Gradino non definito in scheda (uso %s kg): %s." % (
                m.fmt_num(scheda["default_step_kg"]), ", ".join(no_step))))
        if drift:
            notes.append(("⚠️", "Range cambiato in routine: %s. Scrivimelo nella chat dell'agente, "
                                "così la progressione riparte." % ", ".join(drift)))

    # avvisi sullo scarico
    if sess and sess[-1]["deload_last"]:
        nxt_deload = predict_days(days, today, not rest, plan.remaining() + 1)[-1]
        notes.insert(0, ("✅", "Scarico finito. Dalla prossima seduta si torna ai carichi di lavoro. "
                               "Prossimo scarico previsto dal %s." % nxt_deload.strftime("%d/%m")))
    elif not deload and remaining == 5:
        notes.insert(0, ("🟦", "Scarico tra 5 sedute, previsto dal %s (schema 3-1-2-1). "
                               "Per anticiparlo o rimandarlo scrivimelo nella chat dell'agente." % when))
    elif not deload and remaining == 2:
        notes.insert(0, ("🟦", "Scarico tra 2 sedute, previsto dal %s." % when))
    if deload:
        footer.append("Routine Hevy: non toccarle durante lo scarico.")
        foot_html = ["✏️ <b>Routine Hevy:</b> non toccarle durante lo scarico"]
    else:
        ups = routine_updates(by_num, sess, scheda, names)
        footer.append("Routine da aggiornare in Hevy: "
                      + ("; ".join("%s: %s" % (r, ", ".join(items)) for r, items in ups) if ups else "nessuna"))
        foot_html = ["✏️ <b>Da aggiornare in Hevy:</b>" + ("" if ups else " nessuna")]
        for r, items in ups:
            foot_html.append("<u>%s</u>\n%s" % (esc(r), "\n".join("• " + esc(x) for x in items)))
    if deload:
        footer.append("Scarico in corso: %d/%d" % (plan.next_index(), length))
        foot_html.append("📅 <b>Scarico in corso:</b> %d/%d" % (plan.next_index(), length))
    else:
        footer.append("Scarico: tra %d sedute (previsto %s)" % (remaining, when))
        foot_html.append("📅 <b>Scarico:</b> tra %d sedute (previsto %s)" % (remaining, when))

    notes += [("ℹ️", n) for n in scheda.get("general_notes", [])]
    if notes:
        out.append("Note: " + " ".join(n for _i, n in notes))
        blocks.append("\n".join("%s %s" % (i, esc(n)) for i, n in notes))
    out += footer
    blocks.append("\n".join(foot_html))
    return "\n".join(out), "\n\n".join(["Buongiorno Luca"] + blocks)
