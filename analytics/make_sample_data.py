"""Создаёт вымышленные данные: sample_data.csv (продажи) и sample_schedule.csv (смены).

Случайные числа с фиксированным зерном: файлы всегда получаются одинаковыми. Имена, меню и цены придуманы,
суммы — в условных единицах. В данные намеренно заложено то, что должны найти расчёты:
- «Официант 04» последние две недели продаёт мало десертов;
- в эти же недели весь зал продаёт десерты немного хуже — это не вина отдельных людей;
- к «Стейку» гости чаще обычного берут «Красное, бокал», к «Чизкейку» — «Капучино»;
- имя одного сотрудника местами записано с лишними пробелами и в другом регистре.
"""
import csv
import random
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).parent
START, LAST_SALES, END = date(2026, 1, 1), date(2026, 3, 20), date(2026, 3, 31)
SLUMP = LAST_SALES - timedelta(days=13)          # две последние недели
FOOD = [("Стейк", 30), ("Паста", 14), ("Салат", 11), ("Суп", 9), ("Рыба", 24), ("Бургер", 15)]
DRINKS = [("Капучино", 5), ("Чай", 4), ("Лимонад", 6), ("Вода", 3)]
DESSERTS = [("Чизкейк", 8), ("Мороженое", 5), ("Тирамису", 9)]
WINES = [("Красное, бокал", 11), ("Белое, бокал", 10)]
#            имя            блюда  десерты  вино
PEOPLE = [("Официант 01", 1.25, 1.10, 1.3), ("Официант 02", 1.05, 1.30, 0.9), ("Официант 03", 1.00, 0.90, 1.0),
          ("Официант 04", 1.00, 1.15, 1.1), ("Официант 05", 0.85, 0.80, 0.7), ("Официант 06", 0.80, 0.95, 1.1)]


def main(seed: int = 40) -> None:
    rnd = random.Random(seed)
    sales, shifts, check_no = [], [], 1000
    for name, k_food, k_dessert, k_wine in PEOPLE:
        day = START
        while day <= END:
            if rnd.random() < 0.6:
                shifts.append((day, name))
                if day <= LAST_SALES:
                    k = k_dessert * (0.85 if day >= SLUMP else 1)
                    if name == "Официант 04" and day >= SLUMP:
                        k *= 0.35
                    for _ in range(rnd.randint(5, 6) + round((k_food - 1) * 6) + (day.weekday() >= 4)):
                        check_no += 1
                        guests = rnd.choices([1, 2, 3, 4], [25, 45, 15, 15])[0]
                        order: dict = {}

                        def add(item, category):
                            key = (item[0], category, item[1])
                            order[key] = order.get(key, 0) + 1

                        for _g in range(guests):
                            dish = rnd.choice(FOOD)
                            add(dish, "Кухня")
                            if rnd.random() < 0.3 * k_food:
                                add(rnd.choice(FOOD), "Кухня")
                            if rnd.random() < (0.40 if dish[0] == "Стейк" else 0.08) * k_wine:
                                add(WINES[0] if dish[0] == "Стейк" else rnd.choice(WINES), "Вино")
                            sweet = rnd.choice(DESSERTS) if rnd.random() < 0.42 * k else None
                            if sweet:
                                add(sweet, "Десерты")
                            if sweet and sweet[0] == "Чизкейк" and rnd.random() < 0.7:
                                add(DRINKS[0], "Напитки")
                            elif rnd.random() < 0.6:
                                add(rnd.choice(DRINKS), "Напитки")
                        time = f"{rnd.randint(12, 22):02d}:{rnd.randint(0, 59):02d}"
                        shown = " ОФИЦИАНТ  03 " if name == "Официант 03" and rnd.random() < 0.1 else name
                        sales += [(day, time, shown, check_no, guests, item, cat, qty, qty * price)
                                  for (item, cat, price), qty in order.items()]
            day += timedelta(days=1)
    sales.sort(key=lambda r: (r[0], r[1], r[3]))
    with open(HERE / "sample_data.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";", lineterminator="\n")
        w.writerow(["Дата", "Время", "Официант", "Номер чека", "Гостей", "Позиция", "Категория", "Количество", "Сумма"])
        w.writerows([f"{r[0]:%d.%m.%Y}", *r[1:]] for r in sales)
        w.writerow(["Всего", "", "", "", "", "", "", "", sum(r[8] for r in sales)])
    with open(HERE / "sample_schedule.csv", "w", encoding="utf-8", newline="") as f:
        w = csv.writer(f, delimiter=";", lineterminator="\n")
        w.writerow(["Дата", "Официант"])
        w.writerows([f"{d:%d.%m.%Y}", n] for d, n in sorted(shifts))
    print(f"Строк продаж: {len(sales)}, смен: {len(shifts)}")


if __name__ == "__main__":
    main()
