"""Анализ корзины: что гости берут вместе (парные продажи, lift).

Бизнес-вопрос: что предлагать к заказу и кто из официантов умеет это делать?

    частота = чеки с A и B / чеки с A
    lift    = частота / ожидаемая частота, если бы A и B выбирали независимо

Ожидаемая частота считается отдельно для столов на 1, 2, 3… гостей. Иначе в «пары» попало бы что угодно:
в чеке на шестерых просто больше позиций.
"""
from __future__ import annotations

from collections import Counter

ORDER = {"food": 0, "dessert": 1, "wine": 2, "drink": 3}      # пару показываем в направлении «к блюду — напиток»


def read_checks(con, d1: str, d2: str) -> list[tuple[int, int, dict]]:
    """Чеки периода: (сотрудник, гостей за столом, {позиция: категория})."""
    checks: dict[tuple, tuple] = {}
    for r in con.execute("SELECT waiter_id, date, check_no, guests, item, category FROM sales "
                         "WHERE date BETWEEN ? AND ? AND category <> 'other'", (d1, d2)):
        key = (r["waiter_id"], r["date"], r["check_no"])
        checks.setdefault(key, (r["waiter_id"], min(r["guests"], 6), {}))[2][r["item"]] = r["category"]
    return list(checks.values())


def find_pairs(checks, min_checks: int = 30, min_rate: float = 0.15, min_lift: float = 1.3,
               waiter_min: int = 5) -> list[dict]:
    """Устойчивые пары между разными группами меню и то, как часто они срабатывают у каждого сотрудника."""
    by_size = Counter(size for _, size, _ in checks)
    count, sized, together, category = Counter(), Counter(), Counter(), {}
    for _, size, items in checks:
        category.update(items)
        for a in items:
            count[a] += 1
            sized[a, size] += 1
            for b in items:
                if items[a] != items[b]:
                    together[a, b] += 1
    found = []
    for (a, b), n in together.items():
        if count[a] < min_checks or ORDER[category[a]] > ORDER[category[b]]:
            continue
        rate = n / count[a]
        expected = sum(sized[a, s] * sized[b, s] / by_size[s] for s in by_size) / count[a]
        lift = rate / expected
        if rate >= min_rate and lift >= min_lift:
            found.append({"item": a, "with": b, "rate": rate, "lift": lift, "checks": count[a]})
    for p in found:
        seen, hit = Counter(), Counter()
        for waiter, _, items in checks:
            if p["item"] in items:
                seen[waiter] += 1
                hit[waiter] += p["with"] in items
        p["by_waiter"] = {w: hit[w] / seen[w] for w in seen if seen[w] >= waiter_min}
    return sorted(found, key=lambda p: -p["lift"] * p["rate"])
