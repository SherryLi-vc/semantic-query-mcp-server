import secrets
import sqlite3
from contextlib import contextmanager


class QuotaLedger:
    def __init__(self, db, tenant, window, cap):
        if not isinstance(db, sqlite3.Connection):
            raise ValueError("db must be a sqlite3 connection")
        if type(tenant) is not str or not tenant.strip():
            raise ValueError("tenant must be a nonblank string")
        if type(window) is not str or not window.strip():
            raise ValueError("window must be a nonblank string")
        if type(cap) is not int or not 0 <= cap <= 2**31 - 1:
            raise ValueError("cap must be an integer in the supported range")
        if db.in_transaction:
            raise ValueError("connection must be idle")
        self._db = db
        self._tenant = tenant
        self._window = window
        self._cap = cap
        with self._transaction():
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS sq_quota_scopes (
                       tenant TEXT NOT NULL,
                       window TEXT NOT NULL,
                       cap INTEGER NOT NULL CHECK (cap BETWEEN 0 AND 2147483647),
                       spent INTEGER NOT NULL DEFAULT 0 CHECK (spent >= 0),
                       PRIMARY KEY (tenant, window)
                   )"""
            )
            self._db.execute(
                """CREATE TABLE IF NOT EXISTS sq_quota_holds (
                       token TEXT PRIMARY KEY,
                       tenant TEXT NOT NULL,
                       window TEXT NOT NULL,
                       amount INTEGER NOT NULL CHECK (amount >= 0),
                       FOREIGN KEY (tenant, window)
                           REFERENCES sq_quota_scopes (tenant, window)
                   )"""
            )
            self._db.execute(
                """CREATE INDEX IF NOT EXISTS sq_quota_holds_scope
                   ON sq_quota_holds (tenant, window)"""
            )
            row = self._db.execute(
                "SELECT cap FROM sq_quota_scopes WHERE tenant = ? AND window = ?",
                (tenant, window),
            ).fetchone()
            if row is None:
                self._db.execute(
                    """INSERT INTO sq_quota_scopes (tenant, window, cap)
                       VALUES (?, ?, ?)""",
                    (tenant, window, cap),
                )
            elif row[0] != cap:
                raise ValueError("quota cap is already fixed")

    @contextmanager
    def _transaction(self):
        if self._db.in_transaction:
            raise ValueError("connection must be idle")
        self._db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self._db.commit()
        except BaseException:
            if self._db.in_transaction:
                self._db.rollback()
            raise

    def _totals(self):
        row = self._db.execute(
            """SELECT s.cap, s.spent,
                      COALESCE((
                          SELECT SUM(h.amount)
                          FROM sq_quota_holds AS h
                          WHERE h.tenant = s.tenant AND h.window = s.window
                      ), 0) AS reserved
               FROM sq_quota_scopes AS s
               WHERE s.tenant = ? AND s.window = ?""",
            (self._tenant, self._window),
        ).fetchone()
        if row is None:
            raise ValueError("quota scope is unavailable")
        cap, spent, reserved = row
        if any(type(value) is not int for value in row):
            raise ValueError("quota totals are invalid")
        if cap != self._cap:
            raise ValueError("quota cap has changed")
        if spent < 0 or reserved < 0 or spent + reserved > cap:
            raise ValueError("quota totals are invalid")
        return {
            "cap": cap,
            "spent": spent,
            "reserved": reserved,
            "available": cap - spent - reserved,
        }

    def snapshot(self):
        with self._transaction():
            return self._totals()

    def hold(self, n):
        if type(n) is not int or not 0 <= n <= self._cap:
            raise ValueError("hold amount is invalid")
        with self._transaction():
            if n > self._totals()["available"]:
                raise ValueError("quota is exhausted")
            for _ in range(3):
                token = secrets.token_urlsafe(32)
                try:
                    self._db.execute(
                        """INSERT INTO sq_quota_holds (token, tenant, window, amount)
                           VALUES (?, ?, ?, ?)""",
                        (token, self._tenant, self._window, n),
                    )
                    return token
                except sqlite3.IntegrityError:
                    if self._db.execute(
                        "SELECT 1 FROM sq_quota_holds WHERE token = ?", (token,)
                    ).fetchone() is None:
                        raise
            raise ValueError("reservation token could not be allocated")

    def settle(self, token, used):
        if type(token) is not str or not token:
            raise ValueError("reservation token is invalid")
        if type(used) is not int or used < 0:
            raise ValueError("used amount is invalid")
        with self._transaction():
            row = self._db.execute(
                """SELECT tenant, window, amount
                   FROM sq_quota_holds WHERE token = ?""",
                (token,),
            ).fetchone()
            if (
                row is None
                or row[0] != self._tenant
                or row[1] != self._window
            ):
                raise ValueError("reservation token is invalid")
            if used > row[2]:
                raise ValueError("used amount exceeds reservation")
            cursor = self._db.execute(
                """UPDATE sq_quota_scopes SET spent = spent + ?
                   WHERE tenant = ? AND window = ?""",
                (used, self._tenant, self._window),
            )
            if cursor.rowcount != 1:
                raise ValueError("quota scope is unavailable")
            self._db.execute(
                "DELETE FROM sq_quota_holds WHERE token = ?", (token,)
            )