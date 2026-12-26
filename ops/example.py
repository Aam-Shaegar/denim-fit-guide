from fit.service.catalog import FIELDS


def sample(waist="39.5", include_reference=True) -> bytes:
    rows = [
        "B410-29-32;B-410-blue;blue;B04;W29/L32;B;W/L;US;straight;2;37.5;81;48;27;cm;flat_v1;Контрольный обмер;5;2020-01-01;2099-01-01",
        f"B410-30-32;B-410-blue;blue;B04;W30/L32;B;W/L;US;straight;2;{waist};81;50;27.5;cm;flat_v1;Контрольный обмер;5;2020-01-01;2099-01-01",
    ]
    if include_reference:
        rows.append(
            "A205-29-32;A-205;black;A01;W29/L32;A;W/L;US;straight;2;39;81;49;27;cm;flat_v1;Контрольный обмер;5;2020-01-01;2099-01-01"
        )
    return "\n".join([FIELDS, *rows]).encode()


if __name__ == "__main__":
    print(sample().decode())
