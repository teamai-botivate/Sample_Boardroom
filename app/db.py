"""Demo company data (SQLite, in memory, rebuilt at start). Fictional: Nova Textiles Pvt Ltd. Amounts in Rs lakh."""
from __future__ import annotations

import sqlite3

COMPANY = "Nova Textiles Pvt Ltd (garment manufacturer, 140 employees, FY revenue about Rs 14 crore)"

MONTHS = ["Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

SCHEMA = {
    "monthly_sales": ("month TEXT, revenue_lakh REAL, orders INT, new_customers INT",
                      [("Jul", 98, 212, 9), ("Aug", 104, 224, 11), ("Sep", 113, 240, 12), ("Oct", 121, 255, 14), ("Nov", 134, 281, 15), ("Dec", 146, 303, 17)]),
    "leads": ("month TEXT, leads INT, contacted INT, converted INT",
              [("Jul", 410, 372, 38), ("Aug", 455, 401, 41), ("Sep", 498, 430, 44), ("Oct", 560, 462, 47), ("Nov", 640, 489, 50), ("Dec", 712, 505, 53)]),
    "sales_team": ("name TEXT, role TEXT, monthly_target_lakh REAL, achieved_lakh REAL, active_accounts INT, salary_lakh_pa REAL",
                   [("Ravi", "Sr Sales Exec", 22, 27, 61, 6.0), ("Neha", "Sales Exec", 20, 24, 58, 4.8), ("Amit", "Sales Exec", 20, 23, 57, 4.8),
                    ("Pooja", "Sales Exec", 20, 22, 55, 4.5), ("Karan", "Jr Sales Exec", 15, 17, 44, 3.6), ("Sana", "Jr Sales Exec", 15, 16, 41, 3.6)]),
    "cash": ("month TEXT, opening_lakh REAL, inflow_lakh REAL, outflow_lakh REAL, closing_lakh REAL",
             [("Jul", 61, 92, 88, 65), ("Aug", 65, 99, 94, 70), ("Sep", 70, 104, 101, 73), ("Oct", 73, 112, 108, 77), ("Nov", 77, 121, 118, 80), ("Dec", 80, 128, 125, 83)]),
    "budget": ("department TEXT, allocated_lakh REAL, spent_lakh REAL, note TEXT",
               [("Sales", 55, 41, "Q4 hiring budget not yet used"), ("Operations", 210, 176, ""), ("HR", 18, 11, ""), ("Purchase", 480, 421, ""),
                ("Admin", 36, 30, ""), ("Hiring reserve (company)", 14, 3, "Approved pool for new roles this FY, Rs 11 lakh left")]),
    "receivables": ("party TEXT, amount_lakh REAL, days_overdue INT, status TEXT",
                    [("Style Hub Retail", 18.5, 47, "overdue"), ("Urban Threads", 12.2, 22, "overdue"), ("Fab Mart", 9.8, 0, "due soon"),
                     ("Wear House", 7.4, 63, "overdue"), ("Trendsetters", 6.1, 0, "current")]),
    "expenses": ("month TEXT, category TEXT, amount_lakh REAL",
                 [("Oct", "Raw material", 68), ("Oct", "Salaries", 24), ("Oct", "Logistics", 9), ("Oct", "Utilities", 4), ("Oct", "Other", 3),
                  ("Nov", "Raw material", 77), ("Nov", "Salaries", 24.5), ("Nov", "Logistics", 10), ("Nov", "Utilities", 4), ("Nov", "Other", 2.5),
                  ("Dec", "Raw material", 84), ("Dec", "Salaries", 25), ("Dec", "Logistics", 11), ("Dec", "Utilities", 4.5), ("Dec", "Other", 0.5)]),
    "employees": ("department TEXT, headcount INT, attrition_pct_last_12m REAL, avg_salary_lakh_pa REAL, open_roles INT",
                  [("Sales", 6, 18.0, 4.7, 0), ("Operations/Production", 92, 9.5, 2.9, 3), ("Purchase", 5, 0.0, 5.2, 0), ("HR & Admin", 6, 6.0, 4.0, 0),
                   ("Accounts", 7, 3.0, 4.4, 0), ("Design & QC", 24, 7.0, 3.6, 1)]),
    "hiring_costs": ("item TEXT, value TEXT",
                     [("Avg time to hire a sales exec", "35 days"), ("Recruiter fee", "8.33% of annual salary"), ("Onboarding to full productivity", "about 75 days"),
                      ("Typical sales exec salary", "Rs 4.5-5 lakh per year"), ("Sales new hire first-year quit rate", "30%")]),
    "ops_metrics": ("month TEXT, orders_shipped INT, on_time_pct REAL, backlog_orders INT, capacity_used_pct REAL",
                    [("Jul", 205, 96, 12, 71), ("Aug", 219, 95, 15, 74), ("Sep", 231, 94, 21, 78), ("Oct", 244, 92, 29, 83), ("Nov", 262, 90, 41, 88), ("Dec", 281, 87, 58, 93)]),
    "vendors": ("name TEXT, category TEXT, monthly_spend_lakh REAL, price_change_pct_6m REAL, on_time_pct REAL",
                [("Surat Yarn Co", "Yarn", 31, 2.0, 96), ("Aarav Fabrics", "Fabric", 26, 6.5, 88), ("PackWell", "Packaging", 7, 0.0, 98), ("Swift Cargo", "Logistics", 11, 4.0, 91),
                 ("ColorChem", "Dyes", 9, 1.0, 94)]),
    "goals": ("goal TEXT, target TEXT, progress TEXT",
              [("Revenue growth FY", "30%", "26% so far, on track if sales stays strong"), ("Enter 2 new states", "by March", "1 done, needs new accounts"),
               ("Delivery on time", "95%", "87% in Dec, below target"), ("Cash buffer", "3 months of expenses", "met (Rs 83 lakh)")]),
    "staff": ("emp_id TEXT, name TEXT, department TEXT, designation TEXT, join_date TEXT, city TEXT, status TEXT, salary_lakh_pa REAL",
              [("E001", "Rajesh Nova", "Management", "Managing Director", "2012-04-01", "Surat", "Active", 24.0),
               ("E002", "Meera Shah", "Accounts", "Head of Accounts", "2015-06-15", "Surat", "Active", 9.5),
               ("E003", "Ravi Kumar", "Sales", "Sr Sales Executive", "2018-02-12", "Surat", "Active", 6.0),
               ("E004", "Neha Patel", "Sales", "Sales Executive", "2020-07-01", "Ahmedabad", "Active", 4.8),
               ("E005", "Amit Verma", "Sales", "Sales Executive", "2021-01-18", "Mumbai", "Active", 4.8),
               ("E006", "Pooja Iyer", "Sales", "Sales Executive", "2021-09-06", "Surat", "On leave", 4.5),
               ("E007", "Karan Mehta", "Sales", "Jr Sales Executive", "2023-03-20", "Surat", "Active", 3.6),
               ("E008", "Sana Khan", "Sales", "Jr Sales Executive", "2024-01-08", "Mumbai", "Active", 3.6),
               ("E009", "Deepak Joshi", "Operations", "Plant Manager", "2014-08-25", "Surat", "Active", 12.0),
               ("E010", "Sunil Yadav", "Operations", "Production Supervisor", "2016-11-02", "Surat", "Active", 4.2),
               ("E011", "Lata Desai", "Operations", "Production Supervisor", "2017-05-14", "Surat", "Active", 4.2),
               ("E012", "Imran Sheikh", "Operations", "Dispatch Lead", "2019-10-07", "Surat", "Active", 3.8),
               ("E013", "Kiran Rao", "Operations", "Maintenance Engineer", "2020-12-01", "Surat", "Active", 4.6),
               ("E014", "Anita Singh", "HR & Admin", "HR Manager", "2016-03-09", "Surat", "Active", 7.0),
               ("E015", "Vikas Gupta", "HR & Admin", "Admin Executive", "2022-04-18", "Surat", "Active", 3.2),
               ("E016", "Harish Patel", "Purchase", "Purchase Head", "2013-09-30", "Surat", "Active", 8.5),
               ("E017", "Nisha Jain", "Purchase", "Purchase Executive", "2021-06-21", "Surat", "Active", 3.9),
               ("E018", "Rohit Bansal", "Accounts", "Senior Accountant", "2017-01-23", "Surat", "Active", 5.4),
               ("E019", "Priya Nair", "Accounts", "Accountant", "2022-08-16", "Surat", "Active", 3.8),
               ("E020", "Farhan Ali", "Design & QC", "Design Lead", "2018-07-04", "Mumbai", "Active", 7.2),
               ("E021", "Swati Kulkarni", "Design & QC", "QC Manager", "2016-02-15", "Surat", "On leave", 6.5),
               ("E022", "Manoj Tiwari", "Design & QC", "QC Inspector", "2023-05-29", "Surat", "Active", 3.3),
               ("E023", "Tanvi Choksi", "Design & QC", "Fashion Designer", "2022-11-14", "Mumbai", "Active", 5.0),
               ("E024", "Gaurav Sinha", "Management", "Operations Director", "2014-01-06", "Surat", "Active", 16.0)]),
}

# which tables each agent may see
ACCESS = {
    "sales": ["monthly_sales", "leads", "sales_team"],
    "cfo": ["cash", "budget", "receivables", "hiring_costs"],
    "coo": ["ops_metrics", "employees", "monthly_sales"],
    "hr": ["employees", "hiring_costs", "sales_team"],
    "purchase": ["vendors", "expenses", "ops_metrics"],
    "accountant": ["expenses", "receivables", "cash", "budget"],
    "strategy": ["goals", "monthly_sales", "leads", "ops_metrics"],
}


DESCRIPTIONS = {
    "staff": "directory of key employees (name, department, designation, join date, city, status Active/On leave, salary in lakh per year)",
    "monthly_sales": "company sales per month (Jul-Dec)", "leads": "sales funnel per month", "sales_team": "sales reps targets vs achieved",
    "cash": "cash flow per month", "budget": "department budgets", "receivables": "customer dues and ageing", "expenses": "expenses by category per month",
    "employees": "department-wise headcount, attrition, open roles", "hiring_costs": "facts about hiring cost and time",
    "ops_metrics": "production and delivery metrics per month", "vendors": "suppliers, spend and reliability", "goals": "company goals and progress",
}


def schema_text() -> str:
    return "\n".join(f"- {t}({', '.join(c.split()[0] for c in cols.split(', '))}): {DESCRIPTIONS.get(t, '')}" for t, (cols, _) in SCHEMA.items())


def run_select(conn: sqlite3.Connection, sql: str, limit: int = 300, allowed: set[str] | None = None) -> tuple[list[str], list[list], int]:
    """Run one read-only SELECT. Returns (columns, rows, total_rows). Anything else is refused."""
    q = sql.strip().rstrip(";").strip()
    if ";" in q or not q.lower().startswith(("select", "with")):
        raise ValueError("only a single SELECT is allowed")

    def auth(action, arg1=None, *_):
        if action == sqlite3.SQLITE_READ and allowed is not None and arg1 not in allowed:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE) else sqlite3.SQLITE_DENY

    conn.set_authorizer(auth)
    try:
        cur = conn.execute(q)
        cols = [d[0] for d in cur.description or []]
        rows = [list(r) for r in cur.fetchmany(limit + 1)]
    finally:
        conn.set_authorizer(None)
    total = len(rows)
    return cols, rows[:limit], total


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    for name, (cols, rows) in SCHEMA.items():
        conn.execute(f"CREATE TABLE {name} ({cols})")
        conn.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * len(rows[0]))})", rows)
    conn.commit()
    return conn


def snapshot(conn: sqlite3.Connection, tables: list[str]) -> str:
    """Plain-text dump of the tables an agent is allowed to see."""
    out = []
    for t in tables:
        cur = conn.execute(f"SELECT * FROM {t}")
        cols = [d[0] for d in cur.description]
        out.append(f"## {t}\n" + " | ".join(cols) + "\n" + "\n".join(" | ".join(str(v) for v in r) for r in cur.fetchall()))
    return "\n\n".join(out)
