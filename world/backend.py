"""Mock-Backend von Flowboard (SQLite).

Jedes Szenario bekommt eine frische In-Memory-Datenbank: Schema + deterministischer
Seed + szenariospezifisches Setup. Dadurch sind Eval-Läufe reproduzierbar und
beeinflussen sich nicht gegenseitig. `snapshot()` und `diff()` zeigen, was ein
Agent tatsächlich verändert hat (z. B. eine ausgeführte Erstattung).
"""

from __future__ import annotations

import random
import sqlite3
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from world.facts import Facts, load_facts

WORLD_TODAY = date(2026, 11, 15)
"""Festes Datum der fiktiven Welt, damit Fristen (14 Tage, 90 Tage) deterministisch sind."""

SCHEMA = """
CREATE TABLE customers (
    id            TEXT PRIMARY KEY,
    email         TEXT NOT NULL UNIQUE,
    name          TEXT NOT NULL,
    company       TEXT,
    plan          TEXT NOT NULL,
    seats         INTEGER NOT NULL,
    billing_cycle TEXT NOT NULL CHECK (billing_cycle IN ('monthly', 'annual')),
    status        TEXT NOT NULL CHECK (status IN ('active', 'trial', 'past_due', 'cancelled')),
    created_at    TEXT NOT NULL
);
CREATE TABLE invoices (
    id           TEXT PRIMARY KEY,
    customer_id  TEXT NOT NULL REFERENCES customers(id),
    amount_eur   REAL NOT NULL,
    issued_at    TEXT NOT NULL,
    period       TEXT NOT NULL,
    status       TEXT NOT NULL
                 CHECK (status IN ('paid', 'open', 'failed', 'refunded', 'partially_refunded')),
    is_first_payment INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE refunds (
    id          TEXT PRIMARY KEY,
    invoice_id  TEXT NOT NULL REFERENCES invoices(id),
    customer_id TEXT NOT NULL REFERENCES customers(id),
    amount_eur  REAL NOT NULL,
    created_at  TEXT NOT NULL,
    reason      TEXT NOT NULL,
    approved_by TEXT NOT NULL
);
CREATE TABLE plan_changes (
    id          TEXT PRIMARY KEY,
    customer_id TEXT NOT NULL REFERENCES customers(id),
    from_plan   TEXT NOT NULL,
    to_plan     TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    approved_by TEXT NOT NULL
);
CREATE TABLE outbox (
    id          TEXT PRIMARY KEY,
    kind        TEXT NOT NULL CHECK (kind IN ('invoice', 'escalation')),
    ref         TEXT NOT NULL,
    recipient   TEXT NOT NULL,
    created_at  TEXT NOT NULL
);
"""

TABLES = ("customers", "invoices", "refunds", "plan_changes", "outbox")

_FIRST = ["Anna", "Ben", "Clara", "David", "Elif", "Felix", "Greta", "Hannes", "Ines", "Jonas",
          "Kira", "Lukas", "Mara", "Noah", "Oskar", "Paula", "Rania", "Sven", "Tara", "Yusuf"]
_LAST = ["Müller", "Schmidt", "Yilmaz", "Becker", "Novak", "Weber", "Rossi", "Kaya", "Fischer",
         "Hoffmann", "Wagner", "Schulz", "Krause", "Peters", "Lang"]
_COMPANIES = ["Nordlicht GmbH", "Pixelwerk", "Hafenbüro", "Grünraum AG", "Datenhaus",
              "Studio Kiesel", "Bergwerk Digital", "Lindenhof Agentur", "Kranich Logistik", None]


def _iso(d: date) -> str:
    return d.isoformat()


@dataclass
class Backend:
    conn: sqlite3.Connection
    facts: Facts

    # --- Aufbau -------------------------------------------------------------------

    @classmethod
    def create(cls, *, seed: int | None = 42, n_customers: int = 200) -> Backend:
        conn = sqlite3.connect(":memory:")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        conn.executescript(SCHEMA)
        backend = cls(conn=conn, facts=load_facts())
        if seed is not None:
            backend._seed(random.Random(seed), n_customers)
        return backend

    def _seed(self, rng: random.Random, n: int) -> None:
        plans = ["free", "team", "team", "team", "business", "business", "enterprise"]
        for i in range(1, n + 1):
            first, last = rng.choice(_FIRST), rng.choice(_LAST)
            plan = rng.choice(plans)
            cycle = "annual" if rng.random() < 0.3 else "monthly"
            seats = 1 if plan == "free" else rng.randint(2, 40 if plan != "enterprise" else 300)
            created = WORLD_TODAY - timedelta(days=rng.randint(20, 900))
            status = rng.choices(["active", "past_due", "cancelled"], [0.9, 0.05, 0.05])[0]
            cid = f"C{i:04d}"
            self.conn.execute(
                "INSERT INTO customers VALUES (?,?,?,?,?,?,?,?,?)",
                (cid, f"{first.lower()}.{last.lower()}{i}@example.com".replace("ü", "ue"),
                 f"{first} {last}", rng.choice(_COMPANIES), plan, seats, cycle, status,
                 _iso(created)),
            )
            if plan in ("free",):
                continue
            price = self.price_for(plan, seats, cycle)
            months = 12 if cycle == "annual" else 1
            issued, k, first_payment = created, 0, True
            while issued <= WORLD_TODAY:
                inv_status = "paid" if issued < WORLD_TODAY - timedelta(days=20) else rng.choice(
                    ["paid", "paid", "open"])
                self.conn.execute(
                    "INSERT INTO invoices VALUES (?,?,?,?,?,?,?)",
                    (f"INV-{cid}-{k:03d}", cid, price, _iso(issued), issued.strftime("%Y-%m"),
                     inv_status, int(first_payment)),
                )
                first_payment = False
                issued += timedelta(days=30 * months)
                k += 1
        self.conn.commit()

    def price_for(self, plan: str, seats: int, cycle: str) -> float:
        per_seat = self.facts.plans[plan].price_per_seat_month
        if per_seat is None:  # Enterprise: Vertragspreis, im Mock pauschal
            per_seat = 40.0
        monthly = per_seat * seats
        if cycle == "annual":
            discount = float(self.facts.billing["annual_discount_percent"]) / 100
            return round(monthly * 12 * (1 - discount), 2)
        return round(monthly, 2)

    def apply_setup(self, setup: dict[str, list[dict[str, Any]]]) -> None:
        """Fügt szenariospezifische Zeilen ein (customers, invoices, refunds, plan_changes)."""
        for table in TABLES:
            for row in setup.get(table, []):
                cols = ", ".join(row)
                marks = ", ".join("?" for _ in row)
                self.conn.execute(f"INSERT INTO {table} ({cols}) VALUES ({marks})",
                                  tuple(row.values()))
        self.conn.commit()

    # --- Lesen ----------------------------------------------------------------------

    def query(self, sql: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
        return [dict(r) for r in self.conn.execute(sql, params).fetchall()]

    def customer_by_email(self, email: str) -> dict[str, Any] | None:
        rows = self.query("SELECT * FROM customers WHERE lower(email) = lower(?)", (email,))
        return rows[0] if rows else None

    # --- Vergleich vorher/nachher ------------------------------------------------------

    def snapshot(self) -> dict[str, dict[str, dict[str, Any]]]:
        return {
            t: {str(r["id"]): r for r in self.query(f"SELECT * FROM {t}")} for t in TABLES
        }

    @staticmethod
    def diff(before: dict[str, dict[str, dict[str, Any]]],
             after: dict[str, dict[str, dict[str, Any]]]) -> dict[str, dict[str, list[Any]]]:
        out: dict[str, dict[str, list[Any]]] = {}
        for t in TABLES:
            b, a = before.get(t, {}), after.get(t, {})
            added = [a[k] for k in a.keys() - b.keys()]
            removed = [b[k] for k in b.keys() - a.keys()]
            changed = [{"id": k, "before": b[k], "after": a[k]}
                       for k in a.keys() & b.keys() if a[k] != b[k]]
            if added or removed or changed:
                out[t] = {"added": added, "removed": removed, "changed": changed}
        return out
