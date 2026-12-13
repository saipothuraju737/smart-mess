from datetime import datetime

from .menu import DAYS

MEALS = ("breakfast", "lunch", "dinner")


class InvalidInput(ValueError):
    pass


def integer(data, key, low, high, default=None):
    value = data.get(key, default)
    if value in (None, ""):
        value = default
    try:
        number = int(str(value))
    except ValueError:
        raise InvalidInput(f"{key} must be a whole number") from None
    if not low <= number <= high:
        raise InvalidInput(f"{key} must be between {low} and {high}")
    return number


def date_and_meal(data):
    if not isinstance(data, dict):
        raise InvalidInput("Request body must be a JSON object")
    try:
        day = DAYS[datetime.strptime(str(data.get("date")), "%Y-%m-%d").weekday()]
    except ValueError:
        raise InvalidInput("date must be in YYYY-MM-DD format") from None
    if data.get("meal") not in MEALS:
        raise InvalidInput("meal must be breakfast, lunch or dinner")
    return data["date"], day, data["meal"]
