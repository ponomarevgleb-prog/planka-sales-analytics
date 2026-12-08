"""KPI сотрудников и зала из построчных продаж.

Бизнес-вопрос: как продаёт каждый официант, если убрать влияние числа смен и гостей?

Сначала строки собираются в чеки (SQL), затем чеки — в показатели. Считать по строкам напрямую нельзя:
число гостей повторяется в каждой строке чека, и гости посчитались бы по нескольку раз.
"""
from __future__ import annotations

import calendar
from statistics import median

CHECKS = """
WITH c AS (
  SELECT waiter_id, date, check_no, MAX(guests) AS g, SUM(amount) AS a,
         SUM(CASE WHEN category = 'dessert' THEN qty ELSE 0 END)    AS dessert_qty,
         SUM(CASE WHEN category = 'dessert' THEN amount ELSE 0 END) AS dessert_amount,
         SUM(CASE WHEN category = 'wine' THEN amount ELSE 0 END)    AS wine,
         SUM(CASE WHEN category IN ('drink', 'wine') THEN qty ELSE 0 END) AS drinks,
         SUM(CASE WHEN category = 'food' THEN qty ELSE 0 END)       AS dishes
  FROM sales WHERE date BETWEEN ? AND ?
  GROUP BY waiter_id, date, check_no)
"""


def month_bounds(month: str) -> tuple[str, str]:
    """«2026-02» → («2026-02-01», «2026-02-28»)."""
    y, m = map(int, month.split("-"))
    return f"{month}-01", f"{month}-{calendar.monthrange(y, m)[1]:02d}"


def div(a, b) -> float:
    return a / b if b else 0.0


def _kpis(r) -> dict:
    rev, checks, guests, shifts = r["revenue"] or 0, r["checks"] or 0, r["guests"] or 0, r["shifts"] or 0
    return {
        "revenue": rev, "checks": checks, "guests": guests, "shifts": shifts,
        "desserts": r["desserts"] or 0, "wine": r["wine"] or 0,
        "avg_check": div(rev, checks),                          # средний чек
        "per_guest": div(rev, guests),                          # выручка на гостя
        "per_shift": div(rev, shifts),                          # выручка за смену
        "desserts_per_shift": div(r["desserts"] or 0, shifts),
        "wine_per_shift": div(r["wine"] or 0, shifts),
        "dessert_share": div(r["dessert_amount"] or 0, rev),    # доля десертов в выручке
        "wine_share": div(r["wine"] or 0, rev),
        "dishes_per_check": div(r["dishes"] or 0, checks),      # глубина чека: блюда
        "drinks_per_check": div(r["drinks"] or 0, checks),      # глубина чека: напитки
        "upsell_share": div(r["upsell"] or 0, checks),          # чеков, где блюд больше, чем гостей
    }


_SELECT = """
SELECT {key} COUNT(*) AS checks, SUM(g) AS guests, SUM(a) AS revenue, SUM(dessert_qty) AS desserts,
       SUM(dessert_amount) AS dessert_amount, SUM(wine) AS wine, SUM(drinks) AS drinks, SUM(dishes) AS dishes,
       SUM(dishes > g) AS upsell, {shifts} AS shifts
FROM c {group}
"""


def by_waiter(con, d1: str, d2: str) -> dict[int, dict]:
    """Показатели каждого сотрудника за период. Смена — день, в который у него были продажи."""
    sql = CHECKS + _SELECT.format(key="waiter_id,", shifts="COUNT(DISTINCT date)", group="GROUP BY waiter_id")
    return {r["waiter_id"]: _kpis(r) for r in con.execute(sql, (d1, d2))}


def hall(con, d1: str, d2: str) -> dict:
    """Показатели зала: считаются из сумм, а не как среднее средних."""
    sql = CHECKS + _SELECT.format(key="", shifts="COUNT(DISTINCT waiter_id || date)", group="")
    return _kpis(con.execute(sql, (d1, d2)).fetchone())


def team_median(stats: dict[int, dict], key: str, min_shifts: int = 5) -> float:
    """Середина команды. Медиана, а не среднее: один очень сильный сотрудник не сдвигает планку для всех."""
    pool = [s for s in stats.values() if s["shifts"] >= min_shifts] or list(stats.values())
    return median(s[key] for s in pool) if pool else 0.0
