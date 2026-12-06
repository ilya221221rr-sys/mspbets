"""
extras/chessbot.py — шахматный бот для игры «Шахматы» (10 уровней сложности).

Правила (ходы, шах, мат, пат, рокировка, взятие на проходе, превращение, повторения) — библиотека python-chess.
Бот — свой: альфа-бета перебор с итеративным углублением, тихий поиск по взятиям и оценка
«материал + позиционные таблицы». Слабые уровни «зевают»: случайный ход с некоторой вероятностью
и шум в оценке. Каждый уровень ограничен ГЛУБИНОЙ и ВРЕМЕНЕМ на ход — на слабом сервере
(Render free, 0.1 CPU) бот просто считает мельче, но не подвешивает запрос.
Модуль не трогает базу — только считает ход.
"""
import random
import time

import chess

_rng = random.SystemRandom()

# ---- уровни: (название, множитель выигрыша, глубина, время на ход сек, шанс случайного хода, шум оценки, тихий поиск) ----
LEVELS = [
    ("Новичок", 1.1, 0, 0.0, 1.00, 0, False),
    ("Ученик", 1.2, 1, 0.3, 0.35, 250, False),
    ("Любитель", 1.35, 1, 0.3, 0.18, 120, True),
    ("Игрок", 1.5, 2, 0.5, 0.10, 80, True),
    ("Опытный", 1.75, 2, 0.6, 0.05, 40, True),
    ("Сильный", 2.0, 3, 0.8, 0.02, 25, True),
    ("Эксперт", 2.4, 3, 1.0, 0.0, 12, True),
    ("Мастер", 2.9, 4, 1.3, 0.0, 6, True),
    ("Гроссмейстер", 3.5, 4, 1.8, 0.0, 0, True),
    ("Чемпион", 4.5, 5, 2.5, 0.0, 0, True),
]

VAL = {chess.PAWN: 100, chess.KNIGHT: 320, chess.BISHOP: 330, chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
MATE = 100_000

# позиционные таблицы (с точки зрения белых, a8..h8 — первая строка списка)
_PST = {
    chess.PAWN: [0, 0, 0, 0, 0, 0, 0, 0, 50, 50, 50, 50, 50, 50, 50, 50, 10, 10, 20, 30, 30, 20, 10, 10, 5, 5, 10, 25, 25, 10, 5, 5,
                 0, 0, 0, 20, 20, 0, 0, 0, 5, -5, -10, 0, 0, -10, -5, 5, 5, 10, 10, -20, -20, 10, 10, 5, 0, 0, 0, 0, 0, 0, 0, 0],
    chess.KNIGHT: [-50, -40, -30, -30, -30, -30, -40, -50, -40, -20, 0, 0, 0, 0, -20, -40, -30, 0, 10, 15, 15, 10, 0, -30,
                   -30, 5, 15, 20, 20, 15, 5, -30, -30, 0, 15, 20, 20, 15, 0, -30, -30, 5, 10, 15, 15, 10, 5, -30,
                   -40, -20, 0, 5, 5, 0, -20, -40, -50, -40, -30, -30, -30, -30, -40, -50],
    chess.BISHOP: [-20, -10, -10, -10, -10, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10, -10, 0, 5, 10, 10, 5, 0, -10,
                   -10, 5, 5, 10, 10, 5, 5, -10, -10, 0, 10, 10, 10, 10, 0, -10, -10, 10, 10, 10, 10, 10, 10, -10,
                   -10, 5, 0, 0, 0, 0, 5, -10, -20, -10, -10, -10, -10, -10, -10, -20],
    chess.ROOK: [0, 0, 0, 0, 0, 0, 0, 0, 5, 10, 10, 10, 10, 10, 10, 5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5,
                 -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, -5, 0, 0, 0, 0, 0, 0, -5, 0, 0, 0, 5, 5, 0, 0, 0],
    chess.QUEEN: [-20, -10, -10, -5, -5, -10, -10, -20, -10, 0, 0, 0, 0, 0, 0, -10, -10, 0, 5, 5, 5, 5, 0, -10, -5, 0, 5, 5, 5, 5, 0, -5,
                  0, 0, 5, 5, 5, 5, 0, -5, -10, 5, 5, 5, 5, 5, 0, -10, -10, 0, 5, 0, 0, 0, 0, -10, -20, -10, -10, -5, -5, -10, -10, -20],
    chess.KING: [-30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30, -30, -40, -40, -50, -50, -40, -40, -30,
                 -30, -40, -40, -50, -50, -40, -40, -30, -20, -30, -30, -40, -40, -30, -30, -20, -10, -20, -20, -20, -20, -20, -20, -10,
                 20, 20, 0, 0, 0, 0, 20, 20, 20, 30, 10, 0, 0, 10, 30, 20],
}
_KING_END = [-50, -40, -30, -20, -20, -30, -40, -50, -30, -20, -10, 0, 0, -10, -20, -30, -30, -10, 20, 30, 30, 20, -10, -30,
             -30, -10, 30, 40, 40, 30, -10, -30, -30, -10, 30, 40, 40, 30, -10, -30, -30, -10, 20, 30, 30, 20, -10, -30,
             -30, -30, 0, 0, 0, 0, -30, -30, -50, -30, -30, -30, -30, -30, -30, -50]


def _table(pt, white, endgame):
    """64 значения по квадратам python-chess (a1 = 0): ценность фигуры + позиционный бонус."""
    src = _KING_END if (pt == chess.KING and endgame) else _PST[pt]
    out = []
    for sq in range(64):
        r, f = chess.square_rank(sq), chess.square_file(sq)
        idx = (7 - r) * 8 + f if white else r * 8 + f   # таблицы записаны от a8 (индекс 0) до h1
        out.append(VAL[pt] + src[idx])
    return out


_T = {(pt, w, e): _table(pt, w, e) for pt in VAL for w in (True, False) for e in (False, True)}


def evaluate(board):
    """Оценка позиции в сантипешках с точки зрения стороны, которая ходит."""
    occ_w, occ_b = board.occupied_co[chess.WHITE], board.occupied_co[chess.BLACK]
    minor_major = board.knights | board.bishops | board.rooks | board.queens
    heavy = (320 * chess.popcount(board.knights) + 330 * chess.popcount(board.bishops)
             + 500 * chess.popcount(board.rooks) + 900 * chess.popcount(board.queens)) if minor_major else 0
    e = heavy <= 1600
    s = 0
    for pt, bb in ((chess.PAWN, board.pawns), (chess.KNIGHT, board.knights), (chess.BISHOP, board.bishops),
                   (chess.ROOK, board.rooks), (chess.QUEEN, board.queens), (chess.KING, board.kings)):
        if not bb:
            continue
        tw, tb = _T[(pt, True, e)], _T[(pt, False, e)]
        for sq in chess.scan_forward(bb & occ_w):
            s += tw[sq]
        for sq in chess.scan_forward(bb & occ_b):
            s -= tb[sq]
    return s if board.turn == chess.WHITE else -s


class _Stop(Exception):
    pass


class _Search:
    def __init__(self, deadline, noise, quiesce, max_nodes=400_000):
        self.deadline, self.noise, self.quiesce, self.max_nodes = deadline, noise, quiesce, max_nodes
        self.nodes = 0
        self.tt = {}        # ключ позиции → (глубина, оценка, флаг, лучший ход)
        self.killers = {}   # ply → [ход, ход]

    def _tick(self):
        self.nodes += 1
        if self.nodes & 255 == 0 and (time.monotonic() > self.deadline or self.nodes > self.max_nodes):
            raise _Stop()

    def _order(self, board, moves, first=None, ply=-1):
        kill = self.killers.get(ply, ())

        def key(m):
            if m == first:
                return -10_000_000
            if m.promotion:
                return -1_000_000 - VAL[m.promotion]
            if board.is_capture(m):
                victim = board.piece_type_at(m.to_square) or chess.PAWN
                attacker = board.piece_type_at(m.from_square) or chess.PAWN
                return -100_000 - 10 * VAL[victim] + VAL[attacker] // 10
            if m in kill:
                return -50_000
            return 0
        return sorted(moves, key=key)

    def qsearch(self, board, alpha, beta, depth=0):
        self._tick()
        stand = evaluate(board)
        if not self.quiesce or depth >= 6:
            return stand
        if stand >= beta:
            return stand
        if stand + 1000 < alpha:
            return stand  # даже взятие ферзя не спасёт — не считаем
        alpha = max(alpha, stand)
        for m in self._order(board, list(board.generate_legal_captures())):
            board.push(m)
            v = -self.qsearch(board, -beta, -alpha, depth + 1)
            board.pop()
            if v >= beta:
                return v
            alpha = max(alpha, v)
        return alpha

    def negamax(self, board, depth, alpha, beta, ply):
        self._tick()
        if board.halfmove_clock >= 100 or board.is_repetition(2):
            return 0
        if depth <= 0:
            if board.is_check():  # под шахом не останавливаемся — иначе бот не видит матов
                depth = 1
            else:
                return self.qsearch(board, alpha, beta)
        key = board._transposition_key()
        hit = self.tt.get(key)
        first = None
        if hit:
            d, v, flag, first = hit
            if d >= depth and abs(v) < MATE - 1000:
                if flag == 0 or (flag == 1 and v >= beta) or (flag == -1 and v <= alpha):
                    return v
        moves = list(board.legal_moves)
        if not moves:
            return -MATE + ply if board.is_check() else 0
        a0, best, best_m = alpha, -MATE * 2, None
        for m in self._order(board, moves, first, ply):
            board.push(m)
            v = -self.negamax(board, depth - 1, -beta, -alpha, ply + 1)
            board.pop()
            if v > best:
                best, best_m = v, m
            alpha = max(alpha, v)
            if alpha >= beta:
                if not board.is_capture(m):
                    k = self.killers.setdefault(ply, [])
                    if m not in k:
                        k.insert(0, m); del k[2:]
                break
        flag = 1 if best >= beta else (-1 if best <= a0 else 0)
        if len(self.tt) < 300_000:
            self.tt[key] = (depth, best, flag, best_m)
        return best

    def root(self, board, depth, order=None):
        moves = order or self._order(board, list(board.legal_moves))
        scored = []
        alpha = -MATE * 2
        for m in moves:
            cut = alpha - self.noise - 1   # ходы хуже лучшего больше чем на шум — достаточно верхней границы
            board.push(m)
            v = -self.negamax(board, depth - 1, -MATE * 2, -cut, 1)
            board.pop()
            scored.append((v, m, v > cut))  # третий элемент: оценка точная (не граница отсечения)
            alpha = max(alpha, v)
        return scored


def best_move(board, level):
    """Ход бота для уровня 1..10. Возвращает chess.Move (позиция не меняется)."""
    name, _, depth, limit, blunder, noise, quiesce = LEVELS[max(1, min(10, int(level))) - 1]
    moves = list(board.legal_moves)
    if not moves:
        return None
    if len(moves) == 1:
        return moves[0]
    if depth == 0 or _rng.random() < blunder:
        return _rng.choice(moves)
    b = board.copy(stack=True)
    s = _Search(time.monotonic() + limit, noise, quiesce)
    scored = None
    for d in range(1, depth + 1):
        try:
            res = s.root(b, d, [x[1] for x in sorted(scored, key=lambda x: -x[0])] if scored else None)
        except _Stop:
            break
        scored = res
        if max(x[0] for x in scored) >= MATE - 100:
            break  # нашли мат — дальше считать незачем
        if time.monotonic() > s.deadline:
            break
    if not scored:
        return _rng.choice(moves)
    top = max(x[0] for x in scored)
    exact = [(v, m) for v, m, ok in scored if ok and v >= top - noise] or [(v, m) for v, m, _ in scored if v == top]
    if top >= MATE - 100:
        return max(exact, key=lambda x: x[0])[1]  # мат не упускаем ни на каком уровне со счётом
    # шум: среди ходов не хуже лучшего больше чем на шум выбираем с случайной добавкой
    return max(exact, key=lambda x: x[0] + (_rng.randint(-noise, noise) if noise else 0) + _rng.random())[1]
