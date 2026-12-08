"""Пример: все расчёты на вымышленных данных. Запуск из корня репозитория: python analytics/example.py

Нужен только Python 3.10+, дополнительных библиотек нет.
"""
import sys
from datetime import date
from pathlib import Path

HERE = Path(__file__).parent
sys.path.insert(0, str(HERE))

import basket      # noqa: E402
import deviations  # noqa: E402
import forecast    # noqa: E402
import loader      # noqa: E402
import metrics     # noqa: E402
import plans       # noqa: E402

MONTH, HISTORY = "2026-03", ["2026-02", "2026-01"]
TARGET_GROWTH = 1.10                       # цель зала: на 10% выше обычного темпа


def num(x, digits=0):
    return f"{x:,.{digits}f}".replace(",", " ").replace(".", ",")


def pct(x, sign=False):
    return f"{x * 100:{'+' if sign else ''}.0f}%"


def title(text):
    print(f"\n{text}\n{'-' * len(text)}")


def main():
    sys.stdout.reconfigure(encoding="utf-8")
    con = loader.connect()

    title("1. Загрузка и сверка с кассой")
    loader.load_schedule(con, HERE / "sample_schedule.csv")          # расписание — справочник имён
    parsed = loader.parse_sales(HERE / "sample_data.csv")
    check = parsed["check"]
    print(f"Строк: {loader.save_sales(con, parsed)}, период {parsed['date_from']} … {parsed['date_to']}")
    print(f"Итог выгрузки {num(check['file_total'])}, загружено {num(check['loaded'])}, "
          f"разница {num(check['diff'])} — {'сошлось' if check['ok'] else 'НЕ СОШЛОСЬ'}")
    names = {r["id"]: r["name"] for r in con.execute("SELECT id, name FROM waiters ORDER BY name")}
    print(f"Сотрудников: {len(names)} (разные написания одного имени объединены)")

    d1, d2 = metrics.month_bounds(MONTH)
    now = metrics.by_waiter(con, d1, d2)
    past = [metrics.by_waiter(con, *metrics.month_bounds(m)) for m in HISTORY]

    title(f"2. KPI за {MONTH}, по {parsed['date_to']}")
    print(f"{'':12}{'Выручка':>9}{'Смен':>6}{'Ср. чек':>9}{'На гостя':>10}{'Десерты':>9}{'Блюд/чек':>10}{'Допродажа':>11}")
    for label, k in [*((names[w], now[w]) for w in names), ("Зал", metrics.hall(con, d1, d2))]:
        print(f"{label:12}{num(k['revenue']):>9}{k['shifts']:>6}{num(k['avg_check'], 1):>9}{num(k['per_guest'], 1):>10}"
              f"{pct(k['dessert_share']):>9}{num(k['dishes_per_check'], 2):>10}{pct(k['upsell_share']):>11}")
    print("Десерты — доля в выручке. Допродажа — чеки, где блюд больше, чем гостей.")

    title("3. Личные планы по выручке: цель зала → сотрудники")
    shifts = {r["waiter_id"]: r["n"] for r in con.execute(
        "SELECT waiter_id, COUNT(*) AS n FROM shifts WHERE date BETWEEN ? AND ? GROUP BY waiter_id", (d1, d2))}
    team = [plans.Waiter(names[w], [p[w]["revenue"] for p in past], [p[w]["shifts"] for p in past], shifts[w]) for w in names]
    params = plans.Params(step=10)
    baseline = plans.decompose(1, team, params)[1]["baseline"]
    target = round(baseline * TARGET_GROWTH, -2)
    rows, info = plans.decompose(target, team, params)
    print(f"Обычный темп {num(baseline)} → цель {num(target)} ({'достижима' if info['reachable'] else 'вне коридора'})")
    print(f"{'':12}{'Уровень':>10}{'За смену':>10}{'Смен':>6}{'Прирост':>9}{'План':>8}")
    for w, r in zip(team, rows):
        print(f"{r.name:12}{r.level:>10}{num(r.rate):>10}{w.shifts:>6}{pct(r.growth, True):>9}{num(r.plan):>8}")
    print(f"Сумма личных планов {num(sum(r.plan for r in rows))} = цель {num(target)}")

    title("4. Run-rate-прогноз на конец месяца")
    factors = forecast.weekday_factors(con, HISTORY[-1] + "-01", parsed["date_to"])
    print("Коэффициенты дней недели (Пн–Вс):", "  ".join(num(f, 2) for f in factors))
    print(f"{'':12}{'Факт':>8}{'Осталось смен':>15}{'Прогноз':>9}{'План':>8}{'Прогноз/план':>14}  Статус")
    total = 0.0
    for w, r in zip(names, rows):
        left = [date.fromisoformat(x["date"]) for x in con.execute(
            "SELECT date FROM shifts WHERE waiter_id = ? AND date > ? AND date <= ?", (w, parsed["date_to"], d2))]
        f = forecast.forecast(now[w]["revenue"], now[w]["shifts"], past[0][w]["per_shift"], left, factors)
        total += f
        print(f"{names[w]:12}{num(now[w]['revenue']):>8}{len(left):>15}{num(f):>9}{num(r.plan):>8}"
              f"{pct(f / r.plan):>14}  {forecast.status(f, r.plan)}")
    print(f"Зал: прогноз {num(total)} при цели {num(target)} — {pct(total / target)}")

    title("5. Отклонения от личного бенчмарка (две недели подряд)")
    dips = deviations.find_dips(con, date.fromisoformat(parsed["date_to"]))
    for x in dips:
        print(f"{names[x['waiter_id']]}: {x['metric']} {num(x['norm'], 1)} → {num(x['last_week'], 1)} ({pct(x['raw'], True)}); "
              f"зал за ту же неделю {pct(x['hall'], True)}, с поправкой на зал {pct(x['adjusted'], True)}")
    if not dips:
        print("Никто не просел")

    title("6. Анализ корзины: что берут вместе")
    for p in basket.find_pairs(basket.read_checks(con, parsed["date_from"], parsed["date_to"]))[:5]:
        best, worst = max(p["by_waiter"], key=p["by_waiter"].get), min(p["by_waiter"], key=p["by_waiter"].get)
        print(f"«{p['item']}» → «{p['with']}»: {pct(p['rate'])} чеков, lift {num(p['lift'], 2)}; "
              f"чаще всех {names[best]} ({pct(p['by_waiter'][best])}), реже — {names[worst]} ({pct(p['by_waiter'][worst])})")


if __name__ == "__main__":
    main()
