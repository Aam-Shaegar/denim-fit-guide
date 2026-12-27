import csv
import hashlib
import io
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from fit.domain.fit import SizeError, Variant
from fit.service.catalog import FIELDS, parse
from fit.service.ports import Problem

FIELDS_LIST = (*FIELDS.split(";"), "quantity")
OPTIONAL = {"stretch", "hip", "rise", "quantity"}
ALIASES = {
    "sku": ("артикул", "код варианта", "код товара"),
    "style_id": ("модель", "карточка", "артикул модели", "код модели", "style"),
    "color": ("цвет", "colour"),
    "batch": ("партия", "поставка"),
    "size": ("размер", "маркировка"),
    "brand": ("бренд", "марка"),
    "scale": ("шкала", "сетка"),
    "region": ("регион", "страна"),
    "cut": ("крой", "фасон", "fit"),
    "stretch": ("растяжимость", "стрейч"),
    "waist": ("пояс", "ширина пояса", "waist flat"),
    "inseam": ("длина", "внутренний шов", "шаговый шов"),
    "hip": ("бедра", "бёдра", "ширина бёдер", "hip flat"),
    "rise": ("высота", "высота посадки"),
    "unit": ("единица", "единицы", "ед изм"),
    "method": ("метод", "методика"),
    "source": ("источник", "источник обмера"),
    "tolerance_mm": ("допуск", "допуск мм", "погрешность мм"),
    "valid_from": ("дата начала", "начало", "действует с"),
    "valid_until": ("дата окончания", "окончание", "действует до"),
    "quantity": ("наличие", "количество", "остаток", "остатки", "qty", "stock"),
}


@dataclass
class Sheet:
    headers: list[str]
    rows: list[list[str]]
    encoding: str
    delimiter: str


@dataclass
class Submission:
    content: bytes
    variants: list[Variant]
    problems: list[Problem]
    quantities: dict[str, int]
    count: int

    @property
    def digest(self):
        return hashlib.sha256(self.content).hexdigest()


def read_sheet(content: bytes) -> Sheet:
    try:
        try:
            text = content.decode("utf-8-sig")
            encoding = "UTF-8"
        except UnicodeDecodeError:
            text = content.decode("cp1251")
            encoding = "Windows-1251"
        if not text.strip() or "\0" in text:
            raise SizeError("file")
        first = text.split("\n", 1)[0].rstrip("\r")
        if len(first) > 8192:
            raise SizeError("header")
        delimiter = max((";", ",", "\t"), key=first.count)
        reader = csv.reader(io.StringIO(text, newline=""), delimiter=delimiter, strict=True)
        headers = [x.strip() for x in next(reader)]
        if (
            not 2 <= len(headers) <= 80
            or any(not x or not x.isprintable() or len(x) > 100 for x in headers)
            or len({x.casefold() for x in headers}) != len(headers)
        ):
            raise SizeError("header")
        rows = []
        for row in reader:
            if len(rows) >= 20000:
                raise SizeError("row_limit")
            if len(row) > 80 or any(len(x) > 1024 for x in row):
                raise SizeError("columns")
            rows.append(row)
        if not rows:
            raise SizeError("empty")
        return Sheet(headers, rows, encoding, delimiter)
    except csv.Error, UnicodeError, StopIteration:
        raise SizeError("file") from None


def normalize(value: str) -> str:
    return re.sub(r"[\s_.-]+", " ", value.casefold()).strip()


def suggest(sheet: Sheet, saved: dict | None):
    if saved and set(saved.get("headers", [])) == set(sheet.headers):
        return saved["mapping"], True
    columns = {}
    for key in FIELDS_LIST:
        aliases = {normalize(x) for x in (key, *ALIASES[key])}
        matches = [column for column in sheet.headers if normalize(column) in aliases]
        if len(matches) == 1:
            columns[key] = matches[0]
    return {"columns": columns, "constants": {}}, False


def transform(shop: str, sheet: Sheet, mapping: dict) -> Submission:
    columns, values = mapping["columns"], mapping["constants"]
    targets = set(columns) | set(values)
    if (
        targets - set(FIELDS_LIST)
        or set(columns) & set(values)
        or set(columns.values()) - set(sheet.headers)
        or len(set(columns.values())) != len(columns)
        or set(FIELDS_LIST) - OPTIONAL - targets
        or set(values) & {"sku", "quantity", "waist", "inseam"}
        or any(len(x) > 100 or not x.isprintable() for x in values.values())
    ):
        raise SizeError("mapping")
    output = io.StringIO(newline="")
    writer = csv.writer(output, delimiter=";", lineterminator="\n")
    writer.writerow(FIELDS_LIST[:-1])
    indices = {k: sheet.headers.index(v) for k, v in columns.items()}
    problems = []
    quantities = {}
    day = datetime.now(UTC).date().isoformat()
    for line, row in enumerate(sheet.rows, 2):
        if len(row) != len(sheet.headers):
            problems.append(Problem(line, "", "columns"))
            continue
        record = values | {k: row[idx].strip() for k, idx in indices.items()}
        if any(len(x) > 100 or not x.isprintable() for x in record.values()):
            problems.append(Problem(line, "", "columns"))
            continue
        record["unit"] = {"см": "cm", "мм": "mm", "дюймы": "in", "дюйм": "in"}.get(
            record["unit"].casefold(), record["unit"].casefold()
        )
        record["cut"] = {
            "прямой": "straight",
            "широкий": "wide",
            "узкий": "slim",
            "зауженный": "tapered",
        }.get(record["cut"].casefold(), record["cut"].casefold())
        if value := record.get("quantity"):
            if not re.fullmatch(r"[0-9]{1,7}", value) or int(value) > 1_000_000:
                problems.append(Problem(line, "", "quantity"))
            else:
                quantities[record["sku"]] = int(value)
        if record["method"] != "flat_v1":
            problems.append(Problem(line, "", "method"))
        if record["unit"] not in ("cm", "mm", "in"):
            problems.append(Problem(line, "", "unit"))
        if any(
            not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", record[k])
            for k in ("valid_from", "valid_until")
        ):
            problems.append(Problem(line, "", "date"))
        elif not record["valid_from"] <= day < record["valid_until"]:
            problems.append(Problem(line, "", "inactive"))
        writer.writerow([record.get(key, "") for key in FIELDS_LIST[:-1]])
        if output.tell() > 5_000_000:
            raise SizeError("normalized_size")
    content = output.getvalue().rstrip("\n").encode()
    if len(content) > 5_000_000:
        raise SizeError("normalized_size")
    if problems:
        return Submission(content, [], problems, {}, len(sheet.rows))
    variants, errors = parse(shop, content)
    return Submission(content, variants, errors, quantities, len(sheet.rows))
