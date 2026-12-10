import chess


VALUABLE_PIECES = {
    chess.KNIGHT,
    chess.BISHOP,
    chess.ROOK,
    chess.QUEEN,
}

PIECE_NAMES = {
    chess.PAWN: "Bauer",
    chess.KNIGHT: "Springer",
    chess.BISHOP: "Läufer",
    chess.ROOK: "Turm",
    chess.QUEEN: "Dame",
    chess.KING: "König",
}

def _legal_captures_to_square(
    board: chess.Board,
    color: chess.Color,
    target_square: chess.Square,
) -> list[chess.Move]:
    """Ermittelt legale Schläge auf ein besetztes Zielfeld."""

    if board.turn != color:
        return []

    legal_moves = []

    for from_square in board.attackers(color, target_square):
        piece = board.piece_at(from_square)

        if piece is None:
            continue

        promotions = [None]

        if (
            piece.piece_type == chess.PAWN
            and chess.square_rank(target_square) in (0, 7)
        ):
            promotions = [
                chess.QUEEN,
                chess.ROOK,
                chess.BISHOP,
                chess.KNIGHT,
            ]

        for promotion in promotions:
            move = chess.Move(
                from_square,
                target_square,
                promotion=promotion,
            )

            if board.is_legal(move):
                legal_moves.append(move)

    return legal_moves


def _has_capture_without_legal_recapture(
    board: chess.Board,
    attacker_color: chess.Color,
    defender_color: chess.Color,
    target_square: chess.Square,
) -> tuple[bool, chess.Square | None]:
    """
    Prüft, ob eine gegnerische Figur legal schlagen kann,
    ohne dass eine unmittelbare legale Rückschlagmöglichkeit besteht.

    Das ist ein taktischer Kandidat, kein vollständiger
    Materialgewinnnachweis.
    """

    captures = _legal_captures_to_square(
        board,
        attacker_color,
        target_square,
    )

    for capture in captures:
        resulting_position = board.copy(stack=False)
        resulting_position.push(capture)

        recaptures = _legal_captures_to_square(
            resulting_position,
            defender_color,
            target_square,
        )

        if not recaptures:
            return True, capture.from_square

    return False, None



def detect_tactical_motifs(
    fen_after_move: str,
    reply_uci: str | None,
    reply_san: str | None = None,
) -> list[dict]:
    """
    Untersucht die beste Engine-Antwort auf einen gespielten Zug.

    Erkennt derzeit:
    - Schachgebote einschließlich aufgedeckter Schachs
    - Gabel-Kandidaten
    - Spieß-Kandidaten
    - neu entstandene absolute Fesselungen
    - Materialschläge

    Kandidaten sind keine automatische Bestätigung eines
    tatsächlichen taktischen Gewinns.
    """

    if not reply_uci:
        return []

    try:
        board = chess.Board(fen_after_move)
        reply = chess.Move.from_uci(reply_uci)
    except (ValueError, TypeError):
        return []

    if reply not in board.legal_moves:
        return []

    attacker_color = board.turn
    defender_color = not attacker_color

    if board.king(defender_color) is None:
        return []

    reply_san = reply_san or board.san(reply)

    # Bereits bestehende absolute Fesselungen erfassen.
    previous_pins = {
        square
        for square, piece in board.piece_map().items()
        if piece.color == defender_color
        and piece.piece_type != chess.KING
        and board.is_pinned(defender_color, square)
    }

    # Geschlagene Figur vor Ausführung des Zuges erfassen.
    captured_square = reply.to_square

    if board.is_en_passant(reply):
        captured_square += (
            -8 if attacker_color == chess.WHITE else 8
        )

    captured_piece = board.piece_at(captured_square)

    findings = []

    # 1. Ungedeckte Figuren des Spielers untersuchen.
    # Die Stellung befindet sich hier nach dem Spielerzug,
    # aber noch vor der besten Engine-Antwort.
    for target_square, target_piece in board.piece_map().items():
        if target_piece.color != defender_color:
            continue

        if target_piece.piece_type not in VALUABLE_PIECES:
            continue

        # Wird die Figur bereits durch die beste Engine-Antwort
        # geschlagen, genügt der separate Materialschlag-Kandidat.
        if captured_piece is not None and target_square == captured_square:
            continue

        is_hanging, attacker_square = (
            _has_capture_without_legal_recapture(
                board,
                attacker_color,
                defender_color,
                target_square,
            )
        )

        if not is_hanging or attacker_square is None:
            continue

        attacker_piece = board.piece_at(attacker_square)

        if attacker_piece is None:
            continue

        findings.append({
            "motif": "hanging_piece_candidate",
            "reply_move_san": reply_san,
            "attacker_square": chess.square_name(attacker_square),
            "target_squares": chess.square_name(target_square),
            "confidence": "candidate",
            "description": (
                f"Die Angreiferfigur ({PIECE_NAMES[attacker_piece.piece_type]}) "
                f"auf {chess.square_name(attacker_square)} greift die "
                f"Figur ({PIECE_NAMES[target_piece.piece_type]}) auf "
                f"{chess.square_name(target_square)} an. Ein legaler "
                "Schlag ist möglich; nach dem unmittelbaren Schlag "
                "steht kein legaler Rückschlag bereit. Die Figur ist "
                "damit im Augenblick taktisch gefährdet. Ob der Gegner "
                "sie tatsächlich gewinnen kann, hängt von den weiteren "
                "Zügen ab."
            ),
        })

    # Stellung vor der Engine-Antwort für neu geöffnete Linien sichern.
    board_before_reply = board.copy(stack=False)

    # Engine-Antwort ausführen.
    board.push(reply)

    # 1. Materialschlag
    if (
        captured_piece is not None
        and captured_piece.piece_type in VALUABLE_PIECES
    ):
        findings.append({
            "motif": "material_capture_candidate",
            "reply_move_san": reply_san,
            "attacker_square": chess.square_name(reply.to_square),
            "target_squares": chess.square_name(captured_square),
            "confidence": "candidate",
            "description": (
                f"Mit {reply_san} nimmt die gegnerische Seite die "
                f"Figur ({PIECE_NAMES[captured_piece.piece_type]}) auf "
                f"{chess.square_name(captured_square)}. Das ist ein "
                "konkreter Materialschlag. Entscheidend ist nun, ob "
                "der schlagende Stein zurückgenommen werden kann oder "
                "ob der Materialgewinn bestehen bleibt."
            ),
        })

    # 2. Schachgebot einschließlich aufgedeckter Schachs.
    king_square = board.king(defender_color)
    checkers = []

    if king_square is not None and board.is_check():
        checkers = list(
            board.attackers(attacker_color, king_square)
        )

    gives_check = bool(checkers)

    checker_square = None

    if gives_check:
        # Bei einem direkten Schach ist die gezogene Figur
        # der Angreifer. Bei einem aufgedeckten Schach wird
        # stattdessen die tatsächlich schachgebende Figur ermittelt.
        if reply.to_square in checkers:
            checker_square = reply.to_square
        else:
            checker_square = checkers[0]

        if reply.to_square in checkers:
            description = (
                f"{reply_san} setzt den König auf "
                f"{chess.square_name(king_square)} direkt unter Schach. "
                "Die angegriffene Seite muss zuerst das Schach abwehren; "
                "andere Drohungen kann sie in diesem Zuge nicht "
                "unmittelbar beantworten."
            )
        else:
            checker_piece = board.piece_at(checker_square)
            checker_name = (
                PIECE_NAMES[checker_piece.piece_type]
                if checker_piece is not None else "Figur"
            )
            description = (
                f"{reply_san} zieht eine andere Figur weg und öffnet "
                f"dadurch die Linie: Die Figur ({checker_name}) auf "
                f"{chess.square_name(checker_square)} greift den König auf "
                f"{chess.square_name(king_square)}. Das ist ein "
                "aufgedecktes Schach; der König muss zuerst aus dem "
                "Schach gebracht werden."
            )

        findings.append({
            "motif": "check",
            "reply_move_san": reply_san,
            "attacker_square": chess.square_name(checker_square),
            "target_squares": chess.square_name(king_square),
            "confidence": "confirmed",
            "description": description,
        })

    # 3. Gabel-Kandidat
    attacked_targets = []

    for square, piece in board.piece_map().items():
        if piece.color != defender_color:
            continue

        if piece.piece_type not in VALUABLE_PIECES:
            continue

        attackers = board.attackers(
            attacker_color,
            square,
        )

        # Nur Angriffe durch die gerade gezogene Figur zählen.
        if reply.to_square in attackers:
            attacked_targets.append(square)

    # Mindestens zwei wertvolle Ziele oder Schach plus ein Ziel.
    if len(attacked_targets) >= 2 or (
        gives_check and len(attacked_targets) >= 1
    ):
        target_names = [
            chess.square_name(square)
            for square in attacked_targets
        ]

        moving_piece = board.piece_at(reply.to_square)
        moving_piece_name = (
            PIECE_NAMES[moving_piece.piece_type]
            if moving_piece is not None else "Figur"
        )
        named_targets = [
            f"{PIECE_NAMES[board.piece_at(square).piece_type]} "
            f"auf {chess.square_name(square)}"
            for square in attacked_targets
            if board.piece_at(square) is not None
        ]

        if gives_check and len(attacked_targets) == 1:
            target_name = named_targets[0]

            if reply.to_square in checkers:
                description = (
                    f"Die Figur ({moving_piece_name}) auf "
                    f"{chess.square_name(reply.to_square)} gibt mit "
                    f"{reply_san} Schach und greift zugleich {target_name} "
                    "an. Der Gegner muss zunächst das Schach beantworten; "
                    "danach kann die angegriffene Figur weiterhin bedroht "
                    "sein. Das ist eine Schachgabel."
                )
            else:
                description = (
                    f"{reply_san} räumt die Linie zum König frei: "
                    f"Zugleich greift der {moving_piece_name} auf "
                    f"{chess.square_name(reply.to_square)} {target_name} "
                    "an. Der König muss zuerst dem aufgedeckten Schach "
                    "begegnen. Das ist ein Doppelangriff mit Schach."
                )

        elif gives_check:
            description = (
                f"{reply_san} gibt Schach und die Figur ({moving_piece_name}) "
                f"auf {chess.square_name(reply.to_square)} greift "
                f"zusätzlich {', '.join(named_targets)} an. Weil das "
                "Schach zuerst beantwortet werden muss, können diese "
                "weiteren Drohungen besonders schwer abzuwehren sein. "
                "Ob daraus Material gewonnen wird, entscheidet die "
                "konkrete Verteidigung."
            )

        else:
            description = (
                f"Die Figur ({moving_piece_name}) auf "
                f"{chess.square_name(reply.to_square)} greift zugleich "
                f"{', '.join(named_targets)} an. Der Gegner kann nicht "
                "alle angegriffenen Figuren mit einem einzigen Zug "
                "retten, sofern keine Gegenmaßnahme die Drohung "
                "neutralisiert. Das ist eine Gabel; der tatsächliche "
                "Materialgewinn wird anhand der Hauptvariante geprüft."
            )

        findings.append({
            "motif": "fork_candidate",
            "reply_move_san": reply_san,
            "attacker_square": chess.square_name(reply.to_square),
            "target_squares": ",".join(target_names),
            "confidence": "candidate",
            "description": description,
        })

    # 4. Spieß-Kandidat
    # Eine wertvollere gegnerische Figur steht vor einer
    # weniger wertvollen Figur auf derselben Angriffslinie.
    PIECE_VALUES = {
        chess.PAWN: 1,
        chess.KNIGHT: 3,
        chess.BISHOP: 3,
        chess.ROOK: 5,
        chess.QUEEN: 9,
        chess.KING: 100,
    }

    for attacker_square, attacker_piece in board.piece_map().items():
        if attacker_piece.color != attacker_color:
            continue

        if attacker_piece.piece_type == chess.ROOK:
            directions = (
                (1, 0), (-1, 0), (0, 1), (0, -1)
            )
        elif attacker_piece.piece_type == chess.BISHOP:
            directions = (
                (1, 1), (1, -1), (-1, 1), (-1, -1)
            )
        elif attacker_piece.piece_type == chess.QUEEN:
            directions = (
                (1, 0), (-1, 0), (0, 1), (0, -1),
                (1, 1), (1, -1), (-1, 1), (-1, -1)
            )
        else:
            continue

        for df, dr in directions:
            file_index = chess.square_file(attacker_square) + df
            rank_index = chess.square_rank(attacker_square) + dr

            front_square = None
            front_piece = None

            # Erste Figur auf der Angriffslinie suchen.
            while 0 <= file_index < 8 and 0 <= rank_index < 8:
                square = chess.square(file_index, rank_index)
                piece = board.piece_at(square)

                if piece is not None:
                    if piece.color == defender_color:
                        front_square = square
                        front_piece = piece
                    break

                file_index += df
                rank_index += dr

            if front_square is None or front_piece is None:
                continue

            # Nur eine durch den letzten Zug neu entstandene Linie melden.
            # Wurde der angreifende Läufer/Turm selbst gezogen, muss
            # seine Ausgangsstellung mit der neuen Angriffslinie verglichen werden.
            previous_attacker_square = (
                reply.from_square
                if attacker_square == reply.to_square
                else attacker_square
            )
            previous_attacker_piece = board_before_reply.piece_at(
                previous_attacker_square
            )

            if (
                previous_attacker_piece is not None
                and previous_attacker_piece.color == attacker_color
                and previous_attacker_piece.piece_type
                == attacker_piece.piece_type
                and previous_attacker_square
                in board_before_reply.attackers(
                    attacker_color,
                    front_square,
                )
            ):
                continue

            # Hinter der ersten gegnerischen Figur weitersuchen.
            file_index = chess.square_file(front_square) + df
            rank_index = chess.square_rank(front_square) + dr

            while 0 <= file_index < 8 and 0 <= rank_index < 8:
                square = chess.square(file_index, rank_index)
                rear_piece = board.piece_at(square)

                if rear_piece is not None:
                    if (
                        rear_piece.color == defender_color
                        and PIECE_VALUES[front_piece.piece_type]
                        > PIECE_VALUES[rear_piece.piece_type]
                    ):
                        findings.append({
                            "motif": "skewer_candidate",
                            "reply_move_san": reply_san,
                            "attacker_square": chess.square_name(
                                attacker_square
                            ),
                            "target_squares": (
                                f"{chess.square_name(front_square)},"
                                f"{chess.square_name(square)}"
                            ),
                            "confidence": "candidate",
                            "description": (
                                f"Die Figur ({PIECE_NAMES[attacker_piece.piece_type]}) "
                                f"auf {chess.square_name(attacker_square)} "
                                f"greift auf einer Linie zuerst die "
                                f"wertvollere Figur ({PIECE_NAMES[front_piece.piece_type]}) "
                                f"auf {chess.square_name(front_square)} an. "
                                f"Dahinter steht die Figur "
                                f"({PIECE_NAMES[rear_piece.piece_type]}) "
                                f"auf {chess.square_name(square)}. Weicht "
                                "die vordere Figur aus der Linie, kann "
                                "die dahinterstehende Figur zum Ziel "
                                "werden. Das ist ein Spieß-Kandidat; "
                                "ob er Material gewinnt, hängt von der "
                                "besten Verteidigung ab."
                            ),
                        })

                    # Die erste Figur hinter dem Vorderziel beendet
                    # diese Angriffslinie.
                    break

                file_index += df
                rank_index += dr

    # 4. Neu entstandene absolute Fesselung
    for square, piece in board.piece_map().items():
        if piece.color != defender_color:
            continue

        if piece.piece_type == chess.KING:
            continue

        if square in previous_pins:
            continue

        if not board.is_pinned(defender_color, square):
            continue

        pin_attackers = board.attackers(
            attacker_color,
            square,
        )

        slider_attackers = [
            attacker_square
            for attacker_square in pin_attackers
            if board.piece_at(attacker_square) is not None
            and board.piece_at(attacker_square).piece_type in {
                chess.BISHOP,
                chess.ROOK,
                chess.QUEEN,
            }
        ]

        if not slider_attackers:
            continue

        pinner_square = slider_attackers[0]
        pinner_piece = board.piece_at(pinner_square)
        king_square = board.king(defender_color)

        if pinner_piece is None or king_square is None:
            continue

        findings.append({
            "motif": "absolute_pin",
            "reply_move_san": reply_san,
            "attacker_square": chess.square_name(pinner_square),
            "target_squares": chess.square_name(square),
            "confidence": "confirmed",
            "description": (
                f"Die fesselnde Figur ({PIECE_NAMES[pinner_piece.piece_type]}) auf "
                f"{chess.square_name(pinner_square)} fesselt die Figur "
                f"({PIECE_NAMES[piece.piece_type]}) auf "
                f"{chess.square_name(square)} an den König auf "
                f"{chess.square_name(king_square)}. Zöge diese Figur "
                "von der Angriffslinie weg, stünde der eigene König "
                "im Schach. Sie kann daher nicht frei wegziehen."
            ),
        })

    return findings
