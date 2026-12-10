import asyncio
import unittest

from app import board, db, llm


def fake(delays=None):
    async def complete(model, system, user, max_tokens):
        if "Super Agent" in system:
            return '{"decision":"Hire 1 now.","rest":"Hire the second after review.","basis":"b","actions":[{"text":"Open role","owner":"HR"}]}'
        await asyncio.sleep(0.05)
        who = "cfo" if "CFO" in system else "x"
        return '{"stance":"%s","say":"ok 5","reason":"r"}' % ("conditions" if who == "cfo" else "agree")
    return complete


class BoardTests(unittest.TestCase):
    def test_flow_and_counts(self):
        async def go():
            return [e async for e in board.run_board("q", fake())]
        ev = asyncio.run(go())
        self.assertEqual([e["type"] for e in ev[:2]], ["mode", "started"])
        self.assertEqual(sum(e["type"] == "agent" for e in ev), 7)
        self.assertEqual(ev[-2]["type"], "deciding")
        d = ev[-1]
        self.assertEqual((d["agree"], d["conditions"], d["against"]), (6, 1, 0))

    def test_parallel(self):
        import time
        t = time.time()
        asyncio.run(self._drain())
        self.assertLess(time.time() - t, 0.3)  # 7 x 0.05 s sequential would be 0.35 s

    async def _drain(self):
        return [e async for e in board.run_board("q", fake())]

    def test_api_error_stops(self):
        async def bad(*a):
            raise llm.LLMError("out of credit")
        async def go():
            return [e async for e in board.run_board("q", bad)]
        self.assertEqual(asyncio.run(go())[-1]["type"], "error")

    def test_access_isolated(self):
        self.assertNotIn("salary", db.snapshot(db._CONN if hasattr(db, "_CONN") else db.connect(), db.ACCESS["purchase"]))


if __name__ == "__main__":
    unittest.main()


class ParseTests(unittest.TestCase):
    def test_truncated_json(self):
        d = board.parse_json('{"stance":"conditions","say":"Agree only if overdue receivables are collected","reason":"Rs 47.5 lakh is overd')
        r = board.clean_agent(d, "raw")
        self.assertEqual(r["stance"], "conditions")
        self.assertTrue(r["say"].startswith("Agree only"))


class ReportTests(unittest.TestCase):
    def _fake(self):
        async def complete(model, system, user, max_tokens):
            if "Classify" in system:
                return "report"
            if "prepare reports" in system:
                return '{"title":"Employee list","queries":[{"heading":"All staff","sql":"SELECT name AS Employee, department AS Department, salary_lakh_pa AS Salary FROM staff ORDER BY department, name"}]}'
            return "There are 24 employees."
        return complete

    def test_report_and_pdf(self):
        from app import report

        async def go():
            return [e async for e in board.run_board("Give me the list of employees", self._fake())]
        ev = asyncio.run(go())
        self.assertEqual(ev[0], {"type": "mode", "mode": "report"})
        rep = ev[-1]
        self.assertEqual(rep["type"], "report")
        self.assertEqual(len(rep["sections"][0]["rows"]), 24)
        pdf = report.make_pdf(report.get(rep["id"]))
        self.assertTrue(pdf.startswith(b"%PDF"))
        self.assertGreater(len(pdf), 3000)

    def test_sql_guard(self):
        c = db.connect()
        for bad in ("DROP TABLE staff", "select 1; delete from staff", "update staff set name='x'"):
            with self.assertRaises(Exception):
                db.run_select(c, bad)
