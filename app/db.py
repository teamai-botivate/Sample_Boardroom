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
