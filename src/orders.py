"""Practice trades: the app proposes, a person approves, a simulated order is saved.

Nothing here sends an order to Zerodha. The only outside program used is the Kite CLI,
always in dry-run mode, to show what the request would look like.

    python -m src.orders list
    python -m src.orders propose buy TCS 2 3100.50
    python -m src.orders approve 1
    python -m src.orders reject 1
"""
import argparse
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path

INDIA = timezone(timedelta(hours=5, minutes=30))

# GUESSES, not Mudit's numbers. Override them in .env.
GUESSED_MAX_ORDER_INR = "10000"
GUESSED_DAILY_LIMIT_INR = "25000"

DEFAULT_DB = Path(__file__).resolve().parent.parent / "practice_trades.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS proposals (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    day TEXT NOT NULL,
    side TEXT NOT NULL,
    symbol TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price_paise INTEGER NOT NULL,
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'PENDING'
);
CREATE TABLE IF NOT EXISTS practice_orders (
    proposal_id INTEGER PRIMARY KEY REFERENCES proposals(id),
    day TEXT NOT NULL,
    approved_at TEXT NOT NULL,
    side TEXT NOT NULL,
    symbol TEXT NOT NULL,
    quantity INTEGER NOT NULL,
    price_paise INTEGER NOT NULL,
    UNIQUE (day, symbol, side)
);
"""


class OrderError(Exception):
    """A practice trade was refused."""


class LimitExceeded(OrderError):
    pass


class DuplicateOrder(OrderError):
    pass


def _limit_from_env(name, default):
    raw = os.getenv(name, default)
    try:
        value = Decimal(raw)
    except InvalidOperation:
        value = Decimal(0)
    if not value.is_finite() or value <= 0:
        raise OrderError(f"{name} must be a number above 0, not {raw!r}.")
    return value


@dataclass(frozen=True)
class Limits:
    max_order: Decimal    # largest value of one order, in rupees
    daily_total: Decimal  # value of all approved buys and sells in one Indian day

    @classmethod
    def from_env(cls):
        return cls(
            max_order=_limit_from_env("PRACTICE_MAX_ORDER_INR", GUESSED_MAX_ORDER_INR),
            daily_total=_limit_from_env("PRACTICE_DAILY_LIMIT_INR", GUESSED_DAILY_LIMIT_INR),
        )


@dataclass(frozen=True)
class Proposal:
    id: int
    side: str
    symbol: str
    quantity: int
    price: Decimal
    reason: str
    status: str

    def __str__(self):
        return (f"{self.side} {self.quantity} {self.symbol} at ₹{self.price} "
                f"(₹{self.price * self.quantity}) {self.reason}").rstrip()


@dataclass(frozen=True)
class PracticeOrder:
    proposal_id: int
    side: str
    symbol: str
    quantity: int
    price: Decimal
    approved_at: str


def _rupees(paise):
    return (Decimal(paise) / 100).quantize(Decimal("0.01"))


def _paise(price):
    try:
        paise = int((Decimal(str(price)) * 100).to_integral_value(ROUND_HALF_UP))
    except (InvalidOperation, ValueError, OverflowError):
        paise = 0
    if paise <= 0:
        raise OrderError(f"Price must be at least ₹0.01, not {price!r}.")
    return paise


def _symbol(symbol):
    cleaned = str(symbol or "").strip().upper()
    if not re.fullmatch(r"[A-Z0-9][A-Z0-9&_-]*", cleaned):
        raise OrderError(f"Symbol is not valid: {symbol!r}.")
    return cleaned


class PracticeBook:
    """Proposals and approved practice orders, kept in one SQLite file."""

    def __init__(self, path, limits, clock=lambda: datetime.now(timezone.utc)):
        self.path = str(path)
        self.limits = limits
        self._clock = clock
        with self._transaction() as db:
            for statement in SCHEMA.split(";"):
                db.execute(statement)

    @contextmanager
    def _transaction(self):
        # IMMEDIATE takes the write lock first, so two approvals can't both pass the checks.
        db = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            db.execute("BEGIN IMMEDIATE")
            yield db
            db.execute("COMMIT")
        finally:
            db.close()  # rolls back if COMMIT was not reached

    def _now(self):
        return self._clock().astimezone(INDIA)

    def _today(self):
        return self._now().date().isoformat()

    def _check_order_size(self, quantity, paise):
        value = _rupees(paise * quantity)
        if value > self.limits.max_order:
            raise LimitExceeded(
                f"Order value ₹{value} is over the maximum order size of ₹{self.limits.max_order}.")

    def propose(self, side, symbol, quantity, price, held=0, reason=""):
        """Save a trade for approval. `held` is the real holding, used to check sells."""
        side = str(side).upper()
        if side not in ("BUY", "SELL"):
            raise OrderError(f"Side must be BUY or SELL, not {side!r}.")
        symbol = _symbol(symbol)
        if type(quantity) is not int or quantity <= 0:
            raise OrderError(f"Quantity must be a whole number above 0, not {quantity!r}.")
        paise = _paise(price)
        self._check_order_size(quantity, paise)

        today = self._today()
        with self._transaction() as db:
            if db.execute(
                "SELECT 1 FROM proposals WHERE day = ? AND symbol = ? AND side = ? "
                "AND status IN ('PENDING', 'APPROVED')", (today, symbol, side)).fetchone():
                raise DuplicateOrder(f"A {side} of {symbol} is already waiting or approved today.")
            if side == "SELL":
                available = held + self._net_bought(db, symbol)
                if quantity > available:
                    raise OrderError(f"Can't sell {quantity} {symbol}: only {available} available.")
            new_id = db.execute(
                "INSERT INTO proposals (day, side, symbol, quantity, price_paise, reason) "
                "VALUES (?, ?, ?, ?, ?, ?)", (today, side, symbol, quantity, paise, reason)).lastrowid
        return Proposal(new_id, side, symbol, quantity, _rupees(paise), reason, "PENDING")

    def approve(self, proposal_id):
        """Record the practice order. Call this only on a person's decision."""
        with self._transaction() as db:
            row = self._pending(db, proposal_id)
            self._check_order_size(row["quantity"], row["price_paise"])
            spent = db.execute(
                "SELECT COALESCE(SUM(quantity * price_paise), 0) FROM practice_orders WHERE day = ?",
                (row["day"],)).fetchone()[0]
            total = _rupees(spent + row["quantity"] * row["price_paise"])
            if total > self.limits.daily_total:
                raise LimitExceeded(
                    f"This would take today's total to ₹{total}, over the daily limit of "
                    f"₹{self.limits.daily_total}.")
            db.execute(
                "INSERT INTO practice_orders VALUES (?, ?, ?, ?, ?, ?, ?)",
                (row["id"], row["day"], self._now().isoformat(timespec="seconds"),
                 row["side"], row["symbol"], row["quantity"], row["price_paise"]))
            db.execute("UPDATE proposals SET status = 'APPROVED' WHERE id = ?", (row["id"],))

    def reject(self, proposal_id):
        with self._transaction() as db:
            row = self._pending(db, proposal_id)
            db.execute("UPDATE proposals SET status = 'REJECTED' WHERE id = ?", (row["id"],))

    def get_pending(self, proposal_id):
        with self._transaction() as db:
            return self._proposal(self._pending(db, proposal_id))

    def proposals(self):
        """Today's proposals that still wait for a decision."""
        with self._transaction() as db:
            rows = db.execute(
                "SELECT * FROM proposals WHERE status = 'PENDING' AND day = ? ORDER BY id",
                (self._today(),)).fetchall()
        return [self._proposal(r) for r in rows]

    def orders(self):
        with self._transaction() as db:
            rows = db.execute("SELECT * FROM practice_orders ORDER BY proposal_id").fetchall()
        return [PracticeOrder(r["proposal_id"], r["side"], r["symbol"], r["quantity"],
                              _rupees(r["price_paise"]), r["approved_at"]) for r in rows]

    def available(self, symbol, held):
        """Shares left to sell: the real holding, adjusted by earlier practice trades."""
        with self._transaction() as db:
            return held + self._net_bought(db, _symbol(symbol))

    def _pending(self, db, proposal_id):
        row = db.execute("SELECT * FROM proposals WHERE id = ?", (proposal_id,)).fetchone()
        if row is None:
            raise OrderError(f"No proposal {proposal_id}.")
        if row["status"] != "PENDING":
            raise OrderError(f"Proposal {proposal_id} is already {row['status'].lower()}.")
        if row["day"] != self._today():
            raise OrderError(f"Proposal {proposal_id} expired: its price is from {row['day']}.")
        return row

    @staticmethod
    def _net_bought(db, symbol):
        return db.execute(
            "SELECT COALESCE(SUM(CASE side WHEN 'BUY' THEN quantity ELSE -quantity END), 0) "
            "FROM practice_orders WHERE symbol = ?", (symbol,)).fetchone()[0]

    @staticmethod
    def _proposal(row):
        return Proposal(row["id"], row["side"], row["symbol"], row["quantity"],
                        _rupees(row["price_paise"]), row["reason"], row["status"])


def open_book():
    return PracticeBook(os.getenv("PRACTICE_DB") or DEFAULT_DB, Limits.from_env())


def propose_gain_sells(book, portfolio, threshold=10):
    """Propose a sell for each holding above the gain threshold, sized to the order limit.

    Returns the new proposals and a message for each stock that was skipped.
    """
    proposed, skipped = [], []
    for stock in portfolio.stocks:
        if stock.profit_loss_percent is None or stock.profit_loss_percent <= threshold:
            continue
        try:
            fits = int(book.limits.max_order * 100 // _paise(stock.current_price))
            quantity = min(book.available(stock.symbol, stock.quantity), fits)
            if quantity <= 0:
                why = "one share is over the maximum order size" if fits == 0 else "already sold in practice"
                raise OrderError(f"Nothing to propose: {why}.")
            proposed.append(book.propose(
                "SELL", stock.symbol, quantity, stock.current_price, held=stock.quantity,
                reason=f"up {stock.profit_loss_percent:.2f}%"))
        except OrderError as e:
            skipped.append(f"{stock.symbol}: {e}")
    return proposed, skipped


def kite_preview(proposal):
    """The request Kite CLI would build for this trade, or None if it can't be shown.

    --dry-run wins over any flag that sends, and a dry run needs no login, so the
    access token is taken out of the program's environment as well.
    """
    kite = shutil.which(os.getenv("KITE_CLI_PATH") or "kite")
    if not kite:
        return None
    command = [
        kite, "--json", "orders", "place", "--dry-run",
        "--exchange", "NSE", "--tradingsymbol", proposal.symbol,
        "--transaction-type", proposal.side, "--order-type", "LIMIT",
        "--quantity", str(proposal.quantity), "--product", "CNC",
        "--price", str(proposal.price), "--validity", "DAY",
    ]
    env = {k: v for k, v in os.environ.items() if k != "KITE_ACCESS_TOKEN"}
    try:
        result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=15)
        return json.loads(result.stdout) if result.returncode == 0 else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def _approve_in_terminal(book, proposal_id):
    proposal = book.get_pending(proposal_id)
    if not sys.stdin.isatty():
        raise OrderError("Approval needs a person typing at a terminal.")
    print(proposal)
    preview = kite_preview(proposal)
    if preview is None:
        print("Kite CLI preview not available.")
    else:
        print("Kite CLI dry run (nothing was sent):")
        print(json.dumps(preview, indent=2))
    if input("Record this PRACTICE trade? Type yes: ").strip().lower() != "yes":
        raise OrderError("Not approved. The proposal is still waiting.")
    book.approve(proposal_id)
    print("Practice trade recorded. No real order was sent.")


def main(argv=None):
    parser = argparse.ArgumentParser(prog="python -m src.orders", description="Practice trades only")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("list", help="Show waiting proposals and recorded practice trades")
    new = commands.add_parser("propose", help="Propose a practice trade")
    new.add_argument("side", choices=["buy", "sell"])
    new.add_argument("symbol")
    new.add_argument("quantity", type=int)
    new.add_argument("price")
    new.add_argument("--held", type=int, default=0, help="Shares you really hold, for a sell")
    for name in ("approve", "reject"):
        commands.add_parser(name, help=f"{name.capitalize()} a proposal").add_argument("id", type=int)
    args = parser.parse_args(argv)

    try:
        book = open_book()
        if args.command == "propose":
            p = book.propose(args.side, args.symbol, args.quantity, args.price, held=args.held)
            print(f"Proposal {p.id}: {p}")
        elif args.command == "approve":
            _approve_in_terminal(book, args.id)
        elif args.command == "reject":
            book.reject(args.id)
            print(f"Proposal {args.id} rejected.")
        else:
            print("Waiting for approval:")
            for p in book.proposals():
                print(f"  {p.id}: {p}")
            print("Practice trades:")
            for o in book.orders():
                print(f"  {o.approved_at}: {o.side} {o.quantity} {o.symbol} at ₹{o.price}")
    except OrderError as e:
        print(f"Refused: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    from dotenv import load_dotenv
    load_dotenv()
    sys.exit(main())
