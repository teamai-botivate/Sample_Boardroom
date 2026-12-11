"""Demo company database (SQLite, in memory, rebuilt at start).

One fictional company, Nova Textiles Pvt Ltd, with Autorocket-style modules: HR, L2O (leads to orders), O2D (orders to dispatch),
purchase, store, finance, maintenance, tasks and documents. All data is generated (seeded random), relative to today,
so "last month" always has data. Single tenant, no real data.
"""
from __future__ import annotations

import random
import re
import sqlite3
from datetime import date, timedelta

COMPANY = "Nova Textiles Pvt Ltd (garment manufacturer, about 64 employees, Surat, annual revenue about Rs 14 crore)"
TODAY = date.today()

# ---------------------------------------------------------------------------------------------------------------------
# schema: name -> (columns, description)
# ---------------------------------------------------------------------------------------------------------------------
TABLES: dict[str, tuple[str, str]] = {
    "hr_employee": ("id INT, emp_code TEXT, name TEXT, department TEXT, designation TEXT, join_date TEXT, city TEXT, status TEXT, monthly_salary REAL, monthly_target_lakh REAL, resign_date TEXT",
                    "employee master: department, designation, status (Active/On leave/Resigned), monthly salary in rupees, sales target for sales staff"),
    "hr_attendance": ("emp_id INT, date TEXT, status TEXT, in_time TEXT, out_time TEXT, late_minutes INT", "daily attendance for the last 90 days: Present, Absent, Half Day, Leave"),
    "hr_leave": ("id INT, emp_id INT, leave_type TEXT, from_date TEXT, to_date TEXT, days REAL, status TEXT, reason TEXT", "leave requests with status Approved/Pending/Rejected"),
    "payslip": ("emp_id INT, month TEXT, gross REAL, deductions REAL, net REAL, status TEXT", "monthly payslips (rupees), month is YYYY-MM"),
    "hr_indent": ("id INT, designation TEXT, department TEXT, openings INT, status TEXT, raised_on TEXT", "open hiring requirements"),
    "hr_candidate": ("id INT, indent_id INT, name TEXT, stage TEXT, source TEXT", "candidates against hiring requirements"),
    "products": ("id INT, name TEXT, category TEXT, unit TEXT, rate REAL", "product catalogue with selling rate in rupees"),
    "l2o_lead": ("id INT, company TEXT, contact TEXT, source TEXT, product_interest TEXT, status TEXT, owner_emp_id INT, created_on TEXT, city TEXT, expected_value REAL", "sales leads (New/Contacted/Qualified/Won/Lost) with owner"),
    "l2o_quotation": ("id INT, lead_id INT, amount REAL, status TEXT, sent_on TEXT", "quotations sent to leads (Sent/Accepted/Rejected/Pending)"),
    "o2d_customer": ("id INT, name TEXT, city TEXT, state TEXT, segment TEXT, credit_days INT, created_on TEXT", "customer master"),
    "o2d_order": ("id INT, order_no TEXT, customer_id INT, order_date TEXT, status TEXT, total_amount REAL, sales_owner_id INT, delivery_due TEXT, delivered_on TEXT", "sales orders; status Pending/In production/Dispatched/Delivered/Cancelled; amount in rupees"),
    "o2d_order_item": ("order_id INT, product_id INT, qty INT, rate REAL, amount REAL", "order lines"),
    "o2d_invoice": ("id INT, invoice_no TEXT, order_id INT, customer_id INT, invoice_date TEXT, amount REAL, due_date TEXT, paid_amount REAL, paid_on TEXT, status TEXT", "invoices: Paid/Partial/Unpaid/Overdue; amount in rupees"),
    "o2d_dispatch": ("id INT, order_id INT, dispatch_date TEXT, transporter TEXT, vehicle_no TEXT, freight REAL, status TEXT", "dispatches of orders"),
    "vendor": ("id INT, name TEXT, category TEXT, city TEXT, payment_terms_days INT, rating REAL", "supplier master"),
    "purchase_order": ("id INT, po_no TEXT, vendor_id INT, po_date TEXT, status TEXT, total_amount REAL, expected_date TEXT, received_date TEXT", "purchase orders; status Open/Received/Partial/Cancelled; amount in rupees"),
    "purchase_order_item": ("po_id INT, item TEXT, qty REAL, rate REAL, amount REAL", "purchase order lines"),
    "inventory": ("item TEXT, category TEXT, unit TEXT, stock_qty REAL, reorder_level REAL, rate REAL", "store stock with reorder level"),
    "expense": ("id INT, date TEXT, category TEXT, department TEXT, amount REAL, paid_to TEXT, mode TEXT, approved_by INT", "operating expenses in rupees (not purchases or salaries)"),
    "budget": ("department TEXT, allocated_lakh REAL, spent_lakh REAL, note TEXT", "department budgets for the financial year in lakh"),
    "maintenance_asset": ("id INT, name TEXT, location TEXT, install_date TEXT, status TEXT", "machines and assets"),
    "maintenance_ticket": ("id INT, asset_id INT, issue TEXT, priority TEXT, status TEXT, raised_on TEXT, closed_on TEXT, cost REAL", "maintenance tickets with cost in rupees"),
    "cd_task": ("id INT, title TEXT, task_type TEXT, department TEXT, assignee_id INT, assigned_by INT, due_date TEXT, completed_on TEXT, status TEXT", "checklist and delegation tasks: Done/Pending/Overdue"),
    "ds_document": ("id INT, name TEXT, doc_type TEXT, department TEXT, expiry_date TEXT", "company documents and licences with expiry dates"),
    "ds_subscription": ("id INT, name TEXT, vendor TEXT, amount REAL, billing TEXT, renewal_date TEXT", "software and service subscriptions with renewal dates"),
    "hiring_costs": ("item TEXT, value TEXT", "facts about hiring cost and time"),
    "goals": ("goal TEXT, target TEXT, progress TEXT", "company goals and progress"),
}

M = "strftime('%Y-%m', {})"
VIEWS: dict[str, tuple[str, str]] = {
    "v_monthly_sales": ("SELECT strftime('%Y-%m', order_date) AS month, ROUND(SUM(total_amount)/100000.0, 1) AS revenue_lakh, COUNT(*) AS orders, "
                        "COUNT(DISTINCT customer_id) AS active_customers FROM o2d_order WHERE status != 'Cancelled' GROUP BY 1", "sales per month (revenue in lakh, order count)"),
    "v_lead_funnel": ("SELECT strftime('%Y-%m', created_on) AS month, COUNT(*) AS leads, SUM(status IN ('Contacted','Qualified','Won','Lost')) AS contacted, "
                      "SUM(status='Won') AS won FROM l2o_lead GROUP BY 1", "lead funnel per month"),
    "v_sales_by_rep": ("SELECT e.name AS rep, e.designation, e.monthly_target_lakh AS target_lakh, "
                       "ROUND(COALESCE((SELECT SUM(o.total_amount) FROM o2d_order o WHERE o.sales_owner_id=e.id AND o.status!='Cancelled' AND strftime('%Y-%m',o.order_date)=strftime('%Y-%m','now','-1 month'))/100000.0,0),1) AS last_month_lakh, "
                       "(SELECT COUNT(*) FROM l2o_lead l WHERE l.owner_emp_id=e.id AND l.status IN ('New','Contacted','Qualified')) AS open_leads "
                       "FROM hr_employee e WHERE e.department='Sales' AND e.status!='Resigned'", "each sales rep: target vs last month's sales and open leads"),
    "v_receivables": ("SELECT c.name AS customer, i.invoice_no, i.invoice_date, i.due_date, ROUND(i.amount - i.paid_amount) AS due_amount, "
                      "MAX(0, CAST(julianday('now') - julianday(i.due_date) AS INT)) AS days_overdue "
                      "FROM o2d_invoice i JOIN o2d_customer c ON c.id=i.customer_id WHERE i.paid_amount < i.amount", "unpaid invoice balances with days overdue"),
    "v_expense_monthly": ("SELECT month, category, ROUND(SUM(amount)/100000.0, 1) AS amount_lakh FROM ("
                          "SELECT strftime('%Y-%m', po_date) AS month, 'Raw material' AS category, total_amount AS amount FROM purchase_order WHERE status!='Cancelled' "
                          "UNION ALL SELECT month, 'Salaries', net FROM payslip "
                          "UNION ALL SELECT strftime('%Y-%m', date), category, amount FROM expense) GROUP BY 1, 2", "all spending per month by category in lakh"),
    "v_pnl_monthly": ("SELECT s.month, s.revenue_lakh, COALESCE(e.spend,0) AS spend_lakh, ROUND(s.revenue_lakh - COALESCE(e.spend,0), 1) AS surplus_lakh "
                      "FROM v_monthly_sales s LEFT JOIN (SELECT month, SUM(amount_lakh) AS spend FROM v_expense_monthly GROUP BY 1) e ON e.month=s.month", "revenue vs spending per month in lakh"),
    "v_cash": ("SELECT month, ROUND(SUM(inflow)/100000.0,1) AS inflow_lakh, ROUND(SUM(outflow)/100000.0,1) AS outflow_lakh FROM ("
               "SELECT strftime('%Y-%m', paid_on) AS month, paid_amount AS inflow, 0 AS outflow FROM o2d_invoice WHERE paid_on IS NOT NULL "
               "UNION ALL SELECT month, 0, amount_lakh*100000.0 FROM v_expense_monthly) GROUP BY 1", "cash collected and spent per month in lakh"),
    "v_headcount": ("SELECT department, SUM(status!='Resigned') AS headcount, SUM(status='Resigned') AS resigned, "
                    "ROUND(AVG(CASE WHEN status!='Resigned' THEN monthly_salary END)) AS avg_monthly_salary, "
                    "(SELECT COALESCE(SUM(openings),0) FROM hr_indent i WHERE i.department=e.department AND i.status='Open') AS open_roles "
                    "FROM hr_employee e GROUP BY department", "headcount, resignations and open roles per department"),
    "v_attendance_summary": ("SELECT strftime('%Y-%m', date) AS month, e.department, COUNT(*) AS records, ROUND(100.0*SUM(a.status IN ('Present','Half Day'))/COUNT(*),1) AS present_pct, "
                             "SUM(a.late_minutes>0) AS late_days FROM hr_attendance a JOIN hr_employee e ON e.id=a.emp_id GROUP BY 1, 2", "attendance percentage per month and department"),
    "v_leave_summary": ("SELECT strftime('%Y-%m', from_date) AS month, leave_type, COUNT(*) AS requests, ROUND(SUM(days),1) AS days FROM hr_leave WHERE status='Approved' GROUP BY 1, 2", "approved leave per month"),
    "v_ops_metrics": ("SELECT strftime('%Y-%m', order_date) AS month, COUNT(*) AS orders, SUM(status IN ('Dispatched','Delivered')) AS shipped, "
                      "ROUND(100.0*SUM(delivered_on IS NOT NULL AND delivered_on <= delivery_due)/MAX(1,SUM(delivered_on IS NOT NULL)),1) AS on_time_pct, "
                      "SUM(status IN ('Pending','In production')) AS backlog FROM o2d_order WHERE status!='Cancelled' GROUP BY 1", "delivery performance per month"),
    "v_vendor_summary": ("SELECT v.name AS vendor, v.category, COUNT(p.id) AS orders, ROUND(SUM(p.total_amount)/100000.0,1) AS spend_lakh, "
                         "ROUND(100.0*SUM(p.received_date IS NOT NULL AND p.received_date <= p.expected_date)/MAX(1,SUM(p.received_date IS NOT NULL)),1) AS on_time_pct, v.rating "
                         "FROM vendor v LEFT JOIN purchase_order p ON p.vendor_id=v.id AND p.status!='Cancelled' GROUP BY v.id", "vendor spend and delivery reliability"),
    "v_purchase_monthly": ("SELECT strftime('%Y-%m', po_date) AS month, COUNT(*) AS orders, ROUND(SUM(total_amount)/100000.0,1) AS spend_lakh FROM purchase_order WHERE status!='Cancelled' GROUP BY 1", "purchase spend per month"),
    "v_low_stock": ("SELECT item, category, stock_qty, reorder_level, unit FROM inventory WHERE stock_qty <= reorder_level", "items at or below reorder level"),
    "v_maintenance_summary": ("SELECT strftime('%Y-%m', raised_on) AS month, COUNT(*) AS tickets, SUM(status!='Closed') AS open_tickets, ROUND(SUM(cost)/1000.0,1) AS cost_thousand FROM maintenance_ticket GROUP BY 1", "maintenance tickets per month"),
    "v_task_summary": ("SELECT department, COUNT(*) AS tasks, SUM(status='Done') AS done, SUM(status='Overdue') AS overdue, SUM(status='Pending') AS pending FROM cd_task GROUP BY 1", "task completion per department"),
}

# what each agent sees in a decision (summaries only) and what it may query in a company report
ACCESS = {
    "sales": ["v_monthly_sales", "v_lead_funnel", "v_sales_by_rep"],
    "cfo": ["v_cash", "v_pnl_monthly", "budget", "hiring_costs"],
    "coo": ["v_ops_metrics", "v_headcount", "v_maintenance_summary", "v_task_summary"],
    "hr": ["v_headcount", "v_attendance_summary", "v_leave_summary", "hiring_costs"],
    "purchase": ["v_vendor_summary", "v_purchase_monthly", "v_low_stock"],
    "accountant": ["v_expense_monthly", "v_pnl_monthly", "v_cash"],
    "strategy": ["goals", "v_monthly_sales", "v_lead_funnel", "v_ops_metrics"],
}
QUERY_ACCESS = {
    "sales": ["l2o_lead", "l2o_quotation", "o2d_order", "o2d_order_item", "o2d_customer", "products", "hr_employee", "v_monthly_sales", "v_lead_funnel", "v_sales_by_rep"],
    "cfo": ["o2d_invoice", "o2d_customer", "budget", "v_cash", "v_pnl_monthly", "v_receivables", "v_expense_monthly", "v_monthly_sales"],
    "coo": ["o2d_order", "o2d_dispatch", "maintenance_asset", "maintenance_ticket", "cd_task", "hr_employee", "v_ops_metrics", "v_headcount", "v_maintenance_summary", "v_task_summary"],
    "hr": ["hr_employee", "hr_attendance", "hr_leave", "payslip", "hr_indent", "hr_candidate", "hiring_costs", "v_headcount", "v_attendance_summary", "v_leave_summary"],
    "purchase": ["vendor", "purchase_order", "purchase_order_item", "inventory", "v_vendor_summary", "v_purchase_monthly", "v_low_stock"],
    "accountant": ["expense", "o2d_invoice", "o2d_customer", "payslip", "purchase_order", "ds_subscription", "v_expense_monthly", "v_pnl_monthly", "v_receivables", "v_cash"],
    "strategy": ["goals", "o2d_order", "o2d_customer", "l2o_lead", "products", "ds_document", "v_monthly_sales", "v_lead_funnel", "v_ops_metrics"],
}

DESCRIPTIONS = {**{k: v[1] for k, v in TABLES.items()}, **{k: v[1] for k, v in VIEWS.items()}}


# ---------------------------------------------------------------------------------------------------------------------
# data generation
# ---------------------------------------------------------------------------------------------------------------------
def _d(x: date) -> str:
    return x.isoformat()


def _month_start(offset: int) -> date:
    y, m = TODAY.year, TODAY.month - offset
    while m <= 0:
        m += 12
        y -= 1
    return date(y, m, 1)


FIRST = ["Aarav", "Vivaan", "Aditya", "Arjun", "Rohan", "Karan", "Nikhil", "Sahil", "Yash", "Dev", "Meera", "Anaya", "Diya", "Isha", "Kavya", "Riya", "Sneha", "Pallavi", "Komal", "Jyoti",
         "Suresh", "Mahesh", "Ramesh", "Dinesh", "Bharat", "Kailash", "Mukesh", "Hitesh", "Jignesh", "Chirag", "Bhavna", "Hetal", "Nisha", "Pinky", "Rekha", "Seema", "Usha", "Vandana", "Zeel", "Mansi"]
LAST = ["Patel", "Shah", "Mehta", "Desai", "Joshi", "Sharma", "Verma", "Gupta", "Jain", "Kumar", "Singh", "Yadav", "Rao", "Nair", "Iyer", "Khan", "Sheikh", "Ansari", "Chauhan", "Solanki", "Parmar", "Rathod", "Vyas", "Trivedi"]
CITIES = ["Surat", "Ahmedabad", "Mumbai", "Pune", "Jaipur", "Delhi", "Indore", "Vadodara", "Bengaluru", "Kolkata"]
STATES = {"Surat": "Gujarat", "Ahmedabad": "Gujarat", "Vadodara": "Gujarat", "Mumbai": "Maharashtra", "Pune": "Maharashtra", "Jaipur": "Rajasthan", "Delhi": "Delhi", "Indore": "Madhya Pradesh", "Bengaluru": "Karnataka", "Kolkata": "West Bengal"}

KEY_STAFF = [  # (name, department, designation, join_date, city, status, monthly_salary)
    ("Rajesh Nova", "Management", "Managing Director", "2012-04-01", "Surat", "Active", 200000), ("Meera Shah", "Accounts", "Head of Accounts", "2015-06-15", "Surat", "Active", 79000),
    ("Ravi Kumar", "Sales", "Sr Sales Executive", "2018-02-12", "Surat", "Active", 50000), ("Neha Patel", "Sales", "Sales Executive", "2020-07-01", "Ahmedabad", "Active", 40000),
    ("Amit Verma", "Sales", "Sales Executive", "2021-01-18", "Mumbai", "Active", 40000), ("Pooja Iyer", "Sales", "Sales Executive", "2021-09-06", "Surat", "On leave", 37500),
    ("Karan Mehta", "Sales", "Jr Sales Executive", "2023-03-20", "Surat", "Active", 30000), ("Sana Khan", "Sales", "Jr Sales Executive", "2024-01-08", "Mumbai", "Active", 30000),
    ("Deepak Joshi", "Operations", "Plant Manager", "2014-08-25", "Surat", "Active", 100000), ("Sunil Yadav", "Operations", "Production Supervisor", "2016-11-02", "Surat", "Active", 35000),
    ("Lata Desai", "Operations", "Production Supervisor", "2017-05-14", "Surat", "Active", 35000), ("Imran Sheikh", "Operations", "Dispatch Lead", "2019-10-07", "Surat", "Active", 31500),
    ("Kiran Rao", "Operations", "Maintenance Engineer", "2020-12-01", "Surat", "Active", 38000), ("Anita Singh", "HR & Admin", "HR Manager", "2016-03-09", "Surat", "Active", 58000),
    ("Vikas Gupta", "HR & Admin", "Admin Executive", "2022-04-18", "Surat", "Active", 26500), ("Harish Patel", "Purchase", "Purchase Head", "2013-09-30", "Surat", "Active", 71000),
    ("Nisha Jain", "Purchase", "Purchase Executive", "2021-06-21", "Surat", "Active", 32500), ("Rohit Bansal", "Accounts", "Senior Accountant", "2017-01-23", "Surat", "Active", 45000),
    ("Priya Nair", "Accounts", "Accountant", "2022-08-16", "Surat", "Active", 31500), ("Farhan Ali", "Design & QC", "Design Lead", "2018-07-04", "Mumbai", "Active", 60000),
    ("Swati Kulkarni", "Design & QC", "QC Manager", "2016-02-15", "Surat", "On leave", 54000), ("Manoj Tiwari", "Design & QC", "QC Inspector", "2023-05-29", "Surat", "Active", 27500),
    ("Tanvi Choksi", "Design & QC", "Fashion Designer", "2022-11-14", "Mumbai", "Active", 41500), ("Gaurav Sinha", "Management", "Operations Director", "2014-01-06", "Surat", "Active", 133000),
]
TARGETS = {"Ravi Kumar": 22, "Neha Patel": 18, "Amit Verma": 18, "Pooja Iyer": 16, "Karan Mehta": 12, "Sana Khan": 12}
PRODUCTS = [("Cotton Shirt", "Shirts", "pcs", 640), ("Formal Trouser", "Trousers", "pcs", 780), ("Kurti Printed", "Women", "pcs", 560), ("School Uniform Set", "Uniforms", "set", 950),
            ("Polo T-Shirt", "T-Shirts", "pcs", 420), ("Denim Jacket", "Jackets", "pcs", 1650), ("Hospital Scrub Set", "Uniforms", "set", 880), ("Track Pant", "Sportswear", "pcs", 480),
            ("Linen Shirt", "Shirts", "pcs", 820), ("Salwar Suit Set", "Women", "set", 1250), ("Work Overall", "Uniforms", "pcs", 1100), ("Hoodie", "Sportswear", "pcs", 990)]
CUSTOMERS = [("Style Hub Retail", "Mumbai", "Retail", 60, 0.35), ("Urban Threads", "Pune", "Retail", 45, 0.4), ("Fab Mart", "Ahmedabad", "Retail", 30, 0.9), ("Wear House", "Delhi", "Wholesale", 60, 0.3),
             ("Trendsetters", "Jaipur", "Retail", 30, 0.9), ("Gujarat Uniforms Co", "Surat", "Institutional", 30, 0.95), ("City Hospital Supplies", "Vadodara", "Institutional", 45, 0.9),
             ("Royal Garments", "Indore", "Wholesale", 45, 0.85), ("Metro Fashions", "Bengaluru", "Retail", 30, 0.88), ("Kolkata Cloth House", "Kolkata", "Wholesale", 60, 0.8),
             ("Sunrise Schools Trust", "Surat", "Institutional", 30, 0.92), ("Shree Textiles Mart", "Ahmedabad", "Wholesale", 45, 0.85), ("Prime Wear", "Mumbai", "Retail", 30, 0.9),
             ("Heritage Boutique", "Jaipur", "Retail", 30, 0.88), ("Bharat Workwear", "Pune", "Institutional", 45, 0.9), ("Delhi Apparel Hub", "Delhi", "Wholesale", 45, 0.82)]
VENDORS = [("Surat Yarn Co", "Yarn", "Surat", 30, 4.4), ("Aarav Fabrics", "Fabric", "Surat", 30, 3.6), ("Shree Fabrics", "Fabric", "Ahmedabad", 45, 4.2), ("PackWell", "Packaging", "Vadodara", 15, 4.7),
           ("Swift Cargo", "Logistics", "Surat", 15, 3.9), ("ColorChem", "Dyes", "Ankleshwar", 30, 4.1), ("Button & Zip House", "Trims", "Mumbai", 30, 4.3), ("Thread Masters", "Thread", "Surat", 30, 4.5)]
ITEMS = {"Yarn": [("Cotton yarn 40s", "kg", 310)], "Fabric": [("Poplin fabric", "m", 135), ("Twill fabric", "m", 165), ("Denim fabric", "m", 220)], "Packaging": [("Poly bags", "pcs", 4), ("Cartons", "pcs", 38)],
         "Dyes": [("Reactive dye", "kg", 540)], "Trims": [("Buttons", "gross", 95), ("Zippers", "pcs", 14)], "Thread": [("Sewing thread", "cone", 62)], "Logistics": [("Freight charges", "trip", 9000)]}


def generate(rng: random.Random) -> dict[str, list[tuple]]:
    out: dict[str, list[tuple]] = {}
    # employees --------------------------------------------------------------------------------------------------------
    emps: list[tuple] = []
    for i, (n, dep, des, jd, city, st, sal) in enumerate(KEY_STAFF, 1):
        emps.append((i, f"E{i:03d}", n, dep, des, jd, city, st, float(sal), float(TARGETS.get(n, 0)), None))
    nid = len(emps) + 1
    fill = [("Operations", "Machine Operator", 16000, 17), ("Operations", "Tailor", 18000, 8), ("Design & QC", "QC Inspector", 20000, 4), ("Operations", "Helper", 13000, 4), ("Purchase", "Store Keeper", 18000, 1),
            ("HR & Admin", "Security Guard", 14000, 2), ("Accounts", "Accounts Assistant", 22000, 1), ("Operations", "Packing Staff", 14500, 3)]
    for dep, des, sal, cnt in fill:
        for _ in range(cnt):
            nm = f"{rng.choice(FIRST)} {rng.choice(LAST)}"
            emps.append((nid, f"E{nid:03d}", nm, dep, des, _d(TODAY - timedelta(days=rng.randint(60, 2200))), "Surat", "Active", float(sal + rng.randint(-1500, 2500)), 0.0, None))
            nid += 1
    for k in rng.sample(range(24, len(emps)), 4):  # recent resignations
        e = list(emps[k])
        e[7], e[10] = "Resigned", _d(TODAY - timedelta(days=rng.randint(20, 150)))
        emps[k] = tuple(e)
    out["hr_employee"] = emps
    eid = [e[0] for e in emps]
    active = [e for e in emps if e[7] != "Resigned"]
    sales_ids = [e[0] for e in emps if e[3] == "Sales" and e[7] != "Resigned"]

    # attendance, leave, payslip -------------------------------------------------------------------------------------------
    att = []
    for e in active:
        for back in range(90, 0, -1):
            dt = TODAY - timedelta(days=back)
            if dt.weekday() == 6:
                continue
            r = rng.random()
            st = "Present" if r < 0.88 else "Leave" if r < 0.93 else "Half Day" if r < 0.96 else "Absent"
            late = rng.choice([0, 0, 0, 0, 5, 10, 25, 45]) if st in ("Present", "Half Day") else 0
            att.append((e[0], _d(dt), st, f"09:{late:02d}" if st != "Leave" and st != "Absent" and late < 60 else None, "18:00" if st == "Present" else None, late))
    out["hr_attendance"] = att
    leaves = []
    for i in range(1, 121):
        e = rng.choice(active)
        fr = TODAY - timedelta(days=rng.randint(-12, 140))
        days = rng.choice([1, 1, 1, 2, 2, 3, 5, 0.5])
        st = "Approved" if fr < TODAY - timedelta(days=3) else rng.choice(["Pending", "Pending", "Approved", "Rejected"])
        leaves.append((i, e[0], rng.choice(["Casual", "Sick", "Earned", "Casual", "Sick"]), _d(fr), _d(fr + timedelta(days=max(0, int(days) - 1))), float(days), st, rng.choice(["Family function", "Fever", "Personal work", "Travel", "Medical"])))
    out["hr_leave"] = leaves
    pays = []
    for e in active:
        for mo in range(5, 0, -1):
            ms = _month_start(mo)
            pays.append((e[0], ms.strftime("%Y-%m"), e[8], round(e[8] * 0.12), round(e[8] * 0.88), "Paid"))
    out["payslip"] = pays
    out["hr_indent"] = [(1, "Sales Executive", "Sales", 2, "Open", _d(TODAY - timedelta(days=12))), (2, "Machine Operator", "Operations", 3, "Open", _d(TODAY - timedelta(days=30))),
                        (3, "QC Inspector", "Design & QC", 1, "Open", _d(TODAY - timedelta(days=20))), (4, "Accountant", "Accounts", 1, "Closed", _d(TODAY - timedelta(days=90)))]
    stages = ["Applied", "Screening", "Interview", "Offer", "Joined"]
    out["hr_candidate"] = [(i, rng.choice([1, 1, 2, 2, 3]), f"{rng.choice(FIRST)} {rng.choice(LAST)}", rng.choice(stages), rng.choice(["Naukri", "Referral", "LinkedIn", "Walk-in"])) for i in range(1, 19)]

    # products, customers, leads, quotations -----------------------------------------------------------------------------
    out["products"] = [(i, n, c, u, float(r)) for i, (n, c, u, r) in enumerate(PRODUCTS, 1)]
    custs = [(i, n, c, STATES[c], seg, cd, _d(TODAY - timedelta(days=rng.randint(200, 900)))) for i, (n, c, seg, cd, _) in enumerate(CUSTOMERS, 1)]
    out["o2d_customer"] = custs
    pay_p = {i: p for i, (_, _, _, _, p) in enumerate(CUSTOMERS, 1)}
    leads, quotes = [], []
    funnel = [380, 410, 450, 500, 570, 640]  # leads/month, oldest first, growing; last is the current (partial) month
    lid, qid = 1, 1
    for mo in range(5, -1, -1):
        ms = _month_start(mo)
        n = funnel[5 - mo] if mo else int(funnel[5] * TODAY.day / 30)
        for _ in range(n):
            created = ms + timedelta(days=rng.randint(0, (min(TODAY, ms + timedelta(days=27)) - ms).days))
            age = (TODAY - created).days
            r = rng.random()
            st = "New" if age < 4 and r < .5 else "Contacted" if r < .35 else "Qualified" if r < .5 else "Won" if r < .6 else "Lost" if r < .85 else "New"
            if age > 30 and st == "New":
                st = "Lost"
            owner = rng.choice(sales_ids)
            prod = rng.choice(PRODUCTS)[0]
            leads.append((lid, f"{rng.choice(LAST)} {rng.choice(['Traders', 'Fashions', 'Enterprises', 'Retail', 'Garments', 'Stores'])}", f"{rng.choice(FIRST)} {rng.choice(LAST)}",
                          rng.choice(["Website", "Referral", "IndiaMART", "Exhibition", "Cold call", "Instagram"]), prod, st, owner, _d(created), rng.choice(CITIES), float(rng.randint(20, 150) * 1000)))
            if st in ("Qualified", "Won") or (st == "Contacted" and rng.random() < .3):
                quotes.append((qid, lid, float(rng.randint(30, 180) * 1000), "Accepted" if st == "Won" else rng.choice(["Sent", "Pending", "Rejected"]), _d(created + timedelta(days=rng.randint(1, 6)))))
                qid += 1
            lid += 1
    out["l2o_lead"], out["l2o_quotation"] = leads, quotes

    # orders, items, invoices, dispatches --------------------------------------------------------------------------------
    per_month = [212, 224, 240, 255, 281, 300]
    orders, items, invs, disp = [], [], [], []
    oid = iid = did = 1
    cids = [c[0] for c in custs]
    weights = [3 if c[1] in ("Style Hub Retail", "Urban Threads", "Wear House") else 1 for c in custs]
    rep_w = {sales_ids[k]: w for k, w in enumerate([1.4, 1.1, 1.1, 1.0, 0.8, 0.8][: len(sales_ids)])}
    for mo in range(5, -1, -1):
        ms = _month_start(mo)
        n = per_month[5 - mo] if mo else int(per_month[5] * TODAY.day / 30)
        late_boost = 0.07 + 0.045 * (5 - mo)  # delivery gets worse over time
        for _ in range(n):
            od = ms + timedelta(days=rng.randint(0, (min(TODAY, ms + timedelta(days=27)) - ms).days))
            cid = rng.choices(cids, weights)[0]
            owner = rng.choices(list(rep_w), list(rep_w.values()))[0]
            total = 0.0
            for _ in range(rng.randint(1, 3)):
                p = rng.choice(out["products"])
                q = rng.randint(8, 50)
                amt = q * p[4]
                items.append((oid, p[0], q, p[4], amt))
                total += amt
            due = od + timedelta(days=rng.randint(12, 20))
            age = (TODAY - od).days
            if rng.random() < 0.02:
                st, dl = "Cancelled", None
            elif age > 25:
                dl = due + timedelta(days=rng.randint(2, 9)) if rng.random() < late_boost + 0.1 else due - timedelta(days=rng.randint(0, 5))
                st = "Delivered"
            elif age > 14:
                st, dl = rng.choice(["Dispatched", "In production", "Delivered"]), None
                if st == "Delivered":
                    dl = min(TODAY, due - timedelta(days=rng.randint(0, 3)))
            else:
                st, dl = rng.choice(["Pending", "In production", "In production"]), None
            orders.append((oid, f"SO-{oid:05d}", cid, _d(od), st, round(total), owner, _d(due), _d(dl) if dl else None))
            if st in ("Dispatched", "Delivered"):
                dd = od + timedelta(days=rng.randint(8, 18))
                disp.append((did, oid, _d(min(dd, TODAY)), rng.choice(["Swift Cargo", "VRL Logistics", "Gati", "Own vehicle"]), f"GJ05{rng.choice('ABCD')}{rng.randint(1000, 9999)}", float(rng.randint(2, 14) * 500), st))
                did += 1
                idate = min(dd, TODAY)
                cd = custs[cid - 1][5]
                duedt = idate + timedelta(days=cd)
                paid_full = rng.random() < pay_p[cid] or (TODAY - duedt).days < -10 and rng.random() < .1
                if (TODAY - idate).days > 100 and rng.random() < .93:
                    paid_full = True
                if paid_full and duedt + timedelta(days=rng.randint(-10, 12)) <= TODAY:
                    paid, pon = float(total), duedt + timedelta(days=rng.randint(-10, 12))
                    pon = min(pon, TODAY)
                elif rng.random() < .15 and duedt < TODAY:
                    paid, pon = round(total * .5), min(TODAY, duedt + timedelta(days=rng.randint(-5, 5)))
                else:
                    paid, pon = 0.0, None
                stt = "Paid" if paid >= total else "Partial" if paid > 0 else "Overdue" if duedt < TODAY else "Unpaid"
                invs.append((len(invs) + 1, f"INV-{len(invs) + 1:05d}", oid, cid, _d(idate), float(round(total)), _d(duedt), float(paid), _d(pon) if pon else None, stt))
            oid += 1
    out["o2d_order"], out["o2d_order_item"], out["o2d_invoice"], out["o2d_dispatch"] = orders, items, invs, disp

    # purchase -----------------------------------------------------------------------------------------------------------
    out["vendor"] = [(i, n, c, ci, t, r) for i, (n, c, ci, t, r) in enumerate(VENDORS, 1)]
    pos, poi = [], []
    for k in range(1, 161):
        v = rng.choice(out["vendor"])
        pd_ = TODAY - timedelta(days=rng.randint(0, 150))
        exp = pd_ + timedelta(days=rng.randint(5, 15))
        slow = v[1] == "Aarav Fabrics"
        total = 0.0
        for it, un, rt in rng.sample(ITEMS[v[2]], k=min(len(ITEMS[v[2]]), rng.randint(1, 2))):
            q = float(rng.randint(80, 900)) if un != "trip" else float(rng.randint(1, 4))
            rate = rt * (1 + 0.07 * (150 - (TODAY - pd_).days) / 150 if v[1] == "Aarav Fabrics" else 1)
            poi.append((k, it, q, round(rate, 2), round(q * rate)))
            total += round(q * rate)
        age = (TODAY - pd_).days
        if age > 14:
            rec = exp + timedelta(days=rng.randint(2, 9) if slow and rng.random() < .6 else rng.randint(-3, 2))
            st = "Received" if rec <= TODAY else "Open"
            pos.append((k, f"PO-{k:04d}", v[0], _d(pd_), st, total, _d(exp), _d(rec) if st == "Received" else None))
        else:
            pos.append((k, f"PO-{k:04d}", v[0], _d(pd_), "Open", total, _d(exp), None))
    out["purchase_order"], out["purchase_order_item"] = pos, poi
    inv = [("Cotton yarn 40s", "Yarn", "kg", 820, 900, 310), ("Poplin fabric", "Fabric", "m", 5400, 3000, 135), ("Twill fabric", "Fabric", "m", 1900, 2500, 165), ("Denim fabric", "Fabric", "m", 2600, 1500, 220),
           ("Poly bags", "Packaging", "pcs", 9800, 5000, 4), ("Cartons", "Packaging", "pcs", 640, 800, 38), ("Reactive dye", "Dyes", "kg", 210, 120, 540), ("Buttons", "Trims", "gross", 340, 200, 95),
           ("Zippers", "Trims", "pcs", 3100, 2000, 14), ("Sewing thread", "Thread", "cone", 1450, 900, 62)]
    out["inventory"] = [tuple(x) for x in inv]

    # expenses, budget -----------------------------------------------------------------------------------------------------
    exps = []
    cats = [("Logistics", "Operations", 8000, 22000), ("Utilities", "Operations", 30000, 70000), ("Rent", "Admin", 90000, 90000), ("Marketing", "Sales", 5000, 60000), ("Repairs", "Operations", 3000, 40000),
            ("Travel", "Sales", 2000, 15000), ("Office supplies", "Admin", 1000, 9000), ("Professional fees", "Accounts", 5000, 35000), ("Insurance", "Admin", 20000, 20000)]
    for k in range(1, 700):
        c, dep, lo, hi = rng.choice(cats)
        exps.append((k, _d(TODAY - timedelta(days=rng.randint(0, 150))), c, dep, float(rng.randint(lo, hi)), rng.choice(["Local vendor", "Bank", "Cash", "Vendor"]), rng.choice(["Bank", "UPI", "Cash", "Cheque"]), rng.choice([1, 14, 24])))
    out["expense"] = exps
    out["budget"] = [("Sales", 55.0, 41.0, "Q4 hiring budget not yet used"), ("Operations", 210.0, 176.0, ""), ("HR & Admin", 18.0, 11.0, ""), ("Purchase", 480.0, 421.0, ""),
                     ("Accounts", 36.0, 30.0, ""), ("Hiring reserve (company)", 14.0, 3.0, "Approved pool for new roles this FY, Rs 11 lakh left")]
    out["hiring_costs"] = [("Avg time to hire a sales exec", "35 days"), ("Recruiter fee", "8.33% of annual salary"), ("Onboarding to full productivity", "about 75 days"),
                           ("Typical sales exec salary", "Rs 4.5-5 lakh per year"), ("Sales new hire first-year quit rate", "30%")]

    # maintenance, tasks, documents ----------------------------------------------------------------------------------------
    assets = [(1, "Cutting Machine A", "Cutting", "2019-03-01", "Running"), (2, "Cutting Machine B", "Cutting", "2020-06-01", "Running"), (3, "Stitching Line 1", "Floor 1", "2018-01-01", "Running"),
              (4, "Stitching Line 2", "Floor 1", "2018-01-01", "Running"), (5, "Stitching Line 3", "Floor 2", "2021-02-01", "Running"), (6, "Steam Press Unit", "Finishing", "2020-09-01", "Under repair"),
              (7, "Boiler", "Utility", "2017-05-01", "Running"), (8, "Generator 125kVA", "Utility", "2019-08-01", "Running"), (9, "Embroidery Machine", "Floor 2", "2022-04-01", "Running"), (10, "Packing Conveyor", "Dispatch", "2021-11-01", "Running")]
    out["maintenance_asset"] = assets
    tks = []
    for k in range(1, 71):
        raised = TODAY - timedelta(days=rng.randint(0, 150))
        closed = raised + timedelta(days=rng.randint(1, 6)) if (TODAY - raised).days > 5 and rng.random() < .85 else None
        tks.append((k, rng.randint(1, 10), rng.choice(["Belt snapped", "Motor overheating", "Needle breakage", "Oil leak", "Pressure drop", "Electrical fault", "Routine service"]),
                    rng.choice(["Low", "Medium", "High"]), "Closed" if closed else "Open", _d(raised), _d(closed) if closed else None, float(rng.randint(500, 18000))))
    out["maintenance_ticket"] = tks
    ts = []
    titles = ["Daily floor checklist", "Machine lubrication check", "Stock count", "Quality audit", "Prepare dispatch plan", "Collect payment follow-up", "Vendor quotation comparison", "Attendance verification", "Update lead status", "Month-end closing"]
    emp_dep = {e[0]: e[3] for e in active}
    for k in range(1, 421):
        a = rng.choice(active)
        due = TODAY - timedelta(days=rng.randint(-10, 60))
        done = rng.random() < (0.9 if (TODAY - due).days > 5 else 0.5)
        late = (not done) and due < TODAY
        ts.append((k, rng.choice(titles), rng.choice(["Checklist", "Delegation"]), a[3], a[0], rng.choice([1, 14, 24]), _d(due),
                   _d(due + timedelta(days=rng.randint(0, 3))) if done else None, "Done" if done else "Overdue" if late else "Pending"))
    out["cd_task"] = ts
    out["ds_document"] = [(1, "GST Registration", "Certificate", "Accounts", _d(TODAY + timedelta(days=2000))), (2, "Factory Licence", "Licence", "Operations", _d(TODAY + timedelta(days=38))),
                          (3, "Fire NOC", "Licence", "Operations", _d(TODAY + timedelta(days=21))), (4, "Pollution Control Consent", "Licence", "Operations", _d(TODAY + timedelta(days=110))),
                          (5, "Factory Insurance Policy", "Insurance", "Admin", _d(TODAY + timedelta(days=64))), (6, "Boiler Inspection Certificate", "Certificate", "Operations", _d(TODAY + timedelta(days=9))),
                          (7, "Shop and Establishment", "Licence", "Admin", _d(TODAY + timedelta(days=300))), (8, "ISO 9001 Certificate", "Certificate", "Design & QC", _d(TODAY + timedelta(days=240)))]
    out["ds_subscription"] = [(1, "Tally Prime", "Tally", 18000.0, "Yearly", _d(TODAY + timedelta(days=45))), (2, "Autorocket OS", "Botivate", 240000.0, "Yearly", _d(TODAY + timedelta(days=150))),
                              (3, "Microsoft 365", "Microsoft", 1800.0, "Monthly", _d(TODAY + timedelta(days=12))), (4, "Biometric AMC", "eSSL", 12000.0, "Yearly", _d(TODAY + timedelta(days=30))),
                              (5, "Internet leased line", "Airtel", 6500.0, "Monthly", _d(TODAY + timedelta(days=17))), (6, "WhatsApp Business API", "Gupshup", 4000.0, "Monthly", _d(TODAY + timedelta(days=5)))]
    out["goals"] = [("Revenue growth this FY", "30%", "26% so far, on track if sales stays strong"), ("Enter 2 new states", "by March", "1 done, needs new accounts"),
                    ("Delivery on time", "95%", "below target in recent months"), ("Cash buffer", "3 months of expenses", "met")]
    return out


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:", check_same_thread=False)
    data = generate(random.Random(42))
    for name, (cols, _) in TABLES.items():
        conn.execute(f"CREATE TABLE {name} ({cols})")
        rows = data.get(name, [])
        if rows:
            conn.executemany(f"INSERT INTO {name} VALUES ({','.join('?' * len(rows[0]))})", rows)
    for name, (sql, _) in VIEWS.items():
        conn.execute(f"CREATE VIEW {name} AS {sql}")
    conn.commit()
    return conn


# ---------------------------------------------------------------------------------------------------------------------
# helpers used by the agents, the report builder and the database viewer
# ---------------------------------------------------------------------------------------------------------------------
def _columns(conn: sqlite3.Connection, name: str) -> list[str]:
    return [r[1] for r in conn.execute(f"PRAGMA table_info({name})")]


def schema_text(conn: sqlite3.Connection | None = None, only: list[str] | None = None) -> str:
    conn = conn or _schema_conn()
    lines = []
    for name in [*TABLES, *VIEWS]:
        if only is None or name in only:
            lines.append(f"- {name}({', '.join(_columns(conn, name))}): {DESCRIPTIONS[name]}")
    return "\n".join(lines)


_SC: sqlite3.Connection | None = None


def _schema_conn() -> sqlite3.Connection:
    global _SC
    if _SC is None:
        _SC = connect()
    return _SC


def _expand(allowed: set[str]) -> set[str]:
    """A view reads its base tables, so allowing a view allows the tables inside it."""
    out = set(allowed)
    for _ in range(3):
        for v, (sql, _) in VIEWS.items():
            if v in out:
                out |= {w for w in re.findall(r"[a-z_0-9]+", sql) if w in TABLES or w in VIEWS}
    return out


def run_select(conn: sqlite3.Connection, sql: str, limit: int = 300, allowed: set[str] | None = None) -> tuple[list[str], list[list], int]:
    """Run one read-only SELECT. Returns (columns, rows, total_rows_seen). Anything else is refused."""
    q = sql.strip().rstrip(";").strip()
    if ";" in q or not q.lower().startswith(("select", "with")):
        raise ValueError("only a single SELECT is allowed")
    ok = _expand(allowed) if allowed is not None else None

    def auth(action, arg1=None, *_):
        if action == sqlite3.SQLITE_READ and ok is not None and arg1 not in ok:
            return sqlite3.SQLITE_DENY
        return sqlite3.SQLITE_OK if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_READ, sqlite3.SQLITE_FUNCTION, sqlite3.SQLITE_RECURSIVE) else sqlite3.SQLITE_DENY

    conn.set_authorizer(auth)
    try:
        cur = conn.execute(q)
        cols = [d[0] for d in cur.description or []]
        rows = [list(r) for r in cur.fetchmany(limit + 1)]
    finally:
        conn.set_authorizer(lambda *_a: sqlite3.SQLITE_OK)  # reset (passing None does not reliably clear it)
    return cols, rows[:limit], len(rows)


def snapshot(conn: sqlite3.Connection, tables: list[str]) -> str:
    """Plain-text dump of the (small) summary views an agent sees in a decision."""
    out = []
    for t in tables:
        cur = conn.execute(f"SELECT * FROM {t}")
        cols = [d[0] for d in cur.description]
        out.append(f"## {t}\n" + " | ".join(cols) + "\n" + "\n".join(" | ".join(str(v) for v in r) for r in cur.fetchall()))
    return "\n\n".join(out)


def catalog(conn: sqlite3.Connection) -> list[dict]:
    out = []
    for name in [*TABLES, *VIEWS]:
        n = conn.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
        out.append({"name": name, "kind": "table" if name in TABLES else "view", "description": DESCRIPTIONS[name], "columns": _columns(conn, name), "count": n})
    return out
