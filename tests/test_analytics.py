"""Тесты аналитических модулей. Запуск из корня репозитория: pytest"""
import csv
import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

ANALYTICS = Path(__file__).parent.parent / "analytics"
sys.path.insert(0, str(ANALYTICS))

import basket  # noqa: E402
import deviations  # noqa: E402
import forecast  # noqa: E402
import loader  # noqa: E402
import metrics  # noqa: E402
import plans  # noqa: E402

SAMPLE = ANALYTICS / "sample_data.csv"


@pytest.fixture
def con():
    c = loader.connect()
    loader.save_sales(c, loader.parse_sales(SAMPLE))
    return c


def small_db(rows):
    """rows: (дата, сотрудник, чек, гостей, позиция, категория, количество, сумма)"""
    c = loader.connect()
    for w in sorted({r[1] for r in rows}):
        c.execute("INSERT INTO waiters VALUES (?, ?)", (w, f"Официант {w}"))
    c.executemany("INSERT INTO sales VALUES (?,'12:00',?,?,?,?,?,?,?)", rows)
    return c


# ---------- импорт и сверка ----------

def test_sample_reconciles():
    assert loader.parse_sales(SAMPLE)["check"]["diff"] == 0


def test_lost_rows_are_caught_and_not_saved(tmp_path):
    """Из файла пропал один день — сверка не сходится, в базу ничего не попадает."""
    lines = [x for x in SAMPLE.read_text(encoding="utf-8").splitlines() if not x.startswith("10.02.2026")]
    bad = tmp_path / "bad.csv"
    bad.write_text("\n".join(lines), encoding="utf-8")
    parsed = loader.parse_sales(bad)
    assert parsed["check"]["ok"] is False
    c = loader.connect()
    with pytest.raises(ValueError, match="не сошёлся"):
        loader.save_sales(c, parsed)
    assert c.execute("SELECT COUNT(*) FROM sales").fetchone()[0] == 0


def test_rounding_is_tolerated():
    rows = [{"amount": 100.0}] * 1000
    assert loader.reconcile(rows, 100_008)["ok"] is True
    assert loader.reconcile(rows, 100_100)["ok"] is False


def test_second_load_does_not_duplicate(con):
    before = con.execute("SELECT COUNT(*), SUM(amount) FROM sales").fetchone()
    loader.save_sales(con, loader.parse_sales(SAMPLE))
    assert tuple(con.execute("SELECT COUNT(*), SUM(amount) FROM sales").fetchone()) == tuple(before)


def test_name_variants_are_one_person(con):
    assert con.execute("SELECT COUNT(*) FROM waiters").fetchone()[0] == 6


def test_name_matching():
    known = ["Кузнецова Анна", "Петров Иван", "Петрова Инна"]
    assert loader.match_name("  кузнецова   анна ", known) == "Кузнецова Анна"
    assert loader.match_name("Кузнецева Анна", known) == "Кузнецова Анна"      # опечатка
    assert loader.match_name("Петрова Иван", ["Петров Иван"]) is None          # не угадываем пол и человека
    assert loader.match_name("Сидоров Олег", known) is None


# ---------- KPI ----------

def test_kpi_by_hand():
    c = small_db([("2026-01-05", 1, "a", 2, "Паста", "food", 3, 60), ("2026-01-05", 1, "a", 2, "Торт", "dessert", 1, 20),
                  ("2026-01-06", 1, "b", 1, "Суп", "food", 1, 20)])
    k = metrics.by_waiter(c, "2026-01-01", "2026-01-31")[1]
    assert (k["revenue"], k["checks"], k["guests"], k["shifts"]) == (100, 2, 3, 2)
    assert k["avg_check"] == 50 and k["per_shift"] == 50 and k["per_guest"] == pytest.approx(100 / 3)
    assert k["dessert_share"] == pytest.approx(0.2) and k["upsell_share"] == 0.5 and k["dishes_per_check"] == 2


def test_kpi_equals_independent_recount(con):
    """Аудит формул: те же показатели заново, прямо из CSV и без SQL."""
    people: dict = {}
    with open(SAMPLE, encoding="utf-8") as f:
        for r in csv.DictReader(f, delimiter=";"):
            if r["Дата"] == "Всего" or r["Дата"][3:] != "02.2026":
                continue
            p = people.setdefault(" ".join(r["Официант"].split()).lower(), {"rev": 0, "des": 0, "guests": {}, "days": set()})
            p["rev"] += float(r["Сумма"])
            p["des"] += float(r["Сумма"]) if r["Категория"] == "Десерты" else 0
            p["guests"][r["Номер чека"]] = int(r["Гостей"])
            p["days"].add(r["Дата"])
    stats = metrics.by_waiter(con, *metrics.month_bounds("2026-02"))
    names = {r["id"]: r["name"].lower() for r in con.execute("SELECT * FROM waiters")}
    assert len(stats) == len(people) == 6
    for wid, k in stats.items():
        p = people[" ".join(names[wid].split())]
        assert k["revenue"] == p["rev"] and k["checks"] == len(p["guests"]) and k["shifts"] == len(p["days"])
        assert k["per_guest"] == pytest.approx(p["rev"] / sum(p["guests"].values()))
        assert k["dessert_share"] == pytest.approx(p["des"] / p["rev"])


def test_hall_equals_sum_of_people(con):
    period = metrics.month_bounds("2026-02")
    hall, people = metrics.hall(con, *period), metrics.by_waiter(con, *period).values()
    for key in ("revenue", "checks", "guests", "shifts", "desserts"):
        assert hall[key] == pytest.approx(sum(p[key] for p in people))


# ---------- прогноз ----------

def test_forecast_by_hand():
    factors = [1, 1, 1, 1, 1.2, 1, 1]                          # пятница сильнее на 20%
    left = [date(2026, 3, 26), date(2026, 3, 27)]              # четверг и пятница
    # темп = (1000 + 3 × 80) / (10 + 3) = 95,38; прогноз = 1000 + 95,38 × (1 + 1,2)
    assert forecast.forecast(1000, 10, 80, left, factors) == pytest.approx(1000 + 1240 / 13 * 2.2)


def test_one_lucky_shift_does_not_inflate_rate():
    assert forecast.run_rate(300, 1, 100) == 150               # а не 300
    assert forecast.run_rate(300, 1, None) == 300              # сравнить не с чем


def test_closed_month_forecast_is_fact():
    assert forecast.forecast(500, 10, 40, [], [1] * 7) == 500


def test_status():
    assert [forecast.status(x, 100) for x in (106, 96, 86, 50)] == ["опережает", "в графике", "под угрозой", "отстаёт"]


# ---------- личные планы ----------

def team():
    w = plans.Waiter
    return [w("Сильный", [300, 300, 300], [20, 20, 20], 20), w("Средний", [200, 200, 200], [20, 20, 20], 20),
            w("Растущий", [100, 100, 100], [20, 20, 20], 20), w("Отпуск", [200, 200, 200], [20, 20, 20], 10)]


def test_plans_sum_to_target():
    rows, info = plans.decompose(780, team())
    assert info["reachable"] and sum(r.plan for r in rows) == 780


def test_weaker_grow_more_in_percent():
    g = {r.name: r.growth for r in plans.decompose(780, team())[0]}
    assert g["Растущий"] > g["Средний"] > g["Сильный"] >= 0


def test_vacation_month_does_not_make_weak():
    t = team() + [plans.Waiter("После отпуска", [200, 50, 200], [20, 5, 20], 20)]
    assert {r.name: r.level for r in plans.decompose(980, t)[0]}["После отпуска"] == "средний"


def test_unreachable_target_is_flagged():
    assert not plans.decompose(5000, team())[1]["reachable"]


def test_cap_is_not_redistributed():
    free, _ = plans.decompose(780, team())
    capped, info = plans.decompose(780, team(), plans.Params(cap=250))
    assert [c.plan for c in capped] == [min(f.plan, 250) for f in free]
    assert sum(c.plan for c in capped) + info["over_cap"] == 780


def test_newbie_ladder():
    assert plans.ladder_factor(0, 8, ((4, 0.5), (8, 0.75))) == pytest.approx(0.625)
    rows, _ = plans.decompose(850, team() + [plans.Waiter("Новый", [20], [2], 10)])
    new = rows[-1]
    assert new.level == "новичок" and sum(r.plan for r in rows) == 850


# ---------- отклонения ----------

def weeks(drop_one: float, drop_all: float):
    """Пять сотрудников, 6 недель по 4 смены; в двух последних неделях продажи падают."""
    end, rows = date(2026, 3, 29), []
    for w in range(1, 6):
        for week in range(6):
            for shift in range(4):
                day = end - timedelta(days=7 * week + shift)
                k = (drop_all * (drop_one if w == 1 else 1)) if week < 2 else 1
                rows.append((day.isoformat(), w, "c", 10, "Торт", "dessert", 10 * k, 100 * k))
    return small_db(rows), end


def test_dip_found_for_one_person():
    c, end = weeks(drop_one=0.6, drop_all=1)
    assert {x["waiter_id"] for x in deviations.find_dips(c, end)} == {1}


def test_common_slump_is_not_personal():
    """Весь зал просел на 40% — личных сигналов нет."""
    c, end = weeks(drop_one=1, drop_all=0.6)
    assert deviations.find_dips(c, end) == []


def test_sample_dip(con):
    found = deviations.find_dips(con, date(2026, 3, 20))
    names = {r["id"]: r["name"] for r in con.execute("SELECT * FROM waiters")}
    assert [(names[x["waiter_id"]], x["metric"]) for x in found] == [("Официант 04", "десерты за смену")]


# ---------- корзина ----------

def test_lift_by_hand():
    both, only_a, only_b = {"Стейк": "food", "Вино": "wine"}, {"Стейк": "food"}, {"Вино": "wine"}
    checks = [(1, 2, both)] * 40 + [(1, 2, only_a)] * 10 + [(1, 2, only_b)] * 10 + [(1, 2, {"Суп": "food"})] * 40
    p = basket.find_pairs(checks)[0]
    assert (p["item"], p["with"]) == ("Стейк", "Вино")
    assert p["rate"] == pytest.approx(0.8) and p["lift"] == pytest.approx(0.8 / 0.5)


def test_big_tables_do_not_create_pairs():
    """Обе позиции берут все большие столы и никто из маленьких: связь — в числе гостей, а не в самих позициях."""
    checks = [(1, 6, {"Суп": "food", "Чай": "drink"})] * 50 + [(1, 1, {"Паста": "food"})] * 50
    assert basket.find_pairs(checks) == []


def test_sample_pairs(con):
    pairs = {(p["item"], p["with"]) for p in basket.find_pairs(basket.read_checks(con, "2026-01-01", "2026-03-20"))}
    assert {("Стейк", "Красное, бокал"), ("Чизкейк", "Капучино")} <= pairs
