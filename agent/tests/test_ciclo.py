"""Test della scheda dal 30/11 (routine della cartella Hevy), con dati inventati."""
import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import ciclo  # noqa: E402
import morning  # noqa: E402

D = dt.date
SCHEDA = morning.load_scheda()
SCHEDA["order_overrides"], SCHEDA["deload"]["commands"] = [], []   # richieste vere di Luca: fuori dai test
REAL_RANGES = {tid: x.pop("ranges") for tid, x in SCHEDA["exercises"].items() if "ranges" in x}   # idem i range per data
FOLDER = 4119706

CHEST, TRAZ, TBAR, CURL, CORE = "7EB3F7C3", "72880C57", "08A2974E", "37FCC2BB", "D8911FC4"
LEGP, HIP = "0EB695C9", "68CE0B9B"


def ws_(w, n=3, lo=6, hi=8):
    return [{"type": "warmup", "weight_kg": None, "reps": 8}] + \
           [{"type": "normal", "weight_kg": w, "reps": None, "rep_range": {"start": lo, "end": hi}}] * n


def rt(num, name, exercises):
    return {"id": "r%d" % num, "title": "30/11 - %d %s" % (num, name), "folder_id": FOLDER,
            "exercises": [{"title": t, "exercise_template_id": tid, "sets": sets, "notes": None}
                          for t, tid, sets in exercises]}


ROUTINES = [
    rt(1, "Upper pesante", [("Chest Press (Machine)", CHEST, ws_(27.5)), ("Vertical Traction (Machine)", TRAZ, ws_(40)),
                            ("T Bar Row", TBAR, ws_(15)), ("Bicep Curl (Dumbbell)", CURL, ws_(18, 2, 8, 12))]),
    rt(2, "Lower A (quadricipiti)", [("Leg Press Horizontal (Machine)", LEGP, ws_(70)),
                                     ("Dead Bug", CORE, [{"type": "normal", "weight_kg": None, "reps": 8}] * 3)]),
    rt(3, "Push", [("Chest Press (Machine)", CHEST, ws_(27.5))]),
    rt(4, "Pull", [("Vertical Traction (Machine)", TRAZ, ws_(40))]),
    rt(5, "Lower B (femorali e glutei)", [("Hip Thrust (Machine)", HIP, ws_(42.5))]),
    {"id": "old", "title": "Giorno 1 - Upper A", "folder_id": 999, "exercises": []},
]


def st(w, r, t="normal"):
    return {"type": t, "weight_kg": w, "reps": r}


def done(day, num, exercises=(), title=None, hour=10):
    """Allenamento fatto da una routine della scheda: exercises = [(tid, [set, ...])]."""
    return {"title": title or ROUTINES[num - 1]["title"], "routine_id": "r%d" % num,
            "start_time": "%sT%02d:00:00Z" % (day, hour),
            "exercises": [{"title": tid, "exercise_template_id": tid, "sets": sets} for tid, sets in exercises]}


def msg(workouts, today):
    return ciclo.build_message(workouts, ROUTINES, SCHEDA, today)


def line(m, name):
    return next(l for l in m.splitlines() if l.startswith("- " + name))


class TestRotation(unittest.TestCase):
    def test_starts_from_routine_1_ignoring_old_routines(self):
        old = [{"title": "Giorno 4 - Upper C", "routine_id": "old", "start_time": "2026-11-28T10:00:00Z", "exercises": []}]
        m = msg(old, D(2026, 11, 30))
        self.assertIn("Oggi: 1 Upper pesante (seduta 1 di 5)", m)
        self.assertIn("— 27,5 kg (carico della routine, prima seduta", line(m, "Chest Press"))
        self.assertIn("18 kg totali (9 per mano)", line(m, "Curl Bicipiti"))
        self.assertIn("- Chest Press (Macchina) — 3 serie da 6-8 ripetizioni — 27,5 kg", m)

    def test_routine_notes_not_in_message(self):
        r = json.loads(json.dumps(ROUTINES))
        r[0]["exercises"][0]["notes"] = "Gomiti a 45 gradi."
        self.assertNotIn("Gomiti", ciclo.build_message([], r, SCHEDA, D(2026, 11, 30)))

    def test_one_session_at_top_is_enough(self):
        # regola del coach: basta una seduta con tutte le serie al massimo
        ws = [done("2026-11-30", 1, [(CHEST, [st(27.5, 8)] * 3)]), done("2026-12-01", 2)]
        self.assertIn("GRADINO", line(msg(ws, D(2026, 12, 3)), "Chest Press"))

    def test_next_after_last_and_new_cycle(self):
        ws = [done("2026-11-30", 1), done("2026-12-01", 2)]
        self.assertIn("Oggi: 3 Push (seduta 3 di 5)", msg(ws, D(2026, 12, 3)))
        ws = [done("2026-12-0%d" % i, i) for i in range(1, 6)]
        self.assertIn("Oggi: 1 Upper pesante (seduta 1 di 5)", msg(ws, D(2026, 12, 7)))

    def test_routines_found_by_id_in_any_folder(self):
        sch = json.loads(json.dumps(SCHEDA))
        sch["routine_ids"] = {str(n): "r%d" % n for n in range(1, 6)}
        moved = json.loads(json.dumps(ROUTINES))
        for r in moved:
            r["folder_id"] = None
            r["title"] = r["title"].replace("30/11 - ", "Nuovo nome ")   # spostate e rinominate
        self.assertIn("Oggi: 1 Upper pesante", ciclo.build_message([], moved, sch, D(2026, 11, 30)).replace("Nuovo nome 1 ", "1 "))

    def test_routines_found_by_title_without_folder(self):
        moved = json.loads(json.dumps(ROUTINES))
        for r in moved:
            r["folder_id"] = None
        self.assertEqual(sorted(ciclo.folder_routines(moved, SCHEDA)), [1, 2, 3, 4, 5])

    def test_order_override_then_back_to_normal(self):
        # Push al posto della Lower A: poi 2, 4, 5 e il ciclo nuovo riparte dalla 1
        sch = json.loads(json.dumps(SCHEDA))
        sch["order_overrides"] = [{"from": "2026-12-10", "order": [3, 2, 4, 5]}]
        ws = [done("2026-12-09", 1)]
        for day, num in (("2026-12-10", 3), ("2026-12-12", 2), ("2026-12-14", 4), ("2026-12-16", 5), ("2026-12-18", 1), ("2026-12-20", 2)):
            today = D.fromisoformat(day)
            m = ciclo.build_message(ws, ROUTINES, sch, today)
            self.assertIn("(seduta %d di 5)" % num, m, day)
            ws.append(done(day, num))
        # prima del giorno indicato vale l'ordine normale
        self.assertIn("(seduta 2 di 5)", ciclo.build_message(ws[:1], ROUTINES, dict(sch, order_overrides=[
            {"from": "2026-12-20", "order": [3, 2, 4, 5]}]), D(2026, 12, 11)))

    def test_title_fallback_and_ignored_workouts(self):
        w = done("2026-11-30", 1)
        w.pop("routine_id")
        rec = done("2026-12-01", 2, title="30/11 - 2 Lower A (ricostruita)")
        self.assertIn("Oggi: 2 Lower A", msg([w, rec], D(2026, 12, 3)))

    def test_rest_on_fourth_day_in_a_row(self):
        ws = [done("2026-11-30", 1), done("2026-12-01", 2), done("2026-12-02", 3)]
        m = msg(ws, D(2026, 12, 3))
        self.assertIn("Oggi: riposo (3 giorni di allenamento di fila). Prossima seduta: 4 Pull", m)
        self.assertNotIn("- Trazione", m)
        self.assertIn("Oggi: 4 Pull", msg(ws[1:], D(2026, 12, 3)))

    def test_walk_the_day_after_lower_b(self):
        ws = [done("2026-12-04", 5)]
        self.assertIn("Camminata in salita 45-60 min", msg(ws, D(2026, 12, 5)))
        self.assertNotIn("Camminata", msg(ws, D(2026, 12, 6)))

    def test_already_trained_today(self):
        ws = [done("2026-11-30", 1, hour=5)]
        self.assertIn("Oggi: allenamento già registrato (30/11 - 1 Upper pesante). Prossima seduta: 2 Lower A",
                      msg(ws, D(2026, 11, 30)))


class TestProgression(unittest.TestCase):
    def test_step_when_all_work_sets_at_top(self):
        ws = [done("2026-11-30", 1, [(CHEST, [st(30, 10, "warmup")] + [st(27.5, 8)] * 2 + [st(27.5, 8, "failure")])])]
        ws += [done("2026-12-01", 2)]   # prossima: 3 Push, che ha anche la Chest Press
        m = msg(ws, D(2026, 12, 3))
        self.assertIn("— 30 kg (GRADINO +2,5 kg: tutte le serie a 8, riparti da 6 ripetizioni", line(m, "Chest Press"))
        self.assertIn("Routine da aggiornare in Hevy: 1 Upper pesante: Chest Press (Macchina) 30 kg (ora 27,5); 3 Push: Chest Press (Macchina) 30 kg (ora 27,5)", m)

    def test_step_needs_two_sets_at_work_load(self):
        # carico crescente: una sola serie a 30 -> si consolida 30, niente gradino
        ws = [done("2026-11-30", 1, [(CHEST, [st(25, 8), st(27.5, 8), st(30, 8)])]), done("2026-12-01", 2)]
        m = msg(ws, D(2026, 12, 3))
        self.assertIn("— 30 kg (consolida 30 kg su tutte le serie; ultima volta 30/11", line(m, "Chest Press"))
        self.assertIn("Chest Press (Macchina) 30 kg (ora 27,5)", m)
        # due serie al carico di lavoro, entrambe al massimo: gradino
        ws = [done("2026-11-30", 1, [(CHEST, [st(20, 8), st(24, 8), st(24, 8), st(20, 9)])]), done("2026-12-01", 2)]
        self.assertIn("— 26,5 kg (GRADINO", line(msg(ws, D(2026, 12, 3)), "Chest Press"))

    def test_single_work_set_routine_is_enough(self):
        r = json.loads(json.dumps(ROUTINES))
        r[2]["exercises"][0]["sets"] = ws_(27.5, n=1)
        ws = [done("2026-11-30", 1, [(CHEST, [st(27.5, 8)])]), done("2026-12-01", 2)]
        self.assertIn("GRADINO", line(ciclo.build_message(ws, r, SCHEDA, D(2026, 12, 3)), "Chest Press"))

    def test_calf_press_and_seated_calf_separate(self):
        CALF, CPRESS = "062AB91A", "91237BDD"
        r = json.loads(json.dumps(ROUTINES))
        r[1]["exercises"].append({"title": "Calf Press (Machine)", "exercise_template_id": CPRESS, "notes": None,
                                  "sets": [{"type": "normal", "weight_kg": None, "rep_range": {"start": 12, "end": 15}}] * 3})
        r[4]["exercises"].append({"title": "Seated Calf Raise", "exercise_template_id": CALF, "notes": None, "sets": ws_(10, 3, 15, 20)})
        ws = [done("2026-12-04", 5, [(CALF, [st(10, 16)] * 3)]),
              done("2026-12-05", 2, [(CALF, [st(10, 20)] * 3)])]          # seduta della routine 2: non conta
        m = ciclo.build_message(ws + [done("2026-12-07", 3), done("2026-12-08", 4)], r, SCHEDA, D(2026, 12, 10))
        self.assertIn("— 10 kg di dischi (stesso carico", line(m, "Calf Raise Seduto"))
        self.assertIn("ultima volta 04/12", line(m, "Calf Raise Seduto"))
        m = ciclo.build_message(ws + [done("2026-12-07", 3), done("2026-12-08", 4), done("2026-12-09", 5), done("2026-12-11", 1)],
                                r, SCHEDA, D(2026, 12, 13))
        self.assertIn("- Calf Press (Macchina) — 3 serie da 12-15 ripetizioni — da tarare", m)

    def lower_b(self, *exercises):
        """Routine con una Lower B fatta degli esercizi dati: (titolo, codice, serie)."""
        r = json.loads(json.dumps(ROUTINES))
        r[4]["exercises"] = [{"title": n, "exercise_template_id": tid, "sets": sets, "notes": None}
                             for n, tid, sets in exercises]
        return r

    def test_barbell_deadlift_continues_dumbbell_history(self):
        RDL_DB, RDL_BB = "72CFFAD5", "2B4B7310"
        r = self.lower_b(("Romanian Deadlift (Barbell)", RDL_BB, ws_(27.5)))
        cycle = [done("2026-12-27", 1), done("2026-12-28", 2), done("2026-12-30", 3), done("2026-12-31", 4)]
        ws = [done("2026-12-25", 5, [(RDL_DB, [st(20, 8), st(25, 8), st(25, 12)])])]     # segnata sotto i manubri
        m = ciclo.build_message(ws + cycle, r, SCHEDA, D(2027, 1, 2))
        self.assertIn("— 27,5 kg (barra compresa) (GRADINO +2,5 kg", line(m, "Stacco da Terra Rumeno (Bilanciere)"))
        self.assertIn("ultima volta 25/12", line(m, "Stacco da Terra Rumeno (Bilanciere)"))
        self.assertIn("Routine da aggiornare in Hevy: nessuna", m)
        # la seduta sotto il codice nuovo, più recente, diventa la base
        ws += cycle + [done("2027-01-02", 5, [(RDL_BB, [st(27.5, 7)] * 3)])]
        ws += [done("2027-01-04", 1), done("2027-01-05", 2), done("2027-01-07", 3), done("2027-01-08", 4)]
        self.assertIn("— 27,5 kg (barra compresa) (stesso carico", line(
            ciclo.build_message(ws, r, SCHEDA, D(2027, 1, 10)), "Stacco da Terra Rumeno (Bilanciere)"))

    def test_single_leg_press_calibrated_then_step_10(self):
        SLP = "3FD83744"
        sets = [{"type": "normal", "weight_kg": None, "rep_range": {"start": 10, "end": 15}}] * 4
        r = self.lower_b(("Single Leg Press (Machine)", SLP, sets))
        before = [done("2026-12-04", 4)]
        self.assertIn("- Single Leg Press (Macchina) — 4 serie (2 per gamba) da 10-15 ripetizioni — da tarare: "
                      "scegli il carico con RPE 8", ciclo.build_message(before, r, SCHEDA, D(2026, 12, 6)))
        ws = before + [done("2026-12-06", 5, [(SLP, [st(30, 15)] * 4)]), done("2026-12-08", 1), done("2026-12-09", 2),
                       done("2026-12-11", 3), done("2026-12-12", 4)]
        self.assertIn("— 40 kg (GRADINO +10 kg", line(ciclo.build_message(ws, r, SCHEDA, D(2026, 12, 14)), "Single Leg Press"))
        # 2 righe al carico più alto sono una serie per gamba: non bastano, si consolida
        ws[1] = done("2026-12-06", 5, [(SLP, [st(30, 15), st(30, 15), st(40, 15), st(40, 15)])])
        self.assertIn("— 40 kg (consolida 40 kg su tutte le serie", line(
            ciclo.build_message(ws, r, SCHEDA, D(2026, 12, 14)), "Single Leg Press"))

    def test_hip_thrust_includes_empty_machine(self):
        ws = [done("2026-12-04", 5, [(HIP, [st(45, 8)] * 3)]), done("2026-12-06", 1), done("2026-12-07", 2),
              done("2026-12-09", 3), done("2026-12-10", 4)]
        self.assertIn("— 50 kg (macchina 35 + 15 di dischi) (GRADINO +5 kg", line(msg(ws, D(2026, 12, 12)), "Hip Thrust"))
        self.assertEqual(ciclo.fmt_load(35, "macchina e dischi", 35), "35 kg (macchina 35 scarica)")

    def test_exercise_added_outside_its_routine_is_ignored(self):
        # Chest Press aggiunta in una Lower A, che non la prevede: resta la seduta della routine 1
        ws = [done("2026-11-30", 1, [(CHEST, [st(27.5, 7)] * 3)]), done("2026-12-01", 2, [(CHEST, [st(40, 8)] * 3)])]
        self.assertIn("— 27,5 kg (stesso carico, obiettivo +1 ripetizione (fino a 8); ultima volta 30/11",
                      line(msg(ws, D(2026, 12, 3)), "Chest Press"))

    def test_routine_load_is_most_frequent_then_highest(self):
        r = json.loads(json.dumps(ROUTINES))
        sets = ws_(27.5)
        for loads, now in (((30, 27.5, 30), "ora 30"), ((25, 27.5, 30), "ora 30"), ((25, 25, 30), "ora 25")):
            r[2]["exercises"][0]["sets"] = [sets[0]] + [dict(sets[1], weight_kg=w) for w in loads]
            ws = [done("2026-11-30", 1, [(CHEST, [st(35, 7)] * 3)]), done("2026-12-01", 2)]
            m = ciclo.build_message(ws, r, SCHEDA, D(2026, 12, 3))
            self.assertIn("3 Push: Chest Press (Macchina) 35 kg (%s)" % now, m)

    def test_tbar_step_2_5(self):
        ws = [done("2026-11-30", 1, [(TBAR, [st(15, 8), st(17.5, 8), st(17.5, 8)])]), done("2026-12-01", 2)]
        m = ciclo.build_message(ws + [done("2026-12-03", 3), done("2026-12-04", 4), done("2026-12-05", 5)],
                                ROUTINES, SCHEDA, D(2026, 12, 7))
        self.assertIn("— 20 kg di dischi (GRADINO +2,5 kg", line(m, "Rematore T Bar"))

    def test_routine_updates_list_every_difference(self):
        # Chest Press al tetto (gradino) e Trazione a un carico diverso dalla routine, senza gradino
        ws = [done("2026-11-30", 1, [(CHEST, [st(30, 8)] * 3), (TRAZ, [st(42.5, 7)] * 3), (CURL, [st(18, 10)] * 2)])]
        m = msg(ws, D(2026, 12, 1))
        self.assertIn("Routine da aggiornare in Hevy: 1 Upper pesante: Chest Press (Macchina) 32,5 kg (ora 27,5), "
                      "Trazione verticale (macchina) 42,5 kg (ora 40); 3 Push: Chest Press (Macchina) 32,5 kg (ora 27,5); "
                      "4 Pull: Trazione verticale (macchina) 42,5 kg (ora 40)", m)
        self.assertNotIn("Curl Bicipiti (Manubrio) 18", m)     # uguale alla routine: non serve
        # anche nei giorni di riposo
        rest = ws + [done("2026-12-01", 2), done("2026-12-02", 3, [(CHEST, [st(32.5, 6)] * 3)])]
        self.assertIn("Oggi: riposo", msg(rest, D(2026, 12, 3)))
        self.assertIn("Routine da aggiornare in Hevy: 1 Upper pesante: Chest Press (Macchina) 32,5 kg (ora 27,5)", msg(rest, D(2026, 12, 3)))

    def test_calibrated_load_goes_to_routine(self):
        ws = [done("2026-11-30", 1, [(TBAR, [st(17.5, 7)] * 3)])]
        self.assertIn("Rematore T Bar 17,5 kg (ora 15)", msg(ws, D(2026, 12, 1)))

    def test_same_load_plus_one_rep(self):
        ws = [done("2026-11-30", 1, [(CHEST, [st(27.5, 8), st(27.5, 7), st(27.5, 6)])]), done("2026-12-01", 2)]
        m = msg(ws, D(2026, 12, 3))
        self.assertIn("— 27,5 kg (stesso carico, obiettivo +1 ripetizione (fino a 8); ultima volta 30/11: 3x8/7/6",
                      line(m, "Chest Press"))
        self.assertIn("Routine da aggiornare in Hevy: nessuna", m)

    def test_dropset_and_warmup_not_counted(self):
        ws = [done("2026-11-30", 1, [(CHEST, [st(27.5, 8)] * 3 + [st(20, 4, "dropset")])]), done("2026-12-01", 2)]
        self.assertIn("GRADINO", line(msg(ws, D(2026, 12, 3)), "Chest Press"))

    def test_down_after_two_sessions_below_min(self):
        low = [(LEGP, [st(70, 5), st(70, 5), st(70, 6)])]
        days = ["2026-11-30", "2026-12-01", "2026-12-03", "2026-12-04", "2026-12-06",
                "2026-12-07", "2026-12-09", "2026-12-10", "2026-12-12", "2026-12-13"]
        ws = [done(d, (i + 1) % 5 + 1, low if i % 5 == 0 else ()) for i, d in enumerate(days)]
        self.assertIn("— 60 kg (-1 gradino: 2 sedute sotto le 6 ripetizioni",
                      line(msg(ws, D(2026, 12, 15)), "Leg Press"))
        self.assertIn("2 Lower A (quadricipiti): Leg Press Orizzontale (Macchina) 60 kg (ora 70)", msg(ws, D(2026, 12, 15)))

    def test_one_session_below_min_is_not_enough(self):
        ws = [done("2026-11-30", 2, [(LEGP, [st(70, 5)] * 3)]), done("2026-12-01", 3), done("2026-12-03", 4),
              done("2026-12-04", 5), done("2026-12-06", 1)]
        self.assertIn("— 70 kg (stesso carico", line(msg(ws, D(2026, 12, 8)), "Leg Press"))

    def test_vertical_traction_shared_between_1_and_4(self):
        ws = [done("2026-11-30", 1, [(TRAZ, [st(40, 8)] * 3)]), done("2026-12-01", 2), done("2026-12-03", 3)]
        self.assertIn("— 42,5 kg (GRADINO", line(msg(ws, D(2026, 12, 5)), "Trazione"))

    def test_calibration_then_used_load_is_the_base(self):
        m = msg([], D(2026, 11, 30))
        self.assertIn("— da tarare: scegli il carico con RPE 8 (in routine 15 kg di dischi)", line(m, "Rematore T Bar"))
        ws = [done("2026-11-30", 1, [(TBAR, [st(20, 7)] * 3)])] + [done("2026-12-0%d" % i, i) for i in range(2, 6)]
        self.assertIn("— 20 kg di dischi (stesso carico", line(msg(ws, D(2026, 12, 7)), "Rematore T Bar"))

    def test_core_without_progression(self):
        m = msg([done("2026-11-30", 1)], D(2026, 12, 1))
        self.assertIn("- Dead Bug — 3 serie da 8 ripetizioni (niente progressione)", m)


class TestRangeChange(unittest.TestCase):
    """Dal 10/12 la Chest Press passa da 6-8 a 8-12 (routine 1 e 3)."""
    def setUp(self):
        self.sch = json.loads(json.dumps(SCHEDA))
        self.sch["exercises"][CHEST]["ranges"] = {"2026-11-30": "6-8", "2026-12-10": "8-12"}
        self.routines = json.loads(json.dumps(ROUTINES))
        for r in self.routines[0], self.routines[2]:
            r["exercises"][0]["sets"] = ws_(25, 3, 8, 12)

    def msg(self, ws, today):
        return ciclo.build_message(ws, self.routines, self.sch, today)

    def test_first_session_uses_routine_load_then_normal_progression(self):
        ws = [done("2026-12-04", 1, [(CHEST, [st(30, 8)] * 3)]), done("2026-12-05", 2)]      # al tetto del range vecchio
        m = self.msg(ws, D(2026, 12, 10))
        self.assertIn("— 3 serie da 8-12 ripetizioni — 25 kg (range nuovo, prima 6-8: si parte dal carico della routine; "
                      "ultima volta 04/12: 3x8 a 30 kg)", line(m, "Chest Press"))
        self.assertIn("Routine da aggiornare in Hevy: nessuna", m)
        ws += [done("2026-12-10", 3, [(CHEST, [st(25, 12)] * 3)]), done("2026-12-12", 4), done("2026-12-13", 5)]
        self.assertIn("— 27,5 kg (GRADINO", line(self.msg(ws, D(2026, 12, 15)), "Chest Press"))

    def test_sessions_below_min_of_old_range_do_not_count(self):
        # una sola seduta sotto il minimo col range nuovo: niente -1 gradino, anche se quella prima era a 7
        ws = [done("2026-12-04", 1, [(CHEST, [st(25, 7)] * 3)]), done("2026-12-05", 2),
              done("2026-12-10", 3, [(CHEST, [st(25, 7)] * 3)]), done("2026-12-12", 4), done("2026-12-13", 5)]
        self.assertIn("— 25 kg (stesso carico", line(self.msg(ws, D(2026, 12, 15)), "Chest Press"))

    def test_calibrated_exercise_is_not_calibrated_again(self):
        self.sch["exercises"][TBAR]["ranges"] = {"2026-11-30": "6-8", "2026-12-10": "8-12"}
        self.routines[0]["exercises"][2]["sets"] = ws_(20, 3, 8, 12)
        ws = [done("2026-12-04", 1, [(TBAR, [st(22.5, 8)] * 3)])] + [done("2026-12-%02d" % d, n) for d, n in ((5, 2), (7, 3), (8, 4), (9, 5))]
        self.assertIn("— 20 kg di dischi (range nuovo, prima 6-8", line(self.msg(ws, D(2026, 12, 11)), "Rematore T Bar"))

    def test_restart_without_known_range(self):
        # nessun range prima della data: si riparte dalla routine (es. esercizio rimesso in scheda leggero)
        self.sch["exercises"][CHEST]["ranges"] = {"2026-12-10": "8-12"}
        ws = [done("2026-12-04", 1, [(CHEST, [st(40, 12)] * 3)]), done("2026-12-05", 2)]
        self.assertIn("— 25 kg (si riparte dal carico della routine; ultima volta 04/12", line(self.msg(ws, D(2026, 12, 10)), "Chest Press"))

    def test_range_changed_in_hevy_but_not_recorded(self):
        for r in self.routines[0], self.routines[2]:
            r["exercises"][0]["sets"] = ws_(20, 3, 12, 15)
        ws = [done("2026-12-11", 1, [(CHEST, [st(25, 12)] * 3)]), done("2026-12-12", 2)]
        m = self.msg(ws, D(2026, 12, 14))
        self.assertIn("— 20 kg (range nuovo, prima 8-12", line(m, "Chest Press"))
        self.assertIn("Range cambiato in routine: Chest Press (Macchina) 8-12 -> 12-15. Scrivimelo", m)

    def test_real_ranges_are_well_formed(self):
        for tid, r in REAL_RANGES.items():
            self.assertTrue(r, tid)
            for day, rng in r.items():
                D.fromisoformat(day)
                self.assertRegex(rng, r"^\d+-\d+$")


class TestFormatted(unittest.TestCase):
    """Versione formattata (HTML di Telegram) dello stesso messaggio."""
    def html(self, ws, today, routines=ROUTINES, scheda=SCHEDA):
        h = ciclo.compose(ws, routines, scheda, today)[1]
        stack = []                                  # Telegram rifiuta tag non previsti o non chiusi
        for close, tag in re.findall(r"<(/?)([^>]*)>", h):
            self.assertIn(tag, ("b", "i", "u"))
            if close:
                self.assertEqual(stack.pop(), tag)
            else:
                stack.append(tag)
        self.assertEqual(stack, [])
        return h

    def test_training_day(self):
        ws = [done("2026-11-30", 1, [(CHEST, [st(27.5, 8)] * 3)]), done("2026-12-01", 2)]
        h = self.html(ws, D(2026, 12, 3))
        self.assertTrue(h.startswith("Buongiorno Luca\n\n<b>Giovedì 03/12 · 3 Push</b>\nSeduta 3 di 5\n\n<b>1. Chest Press (Macchina)</b>\n"
                                     "3 × 6-8 · <b>30 kg</b>\n⬆️ GRADINO +2,5 kg: riparti da 6 ripetizioni\n"
                                     "<i>30/11: 3x8 a 27,5 kg</i>\n\n🏃 Cardio leggero"))
        self.assertIn("✏️ <b>Da aggiornare in Hevy:</b>\n<u>1 Upper pesante</u>\n• Chest Press (Macchina) 30 kg (ora 27,5)", h)
        self.assertTrue(h.endswith("📅 <b>Scarico:</b> tra 18 sedute (previsto 28/12)"))

    def test_every_kind_of_day(self):
        ws = [done("2026-12-01", 1), done("2026-12-02", 2), done("2026-12-03", 3)]
        h = self.html(ws, D(2026, 12, 4))
        self.assertIn("<b>Venerdì 04/12 · Riposo</b>\n3 giorni di allenamento di fila\n\nProssima seduta: <b>4 Pull</b> (seduta 4 di 5)", h)
        self.assertIn("🏊 Piscina", h)
        self.assertTrue(h.startswith("Buongiorno Luca\n\n"))
        self.assertIn("· Allenamento già registrato</b>\n30/11 - 1 Upper pesante", self.html([done("2026-11-30", 1, hour=5)], D(2026, 11, 30)))
        sch = json.loads(json.dumps(SCHEDA))
        sch["deload"]["commands"] = [["2026-12-02", "anticipa"]]
        h = self.html([done("2026-12-01", 1)], D(2026, 12, 3), scheda=sch)
        self.assertIn("· 2 Lower A</b>\n🟦 <b>SCARICO 1/5</b> · seduta 2 di 5 · quadricipiti", h)
        self.assertIn("🟦 SCARICO -14% da 70 kg: RPE 6, niente cedimento", h)

    def test_same_exercises_and_loads_as_plain_text(self):
        ws = [done("2026-11-30", 1, [(CHEST, [st(25, 8), st(30, 8)]), (TBAR, [st(17.5, 7)] * 3), (CURL, [st(18, 12)] * 2)])]
        for day in (1, 3):
            text, h = ciclo.compose(ws, ROUTINES, SCHEDA, D(2026, 12, day))
            plain = [l.split(" — ")[0][2:] for l in text.splitlines() if l.startswith("- ") and " — " in l]
            self.assertEqual(re.findall(r"<b>\d+\. (.*?)</b>", h), plain)

    def test_special_characters_escaped(self):
        r = json.loads(json.dumps(ROUTINES))
        r[0]["title"] = "30/11 - 1 Upper <pesante> & co"
        self.assertIn("1 Upper &lt;pesante&gt; &amp; co</b>", self.html([], D(2026, 11, 30), routines=r))


class TestReminders(unittest.TestCase):
    def test_cardio_after_1_3_4_only(self):
        ws, day = [], D(2026, 11, 30)
        for num in range(1, 6):
            m = msg(ws, day)
            self.assertIn("(seduta %d di 5)" % num, m)
            self.assertEqual("- Cardio leggero 15-20 min (cyclette" in m, num in (1, 3, 4), num)
            ws.append(done(day.isoformat(), num))
            day += dt.timedelta(days=2)

    def test_pool_on_rest_days_but_not_before_a_lower(self):
        ws = [done("2026-12-01", 1), done("2026-12-02", 2), done("2026-12-03", 3)]
        self.assertIn("Piscina una volta a settimana, 30-45 min facili; stop se la spalla fa male.", msg(ws, D(2026, 12, 4)))  # poi 4 Pull
        ws = [done("2026-12-01", 2), done("2026-12-02", 3), done("2026-12-03", 4)]
        m = msg(ws, D(2026, 12, 4))                                                                                            # poi 5 Lower B
        self.assertIn("Oggi: riposo", m)
        self.assertNotIn("Piscina", m)
        self.assertNotIn("Piscina", msg([], D(2026, 12, 4)))            # giorno di allenamento


class TestDeload(unittest.TestCase):
    def test_deload_load_rounding(self):
        self.assertEqual(ciclo.deload_load(27.5, 2.5, SCHEDA), 22.5)   # -18%
        self.assertEqual(ciclo.deload_load(18, 2, SCHEDA), 14)         # nessun gradino tra 14,4 e 15,3: il più vicino a 14,85
        self.assertEqual(ciclo.deload_load(70, 5, SCHEDA), 60)         # nessun gradino tra 56 e 59,5: il più vicino a 57,75
        self.assertEqual(ciclo.deload_load(40, 2.5, SCHEDA), 32.5)

    def test_hip_thrust_deload_never_below_empty_machine(self):
        self.assertEqual(ciclo.deload_load(50, 5, SCHEDA, 35), 40)
        self.assertEqual(ciclo.deload_load(40, 5, SCHEDA, 35), 35)
        self.assertEqual(ciclo.deload_load(35, 5, SCHEDA, 35), 35)     # senza limite sarebbe 30
        self.assertEqual(ciclo.deload_load(35, 5, SCHEDA), 30)

    def heavy_block(self, n, start=D(2026, 11, 30), extra=()):
        """n sedute pesanti con lo schema 3-1-2-1 (lun-mar, gio-sab)."""
        ws, day, k = [], start, 0
        while k < n:
            if day.weekday() in (0, 1, 3, 4, 5):
                ws.append(done(day.isoformat(), k % 5 + 1, extra))
                k += 1
            day += dt.timedelta(days=1)
        return ws

    def test_status_line_and_predicted_date(self):
        m = msg([], D(2026, 11, 30))
        self.assertTrue(m.endswith("Scarico: tra 20 sedute (previsto 28/12)"))

    def test_warnings_at_5_and_2_sessions(self):
        ws = self.heavy_block(15)                       # ultima seduta sab 19/12
        m = msg(ws, D(2026, 12, 21))
        self.assertIn("Note: Scarico tra 5 sedute, previsto dal 28/12 (schema 3-1-2-1).", m)
        self.assertIn("Per anticiparlo o rimandarlo scrivimelo nella chat dell'agente.", m)
        self.assertNotIn("/anticipascarico", m)
        m = msg(self.heavy_block(18), D(2026, 12, 25))  # ultima seduta gio 24/12
        self.assertIn("Scarico tra 2 sedute, previsto dal 28/12.", m)

    def test_deload_after_20_heavy_sessions(self):
        ws = self.heavy_block(20)
        m = msg(ws, D(2026, 12, 28))
        self.assertIn("Oggi: SCARICO 1/5 — 1 Upper pesante (seduta 1 di 5)", m)
        self.assertIn("— 22,5 kg (SCARICO: -18% da 27,5 kg, RPE 6, niente cedimento", line(m, "Chest Press"))
        self.assertIn("Routine Hevy: non toccarle durante lo scarico.", m)
        self.assertNotIn("Routine da aggiornare", m)
        self.assertTrue(m.endswith("Scarico in corso: 1/5"))

    def test_deload_sessions_do_not_count_and_base_resumes(self):
        ws = self.heavy_block(20, extra=[(CHEST, [st(27.5, 7)] * 3)])
        day = D(2026, 12, 28)
        for k in range(5):                              # 5 sedute di scarico, al tetto: non contano
            ws.append(done((day + dt.timedelta(days=k)).isoformat(), k + 1, [(CHEST, [st(22.5, 8)] * 3)]))
        m = msg(ws, D(2027, 1, 3))
        self.assertIn("Scarico finito. Dalla prossima seduta si torna ai carichi di lavoro. Prossimo scarico previsto dal", m)
        self.assertIn("— 27,5 kg (stesso carico", line(m, "Chest Press"))
        self.assertIn("ultima volta 24/12", line(m, "Chest Press"))      # ultima routine pesante che la prevede (3 Push)
        self.assertIn("Scarico: tra 20 sedute", m)

    def test_only_sets_at_work_load_count(self):
        ws = [done("2026-11-30", 1, [(CHEST, [st(27.5, 8)] * 3 + [st(32.5, 3)])]), done("2026-12-01", 2)]
        self.assertIn("GRADINO", line(msg(ws, D(2026, 12, 3)), "Chest Press"))

    def test_predict_days_pattern(self):
        days = [D(2026, 11, 26), D(2026, 11, 27), D(2026, 11, 28)]   # blocco da 3 finito sabato
        self.assertEqual(ciclo.predict_days(days, D(2026, 11, 30), True, 6),
                         [D(2026, 11, 30), D(2026, 12, 1), D(2026, 12, 3), D(2026, 12, 4), D(2026, 12, 5), D(2026, 12, 7)])
        days = [D(2026, 12, 3)]                                        # blocco da 3 iniziato ieri
        self.assertEqual(ciclo.predict_days(days, D(2026, 12, 4), True, 3),
                         [D(2026, 12, 4), D(2026, 12, 5), D(2026, 12, 7)])


class TestCommands(unittest.TestCase):
    def plan_after(self, n_heavy, cmds=()):
        p = ciclo.DeloadPlan(SCHEDA)
        for _ in range(n_heavy):
            p.add_session({})
        return p, [p.command(c) for c in cmds]

    def test_anticipate(self):
        p, r = self.plan_after(7, ["anticipa"])
        self.assertEqual(r, ["ok"])
        self.assertTrue(p.next_is_deload())
        for k in range(5):
            s = {}
            p.add_session(s)
            self.assertEqual(s["deload_idx"], k + 1)
        self.assertEqual(p.remaining(), 20)

    def test_delay_max_two_in_a_row(self):
        p, r = self.plan_after(18, ["ritarda", "ritarda", "ritarda"])
        self.assertEqual(r, ["ok", "ok", "limite"])
        self.assertEqual(p.remaining(), 12)             # 30 sedute pesanti al massimo

    def test_commands_ignored_during_deload(self):
        p, _ = self.plan_after(20)
        p.add_session({})
        self.assertEqual([p.command("anticipa"), p.command("ritarda")], ["in_corso", "in_corso"])

    def test_commands_from_scheda(self):
        sch = json.loads(json.dumps(SCHEDA))
        self.assertEqual(sch["deload"]["commands"], [])
        sch["deload"]["commands"] = [["2026-12-01", "ritarda"]]
        m = ciclo.build_message([done("2026-11-30", 1)], ROUTINES, sch, D(2026, 12, 2))
        self.assertIn("Scarico: tra 24 sedute", m)
        m = ciclo.build_message([done("2026-11-30", 1)], ROUTINES, sch, D(2026, 12, 1))   # vale dal giorno dopo
        self.assertIn("Scarico: tra 19 sedute", m)

    def test_restart_count_after_a_pause(self):
        ws = [done("2026-12-0%d" % d, d) for d in range(1, 6)] + [done("2026-12-22", 1), done("2026-12-23", 2)]
        sch = json.loads(json.dumps(SCHEDA))
        sch["deload"]["commands"] = [["2026-12-21", "riparti"]]
        self.assertIn("Scarico: tra 18 sedute", ciclo.build_message(ws, ROUTINES, sch, D(2026, 12, 25)))   # contano solo le ultime 2
        self.assertIn("Scarico: tra 13 sedute", msg(ws, D(2026, 12, 25)))                                  # senza comando: 7

    def test_events_apply_from_next_day(self):
        ws = [done("2026-11-30", 1), done("2026-12-01", 2)]
        m = ciclo.build_message(ws, ROUTINES, SCHEDA, D(2026, 12, 3), events=[(D(2026, 12, 2), "anticipa")])
        self.assertIn("Oggi: SCARICO 1/5 — 3 Push", m)


class TestMain(unittest.TestCase):
    def run_main(self, data, today="2026-11-30", extra=()):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = morning.main(["--dry-run", "--fixture", p, "--today", today, *extra])
        return rc, out.getvalue(), err.getvalue()

    def test_end_to_end_and_length(self):
        rc, out, _ = self.run_main({"workouts": [], "routines": ROUTINES})
        self.assertEqual(rc, 0)
        self.assertIn("Lunedì 30/11 · 1 Upper pesante", out)
        self.assertNotIn("<b>", out)
        self.assertLess(len(out), 3500)

    def test_plain_text_option(self):
        rc, out, _ = self.run_main({"workouts": [], "routines": ROUTINES}, extra=["--testo"])
        self.assertEqual(rc, 0)
        self.assertIn("Oggi: 1 Upper pesante (seduta 1 di 5)", out)

    def test_missing_routine_is_an_error(self):
        rc, out, err = self.run_main({"workouts": [], "routines": ROUTINES[:4]})
        self.assertEqual(rc, 1)
        self.assertIn("ERRORE", err)
        self.assertIn("routine 5 della scheda non trovate in Hevy", err)


if __name__ == "__main__":
    unittest.main()
