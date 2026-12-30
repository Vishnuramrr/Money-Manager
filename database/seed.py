"""Starter rows for the first local profile."""

from datetime import datetime
from unicodedata import normalize
from zoneinfo import ZoneInfo

from .validation import required_text

STARTER_CATEGORIES = {
    "income": ("Salary", "Freelance", "Business", "Interest", "Gifts received", "Other income"),
    "expense": ("Groceries", "Dining", "Transport", "Housing", "Utilities", "Shopping",
                "Healthcare", "Education", "Entertainment", "Other expense"),
}


def name_key(name):
    return normalize("NFKC", required_text(name)).casefold()


def seed_default_profile(connection):
    """Run once inside the same transaction as the initial schema migration."""
    profile = connection.execute(
        "INSERT INTO users (display_name) VALUES (?) RETURNING id, time_zone",
        ("My Finance",),
    ).fetchone()
    user_id = profile["id"]
    opening_date = datetime.now(ZoneInfo(profile["time_zone"])).date().isoformat()
    connection.executemany(
        """INSERT INTO accounts (user_id, name, name_key, kind, opening_date)
           VALUES (?, ?, ?, ?, ?)""",
        ((user_id, name, name_key(name), kind, opening_date)
         for name, kind in (("Cash", "cash"), ("Bank", "bank"))),
    )
    connection.executemany(
        "INSERT INTO categories (user_id, name, name_key, kind) VALUES (?, ?, ?, ?)",
        ((user_id, name, name_key(name), kind)
         for kind, names in STARTER_CATEGORIES.items() for name in names),
    )
    return user_id
