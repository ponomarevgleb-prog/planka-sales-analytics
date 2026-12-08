"""Отклонения сотрудника от его личного бенчмарка с поправкой на динамику зала.

Бизнес-вопрос: кто действительно просел, а кому просто досталась слабая неделя?

    отклонение = (неделя / личная норма) / (то же у середины зала) − 1

Личная норма — 4 недели до двух последних. Сигнал — только если обе последние недели ниже порога:
одна слабая неделя у официанта обычно случайность, особенно по вину.
"""
from __future__ import annotations

from datetime import date, timedelta
from statistics import median

from metrics import by_waiter

# показатель → (название, порог падения); пример, в продукте это настройка ресторана
METRICS = {"desserts_per_shift": ("десерты за смену", 0.20),
           "wine_per_shift": ("вино за смену", 0.35),
           "per_guest": ("выручка на гостя", 0.20)}
WEEK, BASE = 7, 28
MIN_WEEK_SHIFTS, MIN_BASE_SHIFTS = 2, 5      # меньше смен — выводов не делаем


def _period(con, day: date, skip: int, days: int) -> dict[int, dict]:
    """Показатели за days дней, которые закончились за skip дней до day."""
    end = day - timedelta(days=skip)
    return by_waiter(con, (end - timedelta(days=days - 1)).isoformat(), end.isoformat())


def find_dips(con, day: date, metrics=METRICS) -> list[dict]:
    """Кто просел две недели подряд на дату day. Самые сильные падения — первыми."""
    last, before, base = _period(con, day, 0, WEEK), _period(con, day, WEEK, WEEK), _period(con, day, 2 * WEEK, BASE)
    people = [w for w in base if w in last and w in before and base[w]["shifts"] >= MIN_BASE_SHIFTS
              and min(last[w]["shifts"], before[w]["shifts"]) >= MIN_WEEK_SHIFTS]
    out = []
    for key, (label, limit) in metrics.items():
        # как изменился весь зал: общий спад недели не записываем на человека
        hall = [median([wk[w][key] / base[w][key] for w in people if base[w][key]] or [1.0]) or 1.0
                for wk in (last, before)]
        for w in people:
            norm = base[w][key]
            if not norm:
                continue
            raw = [wk[w][key] / norm - 1 for wk in (last, before)]
            adjusted = [(1 + r) / h - 1 for r, h in zip(raw, hall)]
            if max(adjusted) <= -limit:
                out.append({"waiter_id": w, "metric": label, "norm": norm, "last_week": last[w][key],
                            "raw": raw[0], "adjusted": adjusted[0], "adjusted_prev": adjusted[1], "hall": hall[0] - 1})
    return sorted(out, key=lambda x: x["adjusted"])
