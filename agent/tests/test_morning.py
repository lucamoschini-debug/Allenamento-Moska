"""Test di morning.py ed export_coach.py con dati inventati: python -m unittest discover -s agent/tests"""
import datetime as dt
import io
import json
import os
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
import morning  # noqa: E402

D = dt.date


class TestTime(unittest.TestCase):
    def test_utc_to_rome_dst(self):
        self.assertEqual(morning.to_rome("2026-10-10T22:30:00+00:00").date(), D(2026, 10, 11))
        self.assertEqual(morning.to_rome("2026-11-10T23:30:00Z").date(), D(2026, 11, 11))
        self.assertEqual(morning.to_rome("2026-11-10T22:30:00Z").date(), D(2026, 11, 10))


class TestHelpers(unittest.TestCase):
    def test_ignored_workouts(self):
        sch = morning.load_scheda()
        self.assertTrue(morning.ignored_workout({"title": " Core Completo"}, sch))
        self.assertTrue(morning.ignored_workout({"title": "Pushdown con corda (ricostruita, parziale)"}, sch))
        self.assertFalse(morning.ignored_workout({"title": "30/11 - 2 Lower A (quadricipiti e core)"}, sch))

    def test_numbers(self):
        self.assertEqual(morning.fmt_num(22.5), "22,5")
        self.assertEqual(morning.fmt_num(20.0), "20")
        self.assertEqual(morning.round_step(57.75, 5), 60)
        self.assertEqual(morning.round_step(14.85, 2), 14)


class TestErrors(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            rc = morning.main(argv)
        return rc, out.getvalue(), err.getvalue()

    def test_error_is_sent_to_telegram(self):
        with mock.patch.object(morning, "fetch_workouts", side_effect=morning.FetchError("Hevy ha risposto HTTP 503 su /v1/workouts")), \
                mock.patch.object(morning, "telegram_send", return_value=1) as send:
            rc, _, err = self.run_main([])
        self.assertEqual(rc, 1)
        self.assertIn("ERRORE: Hevy ha risposto HTTP 503", err)
        send.assert_called_once_with("Messaggio del mattino non calcolato: Hevy ha risposto HTTP 503 su /v1/workouts. "
                                     "Riprovo domani alle 07:54.")

    def test_no_telegram_in_dry_run(self):
        with mock.patch.object(morning, "fetch_workouts", side_effect=morning.FetchError("x")), \
                mock.patch.object(morning, "telegram_send") as send:
            rc, _, _ = self.run_main(["--dry-run"])
        self.assertEqual(rc, 1)
        send.assert_not_called()

    def test_token_redacted_in_error_notice(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:SEGRETO"}), \
                mock.patch.object(morning, "fetch_workouts", side_effect=ValueError("boom 123:SEGRETO")), \
                mock.patch.object(morning, "telegram_send", return_value=1) as send:
            rc, _, err = self.run_main([])
        self.assertNotIn("SEGRETO", err)
        self.assertNotIn("SEGRETO", send.call_args[0][0])
        self.assertIn("errore imprevisto (ValueError: boom ***)", send.call_args[0][0])

    def test_failed_notice_is_reported(self):
        with mock.patch.object(morning, "fetch_workouts", side_effect=morning.FetchError("Hevy non raggiungibile")), \
                mock.patch.object(morning, "telegram_send", side_effect=morning.FetchError("Telegram ha risposto HTTP 401")):
            rc, _, err = self.run_main([])
        self.assertEqual(rc, 1)
        self.assertIn("anche l'avviso su Telegram non è partito", err)


class TestArchive(unittest.TestCase):
    def test_storico(self):
        sys.path.insert(0, os.path.dirname(HERE))
        import export_coach
        st = morning.load_scheda(export_coach.STORICO)
        self.assertTrue(export_coach.old_deload(st, D(2026, 10, 27)))
        self.assertTrue(export_coach.old_deload(st, D(2026, 11, 2)))
        self.assertFalse(export_coach.old_deload(st, D(2026, 11, 3)))
        self.assertEqual(len(st["routine"]), 5)
        self.assertIn("37FCC2BB", st["manubri_totale"])
        self.assertEqual(export_coach.old_ranges(st)["7EB3F7C3"], "10-12")


class TestSafety(unittest.TestCase):
    def test_export_only_reads_hevy(self):
        with open(os.path.join(os.path.dirname(HERE), "export_coach.py"), encoding="utf-8") as f:
            src = f.read()
        for bad in ("urllib", "requests", "method=", "data=", "telegram"):
            self.assertNotIn(bad, src)

    def test_host_allowlist(self):
        with self.assertRaises(morning.FetchError):
            morning._check_host("https://example.com/x")

    def test_only_get_to_hevy(self):
        with open(morning.__file__, encoding="utf-8") as f:
            src = f.read()
        for verb in ('method="PUT"', 'method="DELETE"', 'method="PATCH"'):
            self.assertNotIn(verb, src)
        hevy_fn = src.split("def hevy_get")[1].split("def fetch_workouts")[0]
        self.assertNotIn("data=", src.split("def fetch_routines")[1].split("def telegram_send")[0])
        self.assertIn('method="GET"', hevy_fn)
        self.assertNotIn("data=", hevy_fn)

    def test_no_incoming_telegram(self):
        for f in ("morning.py", "ciclo.py"):
            with open(os.path.join(os.path.dirname(HERE), f), encoding="utf-8") as fh:
                self.assertNotIn("getUpdates", fh.read())


if __name__ == "__main__":
    unittest.main()
