"""Импорт и очистка выгрузки продаж, сверка итога с кассой.

Бизнес-вопрос: можно ли доверять цифрам в отчёте?

Что делает модуль:
1. читает построчную выгрузку (одна строка — одна позиция в чеке);
2. чистит даты, числа и имена; строку «Всего» и пустые строки не считает продажами;
3. сверяет сумму загруженных строк с итогом «Всего» из самой выгрузки;
4. складывает данные в SQLite. Повторная загрузка того же периода заменяет его, а не задваивает.
"""
from __future__ import annotations

import csv
import sqlite3
from datetime import datetime

CATEGORIES = {"Кухня": "food", "Напитки": "drink", "Десерты": "dessert", "Вино": "wine"}
COLUMNS = ("Дата", "Время", "Официант", "Номер чека", "Гостей", "Позиция", "Категория", "Количество", "Сумма")

SCHEMA = """
CREATE TABLE waiters (id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE);
CREATE TABLE sales (
    date TEXT NOT NULL, time TEXT, waiter_id INTEGER NOT NULL REFERENCES waiters(id),
    check_no TEXT NOT NULL, guests INTEGER NOT NULL, item TEXT NOT NULL,
    category TEXT NOT NULL, qty REAL NOT NULL, amount REAL NOT NULL);
CREATE INDEX sales_waiter ON sales(waiter_id, date);
CREATE TABLE shifts (date TEXT NOT NULL, waiter_id INTEGER NOT NULL REFERENCES waiters(id),
    PRIMARY KEY (date, waiter_id));
"""


def connect(path: str = ":memory:") -> sqlite3.Connection:
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


# ---------- очистка ----------

def to_number(value) -> float:
    """«1 234,50» → 1234.5. Нечисловое значение — ошибка: молча превращать его в ноль нельзя."""
    return float(str(value).replace("\xa0", "").replace(" ", "").replace(",", "."))


def to_date(value) -> str | None:
    """«05.03.2026» или «2026-03-05» → «2026-03-05»; не дата — None."""
    text = str(value or "").strip()[:10]
    for fmt in ("%d.%m.%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, fmt).date().isoformat()
        except ValueError:
            pass
    return None


def norm_name(name: str) -> str:
    """Единый вид имени для сравнения: без лишних пробелов, регистра и разницы «е/ё»."""
    return " ".join(str(name or "").lower().replace("ё", "е").split())


def levenshtein(a: str, b: str) -> int:
    """Сколько правок (вставка, удаление, замена буквы) нужно, чтобы из a получить b."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def match_name(name: str, known: list[str]) -> str | None:
    """Найти сотрудника по имени из файла: точное совпадение, затем опечатка в фамилии (1–2 буквы).

    Если подходят двое или никто — None: решает человек, программа не угадывает.
    """
    key = norm_name(name)
    for k in known:
        if norm_name(k) == key:
            return k
    parts = key.split()
    if not parts or len(parts[0]) < 5:
        return None
    hits = []
    for k in known:
        other = norm_name(k).split()
        if parts[0] != other[0] and parts[0].rstrip("а") == other[0].rstrip("а"):
            continue                       # мужская и женская фамилия — разные люди
        if parts[1:2] == other[1:2] and levenshtein(parts[0], other[0]) <= 2:
            hits.append(k)
    return hits[0] if len(hits) == 1 else None


# ---------- чтение и сверка ----------

def reconcile(rows: list[dict], file_total: float | None) -> dict:
    """Сверка: сумма загруженных строк против итога «Всего» в выгрузке.

    Допуск — только на округление: каждая строка округлена до целого, поэтому до 0,5 на строку,
    но не больше 0,01% суммы (и не меньше 1). Пропавший день или сотрудник в допуск не попадёт.
    """
    loaded = round(sum(r["amount"] for r in rows), 2)
    if file_total is None:
        return {"file_total": None, "loaded": loaded, "diff": None, "ok": None}
    diff = round(loaded - file_total, 2)
    tolerance = max(1.0, min(0.5 * len(rows), abs(file_total) * 1e-4))
    return {"file_total": file_total, "loaded": loaded, "diff": diff, "ok": abs(diff) <= tolerance}


def parse_sales(path) -> dict:
    """Прочитать выгрузку. Возвращает строки, число пропущенных строк, период и результат сверки."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f, delimiter=";")
        missing = [c for c in COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError("В файле нет столбцов: " + ", ".join(missing))
        rows, skipped, file_total = [], 0, None
        for n, r in enumerate(reader, 2):
            if (r["Дата"] or "").strip().lower().startswith("всего"):
                file_total = to_number(r["Сумма"])
                continue
            day, name = to_date(r["Дата"]), " ".join((r["Официант"] or "").split())
            if not day or not name:
                skipped += 1
                continue
            try:
                rows.append({"date": day, "time": r["Время"], "waiter": name, "check_no": r["Номер чека"].strip(),
                             "guests": max(1, int(to_number(r["Гостей"]))), "item": r["Позиция"].strip(),
                             "category": CATEGORIES.get(r["Категория"].strip(), "other"),
                             "qty": to_number(r["Количество"]), "amount": to_number(r["Сумма"])})
            except ValueError as e:
                raise ValueError(f"Строка {n}: не удалось прочитать число ({e})") from e
    if not rows:
        raise ValueError("В файле нет строк с продажами")
    return {"rows": rows, "skipped": skipped, "check": reconcile(rows, file_total),
            "date_from": min(r["date"] for r in rows), "date_to": max(r["date"] for r in rows)}


# ---------- запись в базу ----------

def waiter_id(con, name: str) -> int:
    """id сотрудника; нового заводим с именем из файла."""
    known = {r["name"]: r["id"] for r in con.execute("SELECT id, name FROM waiters")}
    found = match_name(name, list(known))
    return known[found] if found else con.execute("INSERT INTO waiters(name) VALUES (?)", (name,)).lastrowid


def save_sales(con, parsed: dict) -> int:
    """Записать продажи. Период файла заменяется целиком — повторная загрузка не задваивает данные."""
    check = parsed["check"]
    if check["ok"] is False:
        raise ValueError(f"Итог не сошёлся с кассой: разница {check['diff']}. Данные не записаны.")
    with con:                              # всё или ничего: при ошибке период останется прежним
        ids = {n: waiter_id(con, n) for n in sorted({r["waiter"] for r in parsed["rows"]})}
        con.execute("DELETE FROM sales WHERE date BETWEEN ? AND ?", (parsed["date_from"], parsed["date_to"]))
        con.executemany("INSERT INTO sales VALUES (?,?,?,?,?,?,?,?,?)",
                        [(r["date"], r["time"], ids[r["waiter"]], r["check_no"], r["guests"], r["item"],
                          r["category"], r["qty"], r["amount"]) for r in parsed["rows"]])
    return len(parsed["rows"])


def load_schedule(con, path) -> int:
    """Расписание: дата и сотрудник, одна строка — одна смена."""
    with open(path, encoding="utf-8-sig", newline="") as f:
        rows = [(to_date(r["Дата"]), waiter_id(con, r["Официант"])) for r in csv.DictReader(f, delimiter=";")]
    with con:
        con.executemany("INSERT OR IGNORE INTO shifts VALUES (?,?)", rows)
    return len(rows)
