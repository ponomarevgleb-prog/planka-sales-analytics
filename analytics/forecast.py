"""Run-rate-прогноз выполнения плана на конец месяца.

Бизнес-вопрос: выполним ли план, если всё пойдёт как идёт, — и кому нужна помощь уже сейчас?

    прогноз = факт + сумма по оставшимся сменам (темп за смену × коэффициент дня недели)

В начале месяца у человека 2–3 смены, и одна удачная смена сильно завышает темп. Поэтому темп смешивается
с прошлым месяцем так, будто прошлый месяц — это ещё несколько смен (prior_shifts). К середине месяца
темп почти целиком складывается из текущих продаж.
"""
from __future__ import annotations

from datetime import date

from metrics import CHECKS, div

# прогноз / план: от какого значения какой статус (пример; в продукте это настройка ресторана)
STATUS = (("опережает", 1.05), ("в графике", 0.95), ("под угрозой", 0.85))


def weekday_factors(con, d1: str, d2: str) -> list[float]:
    """Насколько каждый день недели сильнее среднего по выручке за смену (1.0 — обычный день), Пн…Вс."""
    by: list[list[float]] = [[] for _ in range(7)]
    for r in con.execute(CHECKS + "SELECT date, waiter_id, SUM(a) AS a FROM c GROUP BY date, waiter_id", (d1, d2)):
        by[date.fromisoformat(r["date"]).weekday()].append(r["a"])
    avg = [div(sum(x), len(x)) for x in by]
    overall = div(sum(avg), len([a for a in avg if a])) or 1
    return [a / overall if a else 1.0 for a in avg]


def run_rate(fact: float, worked: int, prior_rate: float | None, prior_shifts: int = 3) -> float:
    """Темп за смену: продажи этого месяца, смешанные с темпом прошлого."""
    if not prior_rate:
        return div(fact, worked)
    return (fact + prior_shifts * prior_rate) / (worked + prior_shifts)


def forecast(fact: float, worked: int, prior_rate: float | None, left: list[date], factors: list[float],
             prior_shifts: int = 3) -> float:
    """Прогноз на конец месяца. left — даты оставшихся смен по расписанию."""
    rate = run_rate(fact, worked, prior_rate, prior_shifts)
    return fact + sum(rate * factors[d.weekday()] for d in left)


def status(forecast_value: float, plan: float, levels=STATUS) -> str:
    ratio = div(forecast_value, plan)
    return next((name for name, limit in levels if ratio >= limit), "отстаёт")
