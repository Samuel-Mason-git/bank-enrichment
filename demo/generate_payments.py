"""Invented Monzo payments for the demo database. Pure: no database, no network.

Each payment comes back as a Monzo `transaction.created` payload, plus the parent and subcategory
it belongs to, so the seed can file it. Only the fields the app reads are filled in: amount in
pence (negative for money out), merchant or counterparty, description, created time, and the
merchant's address and online/ATM flags. Every name is made up.

Every subcategory in the default taxonomy (src/pipeline/database_functions.py) gets payments, and so
do the two generic loan subcategories. The six months end with the month of `today`, so the
dashboard's "this month" and budgets have something in them; nothing is dated after `until` (now, by
default), not even later the same day. The
same seed and month always give the same output.
"""
import random
from datetime import date, datetime, timedelta, timezone

MONTHS = 6
LONDON_HOUR = 12   # every payment lands at midday, which keeps the day clear of time zones
TRIP_MONTH = 3     # the fourth month: the week abroad
TRIP_DAY = 10      # the trip runs from the 10th for a week
VOLUME = 1.6       # scales how many variable payments there are: about 130 a month in all


def _at(day: datetime, hour: int = LONDON_HOUR) -> datetime:
    return day.replace(hour=hour, minute=0)


def _start(today: date) -> datetime:
    """The first day of the window: MONTHS months ending with today's."""
    month = today.month - (MONTHS - 1)
    year = today.year + (month - 1) // 12
    return datetime(year, (month - 1) % 12 + 1, 1, tzinfo=timezone.utc)


def _month(i: int, start: datetime) -> datetime:
    """The first day of the i-th month of the window."""
    year, month = start.year, start.month + i
    year += (month - 1) // 12
    month = (month - 1) % 12 + 1
    return datetime(year, month, 1, tzinfo=timezone.utc)


def _payload(rows: list, when: datetime, amount_pence: int, *, name: str, as_merchant: bool,
             city: str = "London", country: str = "GB", online: bool = False, atm: bool = False,
             description: str | None = None) -> None:
    stamp = _at(when).isoformat().replace("+00:00", "Z")
    data = {
        "id": f"tx_demo_{len(rows) + 1:05d}",
        "created": stamp,
        "amount": amount_pence,
        "currency": "GBP",
        "description": description or name.upper(),
        "notes": "",
        "settled": stamp,
        "merchant": None,
        "counterparty": None,
    }
    if as_merchant:
        data["merchant"] = {"name": name, "online": online, "atm": atm,
                            "address": {"city": city, "country": country}}
    else:
        data["counterparty"] = {"name": name}
    rows.append({"type": "transaction.created", "data": data})


def _names(suffix: str, count: int = 6) -> list[str]:
    """Invented payee names: a word part and a suffix, so there are plenty without real businesses."""
    prefixes = ["Blue", "Oak", "Harbour", "Maple", "Silver", "Northgate", "Riverside", "Park",
                "Hill", "Mill", "Station", "Cedar", "Lantern", "Bramble", "Quay", "Juniper"]
    return [f"{p} {suffix}" for p in prefixes[:count]]


# ── The taxonomy as payments: each row is (parent, subcategory, how it recurs, the payees, amounts) ──
#   monthly   : on a fixed day, the same amount every month. Amount in pounds, sign gives direction.
#   variable  : `per_month` payments on random days, amounts between lo and hi (pounds).
#   occasional: in the listed month numbers only (0 = the first), `per_month` payments, random amounts.

def _fixed(day, pounds, name, *, as_merchant=False, online=False, description=None):
    return {"kind": "monthly", "day": day, "pounds": pounds, "names": [name],
            "as_merchant": as_merchant, "online": online, "description": description}


def _var(per_month, lo, hi, names, *, as_merchant=True, online=False, description=None):
    return {"kind": "variable", "per_month": per_month, "lo": lo, "hi": hi, "names": names,
            "as_merchant": as_merchant, "online": online, "description": description}


def _occ(months, per_month, lo, hi, names, *, as_merchant=True, online=False, description=None):
    return {"kind": "occasional", "months": months, "per_month": per_month, "lo": lo, "hi": hi,
            "names": names, "as_merchant": as_merchant, "online": online, "description": description}


SPEND_AND_INCOME = {
    ("Bills & Utilities", "Council Tax"): _fixed(1, -160, "Northgate Borough Council", description="COUNCIL TAX"),
    ("Bills & Utilities", "Electricity"): _fixed(23, -68, "Brightwatt Energy", description="ENERGY"),
    ("Bills & Utilities", "Gas"): _fixed(23, -41, "Hearth Gas", description="GAS"),
    ("Bills & Utilities", "Insurance"): _fixed(21, -45, "Keystone Home Insurance", description="HOME INSURANCE"),
    ("Bills & Utilities", "Internet"): _fixed(27, -40, "Fibrelane", description="BROADBAND"),
    ("Bills & Utilities", "Mobile Phone"): _fixed(20, -15, "Pocket Mobile", description="MOBILE"),
    ("Bills & Utilities", "Rent"): _fixed(1, -950, "Juniper Lettings", description="RENT"),
    ("Bills & Utilities", "Water"): _fixed(24, -32, "Riverside Water", description="WATER"),

    ("Career & Learning", "Books"): _var(1, -8, -35, _names("Books", 4), online=True),
    ("Career & Learning", "Certifications"): _occ([1, 4], 1, -90, -180, ["Cedar Exam Board"]),
    ("Career & Learning", "Online Learning"): _fixed(14, -13, "Course Platform", as_merchant=True,
                                                     online=True, description="COURSE PLATFORM"),
    ("Career & Learning", "Professional Memberships"): _occ([2], 1, -120, -120, ["Society Membership"]),
    ("Career & Learning", "Software Tools"): _var(1, -9, -25, ["Dev Tools Co", "Notes App Co"], online=True),

    ("Entertainment", "Cinema"): _var(1, -9, -16, _names("Cinema", 3)),
    ("Entertainment", "Events"): _occ([0, 2, 5], 1, -25, -65, ["Arena Tickets", "Festival Box Office"]),
    ("Entertainment", "Hobbies"): _var(2, -12, -60, _names("Hobby Shop", 4)),
    ("Entertainment", "Streaming"): _fixed(12, -10.99, "Streambox", as_merchant=True, online=True,
                                           description="STREAMBOX"),
    ("Entertainment", "Video Games"): _var(1, -10, -55, ["Game Vault", "Pixel Shop"], online=True),

    ("Food & Drink", "Bars & Pubs"): _var(2, -12, -48, _names("Arms", 5)),
    ("Food & Drink", "Coffee Shops"): _var(5, -2.50, -4.80, ["Morning Brew Co", "Bean Cafe"] + _names("Coffee", 3)),
    ("Food & Drink", "Groceries"): _var(6, -15, -95, ["Corner Grocer", "Fresh Market", "Value Store"] +
                                       _names("Grocers", 3)),
    ("Food & Drink", "Lunches Out"): _var(4, -7, -16, _names("Kitchen", 5)),
    ("Food & Drink", "Restaurants"): _var(2, -28, -78, _names("Dining", 5)),
    ("Food & Drink", "Snacks"): _var(3, -1.50, -4.50, _names("Snacks", 3)),
    ("Food & Drink", "Soft Drinks"): _var(2, -1.20, -3.00, _names("Drinks", 3)),
    ("Food & Drink", "Takeaway"): _var(2, -15, -45, ["Quick Eats App", "Doorstep Kitchen", "Supper Dash"],
                                       online=True),

    ("Health", "Dental"): _occ([1, 4], 1, -60, -140, ["Maple Dental Practice"]),
    ("Health", "GP / Medical"): _occ([0, 3], 1, -25, -40, ["Park Lane Surgery"]),
    ("Health", "Optical & Vision Care"): _occ([2], 1, -45, -120, ["Clearview Opticians"]),
    ("Health", "Pharmacy & Medication"): _var(2, -4, -26, _names("Pharmacy", 4) + ["Health Corner"]),

    ("Holidays", "Accommodation"): _occ([TRIP_MONTH], 2, -80, -180, ["Hostel Desk", "Stay Madrid"]),
    ("Holidays", "Car Rental"): _occ([TRIP_MONTH], 1, -120, -190, ["Sunroad Car Hire"]),
    ("Holidays", "Holiday Drinks"): _occ([TRIP_MONTH], 3, -4, -12, ["Tapas Hall", "Rooftop Bar"]),
    ("Holidays", "Holiday Food"): _occ([TRIP_MONTH], 4, -8, -26, ["Tapas Hall", "Market Stall"]),
    ("Holidays", "Holiday Shopping"): _occ([TRIP_MONTH], 2, -10, -45, ["Souvenir Stand", "Old Town Gifts"]),
    ("Holidays", "Local Transport"): _occ([TRIP_MONTH], 3, -2, -20, ["Metro Madrid", "Harbour Ferry"]),

    ("Income", "Dividends"): _occ([1, 3, 5], 1, 40, 130, ["Index Fund Payout"], as_merchant=False),
    ("Income", "Gifts Received"): _occ([0, 4], 1, 50, 150, ["Gift Transfer"], as_merchant=False),
    ("Income", "Interest"): _fixed(2, 4.12, "Savings Interest", description="INTEREST"),
    ("Income", "Other Income"): _occ([1, 3], 1, 200, 450, ["Freelance Client Ltd"], as_merchant=False),
    ("Income", "Property Income"): _fixed(3, 450, "Lodger Rent", description="LODGER RENT"),
    ("Income", "Refunds"): _var(2, 10, 40, ["Online Goods Shop", "Gadget House", "Book Depot"],
                                as_merchant=True, online=True, description="REFUND"),
    ("Income", "Salary"): _fixed(25, 3600, "Lanternworks Ltd", description="SALARY"),

    ("Investments", "Cash ISA Contributions"): _fixed(8, -100, "Harbour Cash ISA", description="CASH ISA"),
    ("Investments", "Crypto Purchases"): _occ([1, 4], 1, -30, -120, ["Coinquay"], online=True),
    ("Investments", "General Investment Account Contributions"): _fixed(9, -150, "Oakfield Invest",
                                                                        description="GIA"),
    ("Investments", "Pension Contributions"): _fixed(28, -200, "Bramble Pensions", description="PENSION"),
    ("Investments", "Savings Deposits"): _fixed(28, -500, "Savings Pot", description="TO SAVINGS POT"),
    ("Investments", "Stocks & Shares ISA Contributions"): _fixed(9, -200, "Oakfield S&S ISA",
                                                                 description="S&S ISA"),

    ("Personal Care & Consumables", "Haircuts"): _occ([0, 2, 4], 1, -18, -35, ["Mill Street Barbers"]),
    ("Personal Care & Consumables", "Personal Care & Hygiene"): _var(1, -6, -22, _names("Care", 4)),
    ("Personal Care & Consumables", "Tobacco & Nicotine"): _occ([0, 1, 2, 3, 4, 5], 1, -6, -12,
                                                              ["Corner Newsagent"]),
    ("Personal Care & Consumables", "Toiletries"): _var(1, -5, -16, _names("Bathroom", 4)),

    ("Shopping", "Clothing"): _var(1, -20, -90, _names("Outfitters", 4), online=False),
    ("Shopping", "Electronics"): _occ([1, 4], 1, -60, -220, ["Electronics Hub"]),
    ("Shopping", "General Retail"): _var(2, -8, -40, _names("Stores", 4)),
    ("Shopping", "Gifts"): _occ([0, 2, 4, 5], 1, -15, -60, ["Quayside Gifts"]),
    ("Shopping", "Home Goods"): _var(1, -12, -60, _names("Home", 4)),
    ("Shopping", "Stationery & Office"): _occ([1, 3], 1, -6, -25, ["Paper Works"]),
    ("Shopping", "Technology"): _occ([2, 5], 1, -25, -90, ["Gadget House"], online=True),

    ("Subscriptions & Software", "AI Tools"): _fixed(5, -18, "Assistant Tools Co", online=True,
                                                     as_merchant=True, description="AI TOOLS"),
    ("Subscriptions & Software", "Cloud Storage"): _fixed(22, -2.99, "Cloudstore", online=True,
                                                          as_merchant=True, description="CLOUDSTORE"),
    ("Subscriptions & Software", "News & Publications"): _fixed(4, -4.50, "News Digest", online=True,
                                                               as_merchant=True, description="NEWS DIGEST"),
    ("Subscriptions & Software", "Streaming"): _fixed(16, -7.99, "Melody Stream", online=True,
                                                      as_merchant=True, description="MELODY STREAM"),

    ("Transfers", "Inbound Transfer"): _var(2, 30, 120, ["Peer Transfer"], as_merchant=False,
                                            description="TRANSFER IN"),
    ("Transfers", "Outbound Transfer"): _var(2, -40, -120, ["Peer Transfer"], as_merchant=False,
                                             description="TRANSFER OUT"),

    ("Transport", "Car Insurance"): _occ([1, 4], 1, -210, -260, ["Steadfast Car Cover"]),
    ("Transport", "Car Maintenance"): _occ([0, 3], 1, -60, -220, ["Station Road Garage"]),
    ("Transport", "Fuel"): _var(3, -40, -75, _names("Fuel", 4)),
    ("Transport", "Parking"): _var(1, -2, -12, ["Town Centre Parking"]),
    ("Transport", "Public Transport"): _var(4, -2, -14, ["City Metro", "Bus Pass Top-up", "Rail Ticket Office"]),
    ("Transport", "Taxi & Rideshare"): _var(2, -6, -24, ["Cab Rides", "Hailo Rides"], online=True),
    ("Transport", "Vehicle Tax"): _occ([2], 1, -180, -180, ["Vehicle Tax Office"]),

    # The two generic loan subcategories (see docs; not in the code default taxonomy)
    ("Loans", "Loans Received"): _occ([1], 1, 1500, 1500, ["Loan Provider"], as_merchant=False,
                                      description="LOAN IN"),
    ("Loans", "Loan Repayments"): _fixed(18, -100, "Loan Provider", description="LOAN REPAYMENT"),
}


def _emit(rows: list, labels: list, when: datetime, spec: dict, name: str, pounds: float,
          parent: str, sub: str, description: str | None) -> None:
    abroad = parent == "Holidays"   # the trip: Madrid, not London
    _payload(rows, when, round(pounds * 100), name=name, as_merchant=spec["as_merchant"],
             city="Madrid" if abroad else "London", country="ES" if abroad else "GB",
             online=spec.get("online", False), description=description)
    labels.append((parent, sub))


# Monzo's own category for each, and a merchant's emoji, as its payloads carry them: by subcategory, else parent.
MONZO = {
    "Bills & Utilities": ("bills", "🧾"), "Career & Learning": ("expenses", "📚"), "Entertainment": ("entertainment", "🎟"),
    "Food & Drink": ("eating_out", "🍽"), "Health": ("personal_care", "💊"), "Holidays": ("holidays", "✈️"),
    "Income": ("income", "💰"), "Investments": ("savings", "📈"), "Loans": ("finances", "🏦"),
    "Personal Care & Consumables": ("personal_care", "🧴"), "Shopping": ("shopping", "🛍"),
    "Subscriptions & Software": ("bills", "💻"), "Transfers": ("transfers", "💸"), "Transport": ("transport", "🚆"),
    "Groceries": ("groceries", "🛒"), "Coffee Shops": ("eating_out", "☕"), "Bars & Pubs": ("eating_out", "🍺"),
    "Takeaway": ("eating_out", "🥡"), "Fuel": ("transport", "⛽"), "Taxi & Rideshare": ("transport", "🚕"),
    "Cinema": ("entertainment", "🎬"), "Gifts": ("gifts", "🎁"), "Clothing": ("shopping", "👕"),
}


def _monzo_fields(data: dict, parent: str, sub: str) -> None:
    category, emoji = MONZO.get(sub) or MONZO.get(parent, ("general", "💳"))
    data["category"] = category
    if data["merchant"]:
        data["merchant"].update(category=category, emoji=emoji)


def _created(row: dict) -> datetime:
    return datetime.fromisoformat(row["data"]["created"].replace("Z", "+00:00"))


def build_payments(seed: int = 42, today: date | None = None, until: datetime | None = None) -> list[dict]:
    """Six months of invented payments up to `until` (default: the end of `today`, or now when neither is
    given), oldest first. Each item is {"payload", "parent", "subcategory"}."""
    if until is None:
        until = datetime.now(timezone.utc) if today is None else \
            datetime(today.year, today.month, today.day, tzinfo=timezone.utc) + timedelta(days=1, microseconds=-1)
    today = today or until.date()
    start = _start(today)
    rng = random.Random(seed)
    rows: list[dict] = []
    labels: list[tuple[str, str]] = []

    for i in range(MONTHS):
        m = _month(i, start)
        for (parent, sub), spec in SPEND_AND_INCOME.items():
            desc = spec.get("description")
            if spec["kind"] == "monthly":
                _emit(rows, labels, m.replace(day=spec["day"]), spec, spec["names"][0],
                      spec["pounds"], parent, sub, desc)
            elif spec["kind"] == "variable" or (spec["kind"] == "occasional" and i in spec["months"]):
                count = round(spec["per_month"] * VOLUME) if spec["kind"] == "variable" else spec["per_month"]
                for _ in range(count):
                    if parent == "Holidays":
                        day = m.replace(day=TRIP_DAY) + timedelta(days=rng.randint(0, 6)) if i == TRIP_MONTH else None
                        if day is None:
                            continue
                    else:
                        day = m.replace(day=1) + timedelta(days=rng.randint(0, 27))
                    amount = rng.uniform(spec["lo"], spec["hi"])
                    _emit(rows, labels, day, spec, rng.choice(spec["names"]), amount, parent, sub, desc)

    # Two card payments abroad outside the week away, filed as everyday food rather than holiday spending:
    _payload(rows, _month(1, start).replace(day=14), round(-36.00 * 100), name="Lisbon Bakery", as_merchant=True,
             city="Lisbon", country="PT", description="LISBON BAKERY")
    labels.append(("Food & Drink", "Restaurants"))
    _payload(rows, _month(4, start).replace(day=21), round(-54.00 * 100), name="Dublin Pub Lunch", as_merchant=True,
             city="Dublin", country="IE", description="DUBLIN PUB LUNCH")
    labels.append(("Food & Drink", "Lunches Out"))

    # Oldest first, with labels kept in step with the payloads, and nothing after `until`
    order = sorted((k for k in range(len(rows)) if _created(rows[k]) <= until),
                   key=lambda k: rows[k]["data"]["created"])
    out = []
    for k in order:
        rows[k]["data"]["id"] = f"tx_demo_{len(out) + 1:05d}"
        parent, sub = labels[k]
        _monzo_fields(rows[k]["data"], parent, sub)
        out.append({"payload": rows[k], "parent": parent, "subcategory": sub})
    return out
