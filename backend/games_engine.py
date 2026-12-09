"""Motor de juegos 100% en el servidor con RNG criptográfico (secrets.SystemRandom).
El navegador jamás envía saldos, cartas, giros ni resultados de partidos.
"""

from __future__ import annotations

import math
import secrets
from typing import Any

_rng = secrets.SystemRandom()

# ============================================================================
# 1. BLACKJACK ORIGINALS (Estilo Stake Originals - 6 mazos, Blackjack 3:2, S17)
# ============================================================================

SUITS = ["♠", "♥", "♦", "♣"]
RANKS = ["A", "2", "3", "4", "5", "6", "7", "8", "9", "10", "J", "Q", "K"]


def create_shuffled_shoe(num_decks: int = 4) -> list[dict[str, str]]:
    shoe = [{"rank": r, "suit": s} for _ in range(num_decks) for s in SUITS for r in RANKS]
    _rng.shuffle(shoe)
    return shoe


def blackjack_hand_value(cards: list[dict[str, Any]]) -> tuple[int, bool]:
    """Devuelve (mejor_puntaje, es_mano_suave)."""
    total = 0
    aces = 0
    for c in cards:
        r = c.get("rank")
        if r == "?":
            continue
        if r == "A":
            aces += 1
            total += 11
        elif r in ("K", "Q", "J", "10"):
            total += 10
        else:
            total += int(r)

    while total > 21 and aces > 0:
        total -= 10
        aces -= 1

    is_soft = aces > 0 and total <= 21
    return total, is_soft


def is_natural_blackjack(cards: list[dict[str, Any]]) -> bool:
    if len(cards) != 2:
        return False
    val, _ = blackjack_hand_value(cards)
    return val == 21


def play_dealer_turn(
    dealer_cards: list[dict[str, str]], deck: list[dict[str, str]]
) -> list[dict[str, str]]:
    """El crupier pide carta hasta 16 y se planta en cualquier 17 (S17)."""
    while True:
        val, _ = blackjack_hand_value(dealer_cards)
        if val < 17:
            dealer_cards.append(deck.pop())
        else:
            break
    return dealer_cards


def evaluate_blackjack_showdown(
    player_cards: list[dict[str, str]],
    dealer_cards: list[dict[str, str]],
    total_bet: int,
) -> tuple[str, int]:
    """Devuelve (status, payout_total_incluyendo_apuesta)."""
    p_val, _ = blackjack_hand_value(player_cards)
    d_val, _ = blackjack_hand_value(dealer_cards)

    if p_val > 21:
        return "player_bust", 0
    if d_val > 21:
        return "dealer_bust", total_bet * 2
    if p_val > d_val:
        return "player_win", total_bet * 2
    if p_val < d_val:
        return "dealer_win", 0
    return "push", total_bet


def serialize_blackjack_hand(row: dict[str, Any], player_cards: list, dealer_cards: list) -> dict[str, Any]:
    status = row["status"]
    p_val, p_soft = blackjack_hand_value(player_cards)

    if status == "playing":
        visible_dealer = [
            dealer_cards[0],
            {"rank": "?", "suit": "?", "hidden": True},
        ]
        d_val, d_soft = blackjack_hand_value([dealer_cards[0]])
    else:
        visible_dealer = dealer_cards
        d_val, d_soft = blackjack_hand_value(dealer_cards)

    bet = int(row["bet"])
    doubled = bool(row["doubled"])
    effective_bet = bet * 2 if doubled else bet

    return {
        "hand_id": row["id"],
        "status": status,
        "bet": bet,
        "effective_bet": effective_bet,
        "doubled": doubled,
        "payout": int(row["payout"]),
        "net_profit": int(row["payout"]) - effective_bet if status != "playing" else 0,
        "player_cards": player_cards,
        "player_score": p_val,
        "player_soft": p_soft,
        "dealer_cards": visible_dealer,
        "dealer_score": d_val,
        "dealer_soft": d_soft,
        "can_double": status == "playing" and len(player_cards) == 2 and not doubled,
    }


# ============================================================================
# 2. TRAGAPERRAS 5x3 "CYBER OLYMPUS SLOTS" (9 Líneas de Pago + Wild + Scatter)
# ============================================================================

SLOT_SYMBOLS: dict[str, dict[str, Any]] = {
    "DIAMOND": {
        "id": "DIAMOND",
        "emoji": "💎",
        "name": "Diamante Wild",
        "color": "#00e701",
        "is_wild": True,
        "is_scatter": False,
        "weight": 4,
        "payouts": {3: 8.0, 4: 25.0, 5: 100.0},  # Multiplicador sobre apuesta por línea
    },
    "SEVEN": {
        "id": "SEVEN",
        "emoji": "7️⃣",
        "name": "Siete de Oro",
        "color": "#ffbe0b",
        "is_wild": False,
        "is_scatter": False,
        "weight": 6,
        "payouts": {3: 6.0, 4: 20.0, 5: 75.0},
    },
    "CROWN": {
        "id": "CROWN",
        "emoji": "👑",
        "name": "Corona Imperial",
        "color": "#f72585",
        "is_wild": False,
        "is_scatter": False,
        "weight": 9,
        "payouts": {3: 4.5, 4: 14.0, 5: 45.0},
    },
    "BOLT": {
        "id": "BOLT",
        "emoji": "⚡",
        "name": "Rayo Scatter",
        "color": "#38bdf8",
        "is_wild": False,
        "is_scatter": True,
        "weight": 6,
        # Scatter paga sobre la APUESTA TOTAL en cualquier posición del tablero 5x3
        "scatter_payouts": {3: 3.0, 4: 12.0, 5: 50.0},
    },
    "BELL": {
        "id": "BELL",
        "emoji": "🔔",
        "name": "Campana Real",
        "color": "#fb923c",
        "is_wild": False,
        "is_scatter": False,
        "weight": 14,
        "payouts": {3: 3.0, 4: 9.0, 5: 25.0},
    },
    "CLOVER": {
        "id": "CLOVER",
        "emoji": "🍀",
        "name": "Trébol Esmeralda",
        "color": "#4ade80",
        "is_wild": False,
        "is_scatter": False,
        "weight": 18,
        "payouts": {3: 2.0, 4: 6.0, 5: 16.0},
    },
    "CHERRY": {
        "id": "CHERRY",
        "emoji": "🍒",
        "name": "Cereza Neon",
        "color": "#f43f5e",
        "is_wild": False,
        "is_scatter": False,
        "weight": 23,
        "payouts": {2: 1.2, 3: 2.2, 4: 5.0, 5: 12.0},
    },
}

# 9 Líneas clásicas: cada lista tiene 5 filas (0=arriba, 1=centro, 2=abajo) para columnas 0..4
SLOT_PAYLINES: list[dict[str, Any]] = [
    {"line_id": 1, "name": "Línea Central", "rows": [1, 1, 1, 1, 1]},
    {"line_id": 2, "name": "Línea Superior", "rows": [0, 0, 0, 0, 0]},
    {"line_id": 3, "name": "Línea Inferior", "rows": [2, 2, 2, 2, 2]},
    {"line_id": 4, "name": "V Imperial", "rows": [0, 1, 2, 1, 0]},
    {"line_id": 5, "name": "Pirámide", "rows": [2, 1, 0, 1, 2]},
    {"line_id": 6, "name": "Diagonal Sur", "rows": [0, 0, 1, 2, 2]},
    {"line_id": 7, "name": "Diagonal Norte", "rows": [2, 2, 1, 0, 0]},
    {"line_id": 8, "name": "Arco Alto", "rows": [1, 0, 0, 0, 1]},
    {"line_id": 9, "name": "Arco Bajo", "rows": [1, 2, 2, 2, 1]},
]

_WEIGHTED_SYMBOL_POOL: list[str] = [
    sym_id for sym_id, meta in SLOT_SYMBOLS.items() for _ in range(int(meta["weight"]))
]


def _evaluate_single_payline(symbols_on_line: list[str]) -> tuple[str, int, float]:
    """Evalúa una línea de izquierda a derecha considerando DIAMOND como comodín (Wild)."""
    # Scatter no forma línea normal
    if SLOT_SYMBOLS[symbols_on_line[0]]["is_scatter"]:
        return "", 0, 0.0

    # Caso 1: todos Wilds al inicio
    wild_streak = 0
    for s in symbols_on_line:
        if s == "DIAMOND":
            wild_streak += 1
        else:
            break

    target_sym = "DIAMOND"
    for s in symbols_on_line:
        if s != "DIAMOND":
            if not SLOT_SYMBOLS[s]["is_scatter"]:
                target_sym = s
            break

    streak = 0
    for s in symbols_on_line:
        if s == target_sym or s == "DIAMOND":
            streak += 1
        else:
            break

    sym_payouts = SLOT_SYMBOLS[target_sym].get("payouts", {})
    line_mult = float(sym_payouts.get(streak, 0.0))

    # Si una racha pura de DIAMONDs paga más que sustituir otro símbolo, usar DIAMOND
    wild_payouts = SLOT_SYMBOLS["DIAMOND"]["payouts"]
    wild_mult = float(wild_payouts.get(wild_streak, 0.0))
    if wild_mult > line_mult:
        return "DIAMOND", wild_streak, wild_mult

    return (target_sym, streak, line_mult) if line_mult > 0 else ("", 0, 0.0)


def spin_slots_5x3(total_bet: int) -> dict[str, Any]:
    """Genera un giro 5x3 en el servidor y calcula premios exactos."""
    # Construimos 5 rodillos (columnas) de 3 símbolos sin repetir dos Scatters en el mismo rodillo
    reels: list[list[str]] = []
    for _col in range(5):
        col_syms: list[str] = []
        has_scatter = False
        while len(col_syms) < 3:
            candidate = _rng.choice(_WEIGHTED_SYMBOL_POOL)
            if candidate == "BOLT" and has_scatter:
                continue
            if candidate == "BOLT":
                has_scatter = True
            col_syms.append(candidate)
        reels.append(col_syms)

    # Matriz por filas [fila 0..2][col 0..4] para render cómodo
    grid_rows = [[reels[col][row] for col in range(5)] for row in range(3)]

    line_bet = total_bet / len(SLOT_PAYLINES)
    winning_lines: list[dict[str, Any]] = []
    raw_payout = 0.0

    for pl in SLOT_PAYLINES:
        rows = pl["rows"]
        seq = [reels[col][rows[col]] for col in range(5)]
        sym_id, count, mult = _evaluate_single_payline(seq)
        if mult > 0:
            win_amount = line_bet * mult
            raw_payout += win_amount
            winning_lines.append(
                {
                    "line_id": pl["line_id"],
                    "name": pl["name"],
                    "symbol": sym_id,
                    "emoji": SLOT_SYMBOLS[sym_id]["emoji"],
                    "count": count,
                    "line_multiplier": mult,
                    "positions": [[col, rows[col]] for col in range(count)],
                    "amount": round(win_amount, 2),
                }
            )

    # Evaluar Scatters (⚡ BOLT) en cualquier lugar del tablero
    scatter_positions: list[list[int]] = []
    for col in range(5):
        for row in range(3):
            if reels[col][row] == "BOLT":
                scatter_positions.append([col, row])

    scatter_count = len(scatter_positions)
    scatter_mult_table = SLOT_SYMBOLS["BOLT"]["scatter_payouts"]
    scatter_mult = float(scatter_mult_table.get(min(scatter_count, 5), 0.0))
    scatter_payout = total_bet * scatter_mult if scatter_mult > 0 else 0.0
    raw_payout += scatter_payout

    total_payout = int(math.floor(raw_payout + 0.5))
    overall_mult = round(total_payout / total_bet, 2) if total_bet > 0 else 0.0

    if overall_mult >= 25:
        win_tier = "jackpot"
    elif overall_mult >= 10:
        win_tier = "mega_win"
    elif overall_mult >= 4:
        win_tier = "big_win"
    elif total_payout > 0:
        win_tier = "win"
    else:
        win_tier = "none"

    def enrich(sym_key: str) -> dict[str, str]:
        meta = SLOT_SYMBOLS[sym_key]
        return {
            "id": meta["id"],
            "emoji": meta["emoji"],
            "name": meta["name"],
            "color": meta["color"],
        }

    return {
        "reels": [[enrich(s) for s in col] for col in reels],
        "grid": [[enrich(s) for s in row] for row in grid_rows],
        "bet": total_bet,
        "total_payout": total_payout,
        "net_profit": total_payout - total_bet,
        "multiplier": overall_mult,
        "win_tier": win_tier,
        "winning_lines": winning_lines,
        "scatter_win": (
            {
                "count": scatter_count,
                "multiplier": scatter_mult,
                "positions": scatter_positions,
                "amount": int(round(scatter_payout)),
            }
            if scatter_mult > 0
            else None
        ),
    }


def get_slots_paytable() -> dict[str, Any]:
    return {
        "symbols": [
            {
                "id": k,
                "emoji": v["emoji"],
                "name": v["name"],
                "is_wild": v["is_wild"],
                "is_scatter": v["is_scatter"],
                "payouts": v.get("payouts") or v.get("scatter_payouts"),
            }
            for k, v in SLOT_SYMBOLS.items()
        ],
        "paylines_count": len(SLOT_PAYLINES),
        "paylines": SLOT_PAYLINES,
    }


# ============================================================================
# 3. APUESTAS DEPORTIVAS (SPORTSBOOK ESTILO STAKE + SIMULADOR SERVIDOR)
# ============================================================================

SPORTS_CATALOG: list[dict[str, Any]] = [
    {
        "id": "ligamx_ame_caz",
        "sport": "futbol",
        "sport_label": "Fútbol",
        "league": "Liga MX · Clásico Joven",
        "home_team": "Club América",
        "away_team": "Cruz Azul",
        "home_short": "AME",
        "away_short": "CAZ",
        "kickoff": "Hoy · 21:00 CDMX",
        "is_featured": True,
        "markets": {
            "home": {"label": "Club América", "group": "1X2", "odds": 2.05},
            "draw": {"label": "Empate", "group": "1X2", "odds": 3.35},
            "away": {"label": "Cruz Azul", "group": "1X2", "odds": 3.55},
            "over_2_5": {"label": "Más de 2.5 Goles", "group": "Totales", "odds": 1.85},
            "under_2_5": {"label": "Menos de 2.5 Goles", "group": "Totales", "odds": 1.95},
        },
    },
    {
        "id": "ligamx_mty_tig",
        "sport": "futbol",
        "sport_label": "Fútbol",
        "league": "Liga MX · Clásico Regio",
        "home_team": "Rayados Monterrey",
        "away_team": "Tigres UANL",
        "home_short": "MTY",
        "away_short": "TIG",
        "kickoff": "Hoy · 19:00 CDMX",
        "is_featured": True,
        "markets": {
            "home": {"label": "Rayados Monterrey", "group": "1X2", "odds": 2.15},
            "draw": {"label": "Empate", "group": "1X2", "odds": 3.25},
            "away": {"label": "Tigres UANL", "group": "1X2", "odds": 3.40},
            "over_2_5": {"label": "Más de 2.5 Goles", "group": "Totales", "odds": 1.92},
            "under_2_5": {"label": "Menos de 2.5 Goles", "group": "Totales", "odds": 1.88},
        },
    },
    {
        "id": "ligamx_gdl_pum",
        "sport": "futbol",
        "sport_label": "Fútbol",
        "league": "Liga MX · Jornada Estelar",
        "home_team": "Chivas Guadalajara",
        "away_team": "Pumas UNAM",
        "home_short": "GDL",
        "away_short": "PUM",
        "kickoff": "Mañana · 20:05 CDMX",
        "is_featured": False,
        "markets": {
            "home": {"label": "Chivas Guadalajara", "group": "1X2", "odds": 2.20},
            "draw": {"label": "Empate", "group": "1X2", "odds": 3.30},
            "away": {"label": "Pumas UNAM", "group": "1X2", "odds": 3.25},
            "over_2_5": {"label": "Más de 2.5 Goles", "group": "Totales", "odds": 1.95},
            "under_2_5": {"label": "Menos de 2.5 Goles", "group": "Totales", "odds": 1.85},
        },
    },
    {
        "id": "ucl_rma_mci",
        "sport": "futbol",
        "sport_label": "Fútbol",
        "league": "UEFA Champions League",
        "home_team": "Real Madrid",
        "away_team": "Manchester City",
        "home_short": "RMA",
        "away_short": "MCI",
        "kickoff": "En Vivo Simulado · Bernabéu",
        "is_featured": True,
        "markets": {
            "home": {"label": "Real Madrid", "group": "1X2", "odds": 2.40},
            "draw": {"label": "Empate", "group": "1X2", "odds": 3.50},
            "away": {"label": "Manchester City", "group": "1X2", "odds": 2.80},
            "over_2_5": {"label": "Más de 2.5 Goles", "group": "Totales", "odds": 1.72},
            "under_2_5": {"label": "Menos de 2.5 Goles", "group": "Totales", "odds": 2.12},
        },
    },
    {
        "id": "ucl_fcb_bay",
        "sport": "futbol",
        "sport_label": "Fútbol",
        "league": "UEFA Champions League",
        "home_team": "FC Barcelona",
        "away_team": "Bayern Múnich",
        "home_short": "FCB",
        "away_short": "BAY",
        "kickoff": " Champions · 14:00 CDMX",
        "is_featured": False,
        "markets": {
            "home": {"label": "FC Barcelona", "group": "1X2", "odds": 2.25},
            "draw": {"label": "Empate", "group": "1X2", "odds": 3.60},
            "away": {"label": "Bayern Múnich", "group": "1X2", "odds": 2.95},
            "over_2_5": {"label": "Más de 2.5 Goles", "group": "Totales", "odds": 1.65},
            "under_2_5": {"label": "Menos de 2.5 Goles", "group": "Totales", "odds": 2.22},
        },
    },
    {
        "id": "nba_lal_bos",
        "sport": "basquetbol",
        "sport_label": "NBA",
        "league": "NBA · Clásico Histórico",
        "home_team": "Los Angeles Lakers",
        "away_team": "Boston Celtics",
        "home_short": "LAL",
        "away_short": "BOS",
        "kickoff": "Hoy · 20:30 CDMX",
        "is_featured": True,
        "markets": {
            "home": {"label": "LA Lakers", "group": "Ganador", "odds": 2.05},
            "away": {"label": "Boston Celtics", "group": "Ganador", "odds": 1.80},
            "over_224_5": {"label": "Más 224.5 Pts", "group": "Totales", "odds": 1.90},
            "under_224_5": {"label": "Menos 224.5 Pts", "group": "Totales", "odds": 1.90},
        },
    },
    {
        "id": "nba_gsw_den",
        "sport": "basquetbol",
        "sport_label": "NBA",
        "league": "NBA · Conferencia Oeste",
        "home_team": "Golden State Warriors",
        "away_team": "Denver Nuggets",
        "home_short": "GSW",
        "away_short": "DEN",
        "kickoff": "Hoy · 21:30 CDMX",
        "is_featured": False,
        "markets": {
            "home": {"label": "GS Warriors", "group": "Ganador", "odds": 1.98},
            "away": {"label": "Denver Nuggets", "group": "Ganador", "odds": 1.86},
            "over_224_5": {"label": "Más 224.5 Pts", "group": "Totales", "odds": 1.88},
            "under_224_5": {"label": "Menos 224.5 Pts", "group": "Totales", "odds": 1.92},
        },
    },
    {
        "id": "nfl_kc_buf",
        "sport": "americano",
        "sport_label": "NFL",
        "league": "NFL · Sunday Night Football",
        "home_team": "Kansas City Chiefs",
        "away_team": "Buffalo Bills",
        "home_short": "KC",
        "away_short": "BUF",
        "kickoff": "Domingo · 19:20 CDMX",
        "is_featured": True,
        "markets": {
            "home": {"label": "KC Chiefs", "group": "Ganador", "odds": 1.78},
            "away": {"label": "Buffalo Bills", "group": "Ganador", "odds": 2.08},
            "over_47_5": {"label": "Más 47.5 Pts", "group": "Totales", "odds": 1.91},
            "under_47_5": {"label": "Menos 47.5 Pts", "group": "Totales", "odds": 1.91},
        },
    },
    {
        "id": "box_canelo_ben",
        "sport": "combate",
        "sport_label": "Boxeo / MMA",
        "league": "Boxeo Mundial · Peso Supermediano",
        "home_team": "Saúl 'Canelo' Álvarez",
        "away_team": "David Benavidez",
        "home_short": "CAN",
        "away_short": "BEN",
        "kickoff": "Sábado Estelar · Las Vegas",
        "is_featured": True,
        "markets": {
            "home": {"label": "Canelo Álvarez", "group": "Ganador", "odds": 1.68},
            "away": {"label": "David Benavidez", "group": "Ganador", "odds": 2.22},
            "over_10_5": {"label": "Más 10.5 Rds", "group": "Totales", "odds": 1.62},
            "under_10_5": {"label": "Menos 10.5 Rds", "group": "Totales", "odds": 2.30},
        },
    },
]

SPORTS_INDEX: dict[str, dict[str, Any]] = {ev["id"]: ev for ev in SPORTS_CATALOG}


def _weighted_choice(weights: list[tuple[str, float]]) -> str:
    total = sum(w for _, w in weights)
    r = _rng.uniform(0.0, total)
    upto = 0.0
    for key, w in weights:
        upto += w
        if r <= upto:
            return key
    return weights[-1][0]


def simulate_sport_event(event: dict[str, Any]) -> dict[str, Any]:
    """Simula un partido completo en el servidor respetando las probabilidades implícitas."""
    sport = event["sport"]
    markets = event["markets"]

    if sport == "futbol":
        w_home = 1.0 / markets["home"]["odds"]
        w_draw = 1.0 / markets["draw"]["odds"]
        w_away = 1.0 / markets["away"]["odds"]
        outcome = _weighted_choice([("home", w_home), ("draw", w_draw), ("away", w_away)])

        w_over = 1.0 / markets["over_2_5"]["odds"]
        w_under = 1.0 / markets["under_2_5"]["odds"]
        is_over = _weighted_choice([("over", w_over), ("under", w_under)]) == "over"

        if outcome == "draw":
            if is_over:
                goals = _rng.choice([(2, 2), (3, 3)])
            else:
                goals = _rng.choice([(0, 0), (1, 1)])
        elif outcome == "home":
            if is_over:
                goals = _rng.choice([(2, 1), (3, 0), (3, 1), (4, 1)])
            else:
                goals = _rng.choice([(1, 0), (2, 0)])
        else:
            if is_over:
                goals = _rng.choice([(1, 2), (0, 3), (1, 3), (2, 3)])
            else:
                goals = _rng.choice([(0, 1), (0, 2)])

        h_score, a_score = goals
        total_goals = h_score + a_score
        timeline: list[str] = []
        minutes = sorted(_rng.sample(range(6, 91), k=total_goals)) if total_goals > 0 else []
        goal_teams = ([event["home_team"]] * h_score) + ([event["away_team"]] * a_score)
        _rng.shuffle(goal_teams)
        for m, team in zip(minutes, goal_teams):
            timeline.append(f"{m}' ⚽ ¡Gol de {team}!")
        if not timeline:
            timeline.append("90' 🧤 Duelo cerrado de porteros sin goles.")

        winning_markets = {outcome}
        winning_markets.add("over_2_5" if total_goals > 2.5 else "under_2_5")
        summary = f"{event['home_team']} {h_score} - {a_score} {event['away_team']}"

    elif sport == "basquetbol":
        w_home = 1.0 / markets["home"]["odds"]
        w_away = 1.0 / markets["away"]["odds"]
        winner = _weighted_choice([("home", w_home), ("away", w_away)])
        is_over = (
            _weighted_choice(
                [
                    ("over", 1.0 / markets["over_224_5"]["odds"]),
                    ("under", 1.0 / markets["under_224_5"]["odds"]),
                ]
            )
            == "over"
        )
        target_total = _rng.randint(226, 246) if is_over else _rng.randint(202, 223)
        margin = _rng.randint(3, 15)
        if (target_total + margin) % 2 != 0:
            margin += 1
        win_pts = (target_total + margin) // 2
        lose_pts = target_total - win_pts
        h_score, a_score = (win_pts, lose_pts) if winner == "home" else (lose_pts, win_pts)
        winning_markets = {winner, "over_224_5" if (h_score + a_score) > 224.5 else "under_224_5"}
        summary = f"{event['home_team']} {h_score} - {a_score} {event['away_team']}"
        timeline = [
            f"Q2 🏀 Medio tiempo vibrante ({h_score // 2} - {a_score // 2})",
            f"Q4 🔥 Cierre espectacular: marcador final {h_score}-{a_score}",
        ]

    elif sport == "americano":
        w_home = 1.0 / markets["home"]["odds"]
        w_away = 1.0 / markets["away"]["odds"]
        winner = _weighted_choice([("home", w_home), ("away", w_away)])
        is_over = (
            _weighted_choice(
                [
                    ("over", 1.0 / markets["over_47_5"]["odds"]),
                    ("under", 1.0 / markets["under_47_5"]["odds"]),
                ]
            )
            == "over"
        )
        if is_over:
            pair = _rng.choice([(31, 24), (28, 24), (34, 27), (35, 21)])
        else:
            pair = _rng.choice([(24, 17), (20, 17), (23, 20), (21, 14)])
        h_score, a_score = pair if winner == "home" else (pair[1], pair[0])
        winning_markets = {winner, "over_47_5" if (h_score + a_score) > 47.5 else "under_47_5"}
        summary = f"{event['home_team']} {h_score} - {a_score} {event['away_team']}"
        timeline = [
            f"2Q 🏈 Pase de Touchdown clave antes del descanso",
            f"4Q 🏆 Victoria asegurada ({h_score}-{a_score})",
        ]

    else:  # combate
        w_home = 1.0 / markets["home"]["odds"]
        w_away = 1.0 / markets["away"]["odds"]
        winner = _weighted_choice([("home", w_home), ("away", w_away)])
        is_over = (
            _weighted_choice(
                [
                    ("over", 1.0 / markets["over_10_5"]["odds"]),
                    ("under", 1.0 / markets["under_10_5"]["odds"]),
                ]
            )
            == "over"
        )
        fighter = event["home_team"] if winner == "home" else event["away_team"]
        if is_over:
            rounds_done = 12
            method = "Decisión Unánime (12 Rounds)"
        else:
            rounds_done = _rng.randint(5, 10)
            method = f"KO Técnico en el Round {rounds_done}"
        h_score = 1 if winner == "home" else 0
        a_score = 1 - h_score
        winning_markets = {winner, "over_10_5" if rounds_done > 10.5 else "under_10_5"}
        summary = f"Ganador: {fighter} por {method}"
        timeline = [f"🥊 {fighter} se impone por {method}"]

    return {
        "event_id": event["id"],
        "home_team": event["home_team"],
        "away_team": event["away_team"],
        "home_score": h_score,
        "away_score": a_score,
        "summary": summary,
        "timeline": timeline,
        "winning_markets": sorted(list(winning_markets)),
    }
