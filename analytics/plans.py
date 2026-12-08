"""Декомпозиция цели ресторана на личные планы.

Бизнес-вопрос: как разделить общую цель, чтобы планы были посильными, а их сумма равнялась цели?

    база   = норма за смену × смены в плановом месяце
    прирост = s + slope × (1 − норма / медиана команды), в пределах коридора
    план   = база × (1 + прирост)

Общий сдвиг s подбирается делением отрезка пополам так, чтобы сумма планов совпала с целью. Кто сильнее
медианы, получает меньший прирост в процентах, кто слабее — больший: у него больше запас роста.
Все числа ниже — пример, в продукте они задаются настройками.
"""
from __future__ import annotations

from dataclasses import dataclass
from statistics import median


@dataclass
class Waiter:
    name: str
    history: list[float]           # продажи по месяцам, свежий месяц первым
    history_shifts: list[int]      # отработано смен в тех же месяцах
    shifts: int                    # смен в плановом месяце (из расписания)


@dataclass
class PlanRow:
    name: str
    rate: float                    # норма за смену
    plan: float
    growth: float                  # прирост к базе, доля
    level: str


@dataclass
class Params:
    step: float = 1                                  # до чего округлять планы
    slope: float = 0.5                               # насколько прирост зависит от уровня
    corridor: tuple[float, float] = (0.0, 0.25)      # прирост: не ниже своего результата и не выше посильного
    weights: tuple[float, ...] = (0.5, 0.3, 0.2)     # вес месяцев в норме, свежий — больше
    ladder: tuple = ((4, 0.5), (8, 0.75))            # новичок: до какой смены какая доля нормы команды
    cap: float | None = None                         # потолок личного плана, None — без потолка


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


def rate_per_shift(w: Waiter, weights) -> float:
    """Норма за смену. Делим на отработанные смены, поэтому месяц с отпуском не делает человека «слабым»."""
    pairs = [(sales / sh, k) for sales, sh, k in zip(w.history, w.history_shifts, weights) if sh > 0]
    return sum(v * k for v, k in pairs) / sum(k for _, k in pairs) if pairs else 0.0


def ladder_factor(known: int, shifts: int, ladder) -> float:
    """Средняя доля нормы команды для новичка: каждая будущая смена берёт ступень по своему номеру."""
    def share(n):
        return next((f for limit, f in ladder if n <= limit), 1.0)
    return sum(share(known + i) for i in range(1, shifts + 1)) / shifts if shifts else share(known + 1)


def round_to_sum(values: list[float], step: float, total: float) -> list[float]:
    """Округлить до шага так, чтобы сумма осталась равной total (метод наибольших остатков)."""
    units = [v / step for v in values]
    floors = [int(u) for u in units]
    need = int(round(total / step)) - sum(floors)
    for i in sorted(range(len(units)), key=lambda i: units[i] - floors[i], reverse=True)[:max(0, need)]:
        floors[i] += 1
    return [f * step for f in floors]


def decompose(target: float, waiters: list[Waiter], p: Params | None = None) -> tuple[list[PlanRow], dict]:
    """Разложить цель на личные планы. info["reachable"] = False — цель вне посильного коридора команды."""
    p = p or Params()
    newbie = [sum(w.history_shifts) < p.ladder[-1][0] for w in waiters]
    rates = [rate_per_shift(w, p.weights) for w in waiters]
    med = median([r for r, n in zip(rates, newbie) if not n and r > 0] or [1.0])
    rates = [med * ladder_factor(sum(w.history_shifts), w.shifts, p.ladder) if n else r
             for w, r, n in zip(waiters, rates, newbie)]
    base = [r * w.shifts for r, w in zip(rates, waiters)]

    def growth(s: float) -> list[float]:
        return [0.0 if n else _clamp(s + p.slope * (1 - r / med), *p.corridor) for r, n in zip(rates, newbie)]

    def total(s: float) -> float:
        return sum(b * (1 + g) for b, g in zip(base, growth(s)))

    lo, hi = -2.0, 2.0
    for _ in range(100):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if total(mid) < target else (lo, mid)
    grow = growth((lo + hi) / 2)
    raw = [b * (1 + g) for b, g in zip(base, grow)]
    reachable = abs(sum(raw) - target) <= max(p.step, 0.005 * target)
    plans = round_to_sum(raw, p.step, target if reachable else sum(raw))
    over_cap = 0.0
    if p.cap:                              # излишек никому не раздаём: остальным план не завышается
        over_cap = sum(max(0.0, x - p.cap) for x in plans)
        plans = [min(x, p.cap) for x in plans]

    def level(rate, is_new):
        q = rate / med
        return "новичок" if is_new else "сильный" if q >= 1.15 else "растущий" if q <= 0.85 else "средний"

    rows = [PlanRow(w.name, r, x, x / b - 1 if b else 0.0, level(r, n))
            for w, r, x, b, n in zip(waiters, rates, plans, base, newbie)]
    return rows, {"reachable": reachable, "baseline": sum(base), "median_rate": med, "over_cap": over_cap}
