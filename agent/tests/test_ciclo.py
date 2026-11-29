"""Test della scheda dal 30/11 (routine della cartella Hevy), con dati inventati."""
import datetime as dt
import io
import json
import os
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
FOLDER = SCHEDA["folder_id"]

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
        self.assertIn("Oggi: 1 Upper pesante (ciclo 1, seduta 1 di 5)", m)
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
        self.assertIn("Oggi: 3 Push (ciclo 1, seduta 3 di 5)", msg(ws, D(2026, 12, 3)))
        ws = [done("2026-12-0%d" % i, i) for i in range(1, 6)]
        self.assertIn("Oggi: 1 Upper pesante (ciclo 2, seduta 1 di 5)", msg(ws, D(2026, 12, 7)))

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
        self.assertIn("Camminata in salita 40-60 minuti", msg(ws, D(2026, 12, 5)))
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
        self.assertIn("Routine da aggiornare in Hevy: Chest Press (Macchina) a 30 kg", m)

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
        self.assertIn("Leg Press Orizzontale (Macchina) a 60 kg", msg(ws, D(2026, 12, 15)))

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


class TestDeload(unittest.TestCase):
    def test_deload_load_rounding(self):
        self.assertEqual(ciclo.deload_load(27.5, 2.5, SCHEDA), 22.5)   # -18%
        self.assertEqual(ciclo.deload_load(18, 2, SCHEDA), 14)         # nessun gradino tra 14,4 e 15,3: il più vicino a 14,85
        self.assertEqual(ciclo.deload_load(70, 5, SCHEDA), 60)         # nessun gradino tra 56 e 59,5: il più vicino a 57,75
        self.assertEqual(ciclo.deload_load(40, 2.5, SCHEDA), 32.5)

    def test_fixed_deload_week(self):
        ws = [done("2026-12-18", 5)]
        m = msg(ws, D(2026, 12, 21))
        self.assertIn("Oggi: SCARICO — 1 Upper pesante", m)
        self.assertIn("— 22,5 kg (SCARICO: -18% da 27,5 kg, RPE 6, niente cedimento", line(m, "Chest Press"))
        self.assertIn("Routine Hevy: non toccarle durante lo scarico.", m)
        self.assertNotIn("Routine da aggiornare", m)

    def test_deload_sessions_do_not_count_and_base_resumes(self):
        ws = [done("2026-12-18", 3, [(CHEST, [st(27.5, 7)] * 3)]),
              done("2026-12-21", 1, [(CHEST, [st(22.5, 8)] * 3)])]       # scarico, al tetto: non conta
        m = msg(ws + [done("2026-12-22", 2)], D(2026, 12, 28))
        self.assertIn("Oggi: 3 Push (ciclo 1, seduta 3 di 5)", m)         # conteggio dei cicli ripartito
        self.assertIn("— 27,5 kg (stesso carico", line(m, "Chest Press"))
        self.assertIn("ultima volta 18/12", line(m, "Chest Press"))

    def test_fifth_cycle_after_reset_is_deload(self):
        ws, day = [], D(2026, 12, 28)
        for _ in range(4):
            for n in range(1, 6):
                ws.append(done(day.isoformat(), n))
                day += dt.timedelta(days=2)
        self.assertIn("Oggi: SCARICO — 1 Upper pesante (ciclo 5, seduta 1 di 5, SCARICO)", msg(ws, day))
        for n in range(1, 6):
            ws.append(done(day.isoformat(), n))
            day += dt.timedelta(days=2)
        self.assertIn("Oggi: 1 Upper pesante (ciclo 6, seduta 1 di 5)", msg(ws, day))


class TestMain(unittest.TestCase):
    def run_main(self, data, today="2026-11-30"):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "f.json")
            with open(p, "w", encoding="utf-8") as f:
                json.dump(data, f)
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                rc = morning.main(["--dry-run", "--fixture", p, "--today", today])
        return rc, out.getvalue(), err.getvalue()

    def test_end_to_end_and_length(self):
        rc, out, _ = self.run_main({"workouts": [], "routines": ROUTINES})
        self.assertEqual(rc, 0)
        self.assertIn("Oggi: 1 Upper pesante", out)
        self.assertLess(len(out), 3500)

    def test_missing_routine_is_an_error(self):
        rc, out, err = self.run_main({"workouts": [], "routines": ROUTINES[:4]})
        self.assertEqual(rc, 1)
        self.assertIn("ERRORE", err)
        self.assertIn("routine 5 non trovate", err)


if __name__ == "__main__":
    unittest.main()
