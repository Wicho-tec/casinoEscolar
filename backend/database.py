"""Capa de persistencia SQLite con transacciones atómicas BEGIN IMMEDIATE."""

from __future__ import annotations

import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterator


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def utc_today_prefix() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def get_connection(db_path: str) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path, timeout=10.0, isolation_level=None, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 5000;")
    return conn


@contextmanager
def atomic_transaction(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    """Ejecuta una transacción atómica serializada en SQLite para evitar condiciones de carrera."""
    conn.execute("BEGIN IMMEDIATE;")
    try:
        yield conn
        if conn.in_transaction:
            conn.execute("COMMIT;")
    except Exception:
        if conn.in_transaction:
            conn.execute("ROLLBACK;")
        raise


def init_db(db_path: str) -> None:
    if db_path and db_path != ":memory:":
        Path(db_path).expanduser().resolve().parent.mkdir(parents=True, exist_ok=True)
    conn = get_connection(db_path)
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                username TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                fichas INTEGER NOT NULL DEFAULT 0,
                ultimo_bono_gratis TEXT,
                session_version INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS movimientos_fichas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id),
                tipo TEXT NOT NULL,
                delta INTEGER NOT NULL,
                saldo_despues INTEGER NOT NULL,
                referencia TEXT,
                detalle TEXT,
                created_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_movimientos_user
                ON movimientos_fichas(user_id, id DESC);

            CREATE TABLE IF NOT EXISTS compras (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                pesos INTEGER NOT NULL CHECK (pesos > 0),
                fichas INTEGER NOT NULL CHECK (fichas > 0),
                estado TEXT NOT NULL CHECK (
                    estado IN ('pendiente', 'acreditada', 'rechazada', 'devuelta')
                ),
                mp_preference_id TEXT,
                mp_payment_id TEXT UNIQUE,
                checkout_url TEXT,
                modo TEXT NOT NULL CHECK (modo IN ('prueba', 'real')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                accredited_at TEXT,
                refunded_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_compras_user_created
                ON compras(user_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS blackjack_hands (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                bet INTEGER NOT NULL CHECK (bet > 0),
                deck_json TEXT NOT NULL,
                player_cards_json TEXT NOT NULL,
                dealer_cards_json TEXT NOT NULL,
                status TEXT NOT NULL,
                doubled INTEGER NOT NULL DEFAULT 0,
                payout INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_bj_user_status
                ON blackjack_hands(user_id, status);

            CREATE TABLE IF NOT EXISTS sports_bets (
                id TEXT PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                tipo TEXT NOT NULL CHECK (tipo IN ('sencilla', 'parlay')),
                apuesta INTEGER NOT NULL CHECK (apuesta > 0),
                momio_total REAL NOT NULL,
                retorno_potencial INTEGER NOT NULL,
                selecciones_json TEXT NOT NULL,
                resultados_json TEXT,
                estado TEXT NOT NULL CHECK (estado IN ('pendiente', 'ganada', 'perdida')),
                premio INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                settled_at TEXT
            );

            CREATE INDEX IF NOT EXISTS idx_sports_user_created
                ON sports_bets(user_id, created_at DESC);
            """
        )
        # SEC-03: migración para bases creadas antes de existir la revocación de sesiones.
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(users)")}
        if "session_version" not in cols:
            conn.execute("ALTER TABLE users ADD COLUMN session_version INTEGER NOT NULL DEFAULT 0")
    finally:
        conn.close()
