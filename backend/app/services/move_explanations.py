from __future__ import annotations

import chess


PIECE_NAMES = {
    chess.PAWN: "Bauer",
    chess.KNIGHT: "Springer",
    chess.BISHOP: "Läufer",
    chess.ROOK: "Turm",
    chess.QUEEN: "Dame",
    chess.KING: "König",
}

PIECE_VALUES = {
    chess.PAWN: 100,
    chess.KNIGHT: 320,
    chess.BISHOP: 330,
    chess.ROOK: 500,
    chess.QUEEN: 900,
}


def _material_balance(board: chess.Board, color: chess.Color) -> int:
    own = sum(
        len(board.pieces(piece_type, color)) * value
        for piece_type, value in PIECE_VALUES.items()
    )
    enemy = sum(
        len(board.pieces(piece_type, not color)) * value
        for piece_type, value in PIECE_VALUES.items()
    )
    return own - enemy


def _capture_square(board: chess.Board, move: chess.Move) -> chess.Square:
    if board.is_en_passant(move):
        return move.to_square + (-8 if board.turn == chess.WHITE else 8)
    return move.to_square


def _piece_survives_reply_line(
    board_after_move: chess.Board,
    piece_square: chess.Square,
    replies: list[chess.Move] | None,
) -> bool:
    """Prüft, ob der gezogene Stein die berechnete gegnerische Folge überlebt."""
    board = board_after_move.copy(stack=False)
    tracked_piece = board.piece_at(piece_square)
    if tracked_piece is None or not replies:
        return False

    tracked_square = piece_square
    applied_replies = 0
    for reply in replies:
        if reply not in board.legal_moves:
            return False

        if board.is_capture(reply):
            captured_square = _capture_square(board, reply)
            if captured_square == tracked_square:
                return False

        # Bei einer Rochade bewegt sich auch der Turm, obwohl er nicht
        # der Zugstein ist. Seine Identität wird deshalb mitgeführt.
        if board.is_castling(reply):
            rank = chess.square_rank(reply.from_square)
            king_side = reply.to_square > reply.from_square
            rook_from = chess.square(7 if king_side else 0, rank)
            rook_to = chess.square(5 if king_side else 3, rank)
            if tracked_square == rook_from:
                tracked_square = rook_to
        elif reply.from_square == tracked_square:
            tracked_square = reply.to_square

        board.push(reply)
        applied_replies += 1

    return (
        applied_replies > 0
        and board.piece_at(tracked_square) == tracked_piece
    )


def _best_move_piece_is_captured(
    before_fen: str,
    best_pv: list[chess.Move] | None,
) -> bool:
    """Prüft, ob der im Kandidatenzug bewegte Stein in dessen PV geschlagen wird."""
    if not best_pv or len(best_pv) < 2:
        return False

    try:
        board = chess.Board(before_fen)
        best_move = best_pv[0]
        if not board.is_valid() or best_move not in board.legal_moves:
            return False

        tracked_piece = board.piece_at(best_move.from_square)
        if tracked_piece is None:
            return False

        board.push(best_move)
        tracked_square = best_move.to_square

        for reply in best_pv[1:]:
            if reply not in board.legal_moves:
                return False
            if (
                board.is_capture(reply)
                and _capture_square(board, reply) == tracked_square
            ):
                return True

            if board.is_castling(reply):
                rank = chess.square_rank(reply.from_square)
                king_side = reply.to_square > reply.from_square
                rook_from = chess.square(7 if king_side else 0, rank)
                rook_to = chess.square(5 if king_side else 3, rank)
                if tracked_square == rook_from:
                    tracked_square = rook_to
            elif reply.from_square == tracked_square:
                tracked_square = reply.to_square

            board.push(reply)
            if board.piece_at(tracked_square) != tracked_piece:
                return False

        return False
    except (ValueError, TypeError, IndexError):
        return False


def _piece_loss_explanation(
    *,
    before_fen: str,
    after_fen: str,
    played_move_uci: str,
    mover_is_white: bool,
    opponent_pv: list[chess.Move] | None,
) -> tuple[str | None, int | None]:
    """Beschreibt einen konkreten Figurenverlust und einen bereits bestehenden Angriff."""
    material_delta, capture = _material_loss_from_line(
        before_fen,
        after_fen,
        played_move_uci,
        mover_is_white,
        opponent_pv,
    )
    if capture is None:
        return None, material_delta

    try:
        before = chess.Board(before_fen)
        after = chess.Board(after_fen)
        mover = chess.WHITE if mover_is_white else chess.BLACK
        square = chess.parse_square(capture["victim_square"])
        victim = before.piece_at(square)
        if (
            victim is None
            or victim.color != mover
            or victim.piece_type != capture["victim_type"]
        ):
            victim = after.piece_at(square)

        piece_name = PIECE_NAMES[capture["victim_type"]]
        square_name = capture["victim_square"]
        capture_san = capture["capture_san"]
        victim_was_already_on_square = (
            before.piece_at(square) is not None
            and before.piece_at(square).color == mover
            and before.piece_at(square).piece_type == capture["victim_type"]
        )
        before_attackers = (
            before.attackers(not mover, square)
            if victim_was_already_on_square
            else set()
        )
        after_attackers = after.attackers(not mover, square)
        continuing_attackers = before_attackers & after_attackers
        was_already_attacked = bool(continuing_attackers)
        attacker_board = before if was_already_attacked else after
        attackers = continuing_attackers if was_already_attacked else after_attackers

        attack_detail = ""
        if attackers:
            # Ein Bauer als unmittelbarer Angreifer erklärt typische
            # Springerfallen besonders klar und ohne Motiv zu erfinden.
            attacker_square = min(
                attackers,
                key=lambda sq: (
                    0 if attacker_board.piece_at(sq).piece_type == chess.PAWN else 1,
                    chess.square_name(sq),
                ),
            )
            attacker_piece = attacker_board.piece_at(attacker_square)
            if attacker_piece is not None:
                attacker_name = (
                    "Bauern"
                    if attacker_piece.piece_type == chess.PAWN
                    else PIECE_NAMES[attacker_piece.piece_type]
                )
                attack_detail = (
                    f"Der {piece_name} auf {square_name} "
                    f"{'stand bereits' if was_already_attacked else 'steht nach dem Zug'} "
                    f"im Angriff des gegnerischen {attacker_name} auf "
                    f"{chess.square_name(attacker_square)}. "
                )

        same_piece_stayed = (
            before.piece_at(square) is not None
            and before.piece_at(square).color == mover
            and before.piece_at(square).piece_type == capture["victim_type"]
            and after.piece_at(square) == before.piece_at(square)
        )
        if same_piece_stayed:
            move_part = (
                "Mit dem gespielten Zug läßt du ihn auf diesem Feld stehen. "
            )
        else:
            move_part = ""

        capture_part = (
            f"In der berechneten Hauptvariante nimmt {capture_san} "
            f"deinen {piece_name} auf {square_name}; der schlagende Stein "
            "bleibt dort auf dem Brett."
        )
        loss_part = (
            f"Das kostet dich einen {piece_name}."
            if capture["victim_type"] in {chess.KNIGHT, chess.BISHOP, chess.ROOK}
            else f"Das kostet dich {piece_name}."
        )
        if material_delta is not None and material_delta <= -100:
            loss_part += (
                f" Die gesamte Folge kostet dich netto etwa "
                f"{_format_pawns(material_delta)} Bauern an Material."
            )
        return attack_detail + move_part + capture_part + " " + loss_part, material_delta
    except (ValueError, TypeError, IndexError, KeyError):
        return None, material_delta


def _material_delta_for_pv(
    before_fen: str,
    pv: list[chess.Move] | None,
    *,
    min_plies: int = 4,
    max_plies: int = 12,
) -> int | None:
    """Materialsaldo einer legal nachgespielten Variante aus Sicht des Zugspielers."""
    if not pv:
        return None

    try:
        board = chess.Board(before_fen)
        if not board.is_valid():
            return None
        mover = board.turn
        starting_balance = _material_balance(board, mover)
        applied_plies = 0

        for move in pv[:max_plies]:
            if move not in board.legal_moves:
                break
            board.push(move)
            applied_plies += 1

        if applied_plies < min_plies:
            return None

        return _material_balance(board, mover) - starting_balance
    except (ValueError, TypeError, IndexError):
        return None


def _played_capture_detail(
    before_fen: str,
    played_move_uci: str,
) -> dict | None:
    """Erkennt den durch den tatsächlich gespielten Zug geschlagenen Stein."""
    try:
        board = chess.Board(before_fen)
        move = chess.Move.from_uci(played_move_uci)
        if move not in board.legal_moves or not board.is_capture(move):
            return None

        captured_square = _capture_square(board, move)
        captured_piece = board.piece_at(captured_square)
        if captured_piece is None:
            return None

        captured_phrase = {
            chess.PAWN: "den Bauern",
            chess.KNIGHT: "den Springer",
            chess.BISHOP: "den Läufer",
            chess.ROOK: "den Turm",
            chess.QUEEN: "die Dame",
        }.get(captured_piece.piece_type, "die Figur")

        return {
            "captured_phrase": captured_phrase,
            "square": chess.square_name(captured_square),
        }
    except (ValueError, TypeError, IndexError):
        return None



def _king_safety_profile(
    board: chess.Board,
    color: chess.Color,
) -> dict[str, int] | None:
    """Misst den unmittelbaren Bauernschirm und gegnerischen Druck am König."""
    king_square = board.king(color)
    if king_square is None:
        return None

    king_file = chess.square_file(king_square)
    king_rank = chess.square_rank(king_square)
    forward = 1 if color == chess.WHITE else -1
    shield_pawns = 0

    for rank_offset in (1, 2):
        rank = king_rank + forward * rank_offset
        if not 0 <= rank < 8:
            continue
        for file_offset in (-1, 0, 1):
            file_index = king_file + file_offset
            if not 0 <= file_index < 8:
                continue
            piece = board.piece_at(chess.square(file_index, rank))
            if piece == chess.Piece(chess.PAWN, color):
                shield_pawns += 1

    zone = set()
    for file_offset in (-1, 0, 1):
        for rank_offset in (-1, 0, 1):
            file_index = king_file + file_offset
            rank = king_rank + rank_offset
            if 0 <= file_index < 8 and 0 <= rank < 8:
                zone.add(chess.square(file_index, rank))

    enemy_attackers = set()
    attacked_zone_squares = 0
    for square in zone:
        if board.is_attacked_by(not color, square):
            attacked_zone_squares += 1
            enemy_attackers.update(board.attackers(not color, square))

    return {
        "shield_pawns": shield_pawns,
        "enemy_attackers": len(enemy_attackers),
        "attacked_zone_squares": attacked_zone_squares,
    }


def _central_control_count(board: chess.Board, color: chess.Color) -> int:
    """Zählt angegriffene Felder im Kernzentrum."""
    central_squares = (
        chess.D4,
        chess.E4,
        chess.D5,
        chess.E5,
    )
    return sum(
        1 for square in central_squares
        if board.attackers(color, square)
    )


def _rook_file_status(
    board: chess.Board,
    color: chess.Color,
    square: chess.Square,
) -> str | None:
    file_mask = chess.BB_FILES[chess.square_file(square)]
    own_pawns = bool(board.pieces(chess.PAWN, color) & file_mask)
    enemy_pawns = bool(board.pieces(chess.PAWN, not color) & file_mask)
    if own_pawns:
        return None
    return "halb offene" if enemy_pawns else "offene"



def _pawn_structure_profile(
    board: chess.Board,
    color: chess.Color,
) -> dict:
    """Erfaßt einfache, belastbare Merkmale der Bauernstruktur."""
    pawns = list(board.pieces(chess.PAWN, color))
    files = {chess.square_file(square) for square in pawns}
    isolated = []
    for square in pawns:
        file_index = chess.square_file(square)
        if file_index - 1 not in files and file_index + 1 not in files:
            isolated.append(square)

    doubled = {
        file_index: count
        for file_index in files
        if (count := sum(
            1 for square in pawns
            if chess.square_file(square) == file_index
        )) > 1
    }

    islands = 0
    previous_file = -2
    for file_index in sorted(files):
        if file_index != previous_file + 1:
            islands += 1
        previous_file = file_index

    return {"isolated": set(isolated), "doubled": doubled, "islands": islands}


def _build_piece_pressure_explanation(
    *,
    after_fen: str,
    played_move_uci: str,
    opponent_pv: list[chess.Move] | None,
) -> str | None:
    """Erkennt, ob der gezogene Stein eine gegnerische Figur angreift."""
    try:
        after = chess.Board(after_fen)
        move = chess.Move.from_uci(played_move_uci)
        moved_piece = after.piece_at(move.to_square)
        if moved_piece is None:
            return None
        if not _piece_survives_reply_line(after, move.to_square, opponent_pv):
            return None

        targets = []
        for square in after.attacks(move.to_square):
            target = after.piece_at(square)
            if target and target.color != moved_piece.color and target.piece_type != chess.KING:
                targets.append((square, target))

        if not targets:
            return None

        reply = (opponent_pv or [None])[0]
        if reply is not None and reply in after.legal_moves:
            for square, target in targets:
                if reply.from_square == square and not after.is_capture(reply):
                    target_name = PIECE_NAMES[target.piece_type]
                    destination = chess.square_name(reply.to_square)
                    if moved_piece.piece_type == chess.PAWN:
                        return (
                            f"Der Bauer auf {chess.square_name(move.to_square)} "
                            f"greift den gegnerischen {target_name} auf "
                            f"{chess.square_name(square)} an. Stockfishs beste "
                            f"Antwort zieht ihn nach {destination} zurück."
                        )
                    return (
                        f"Dein {PIECE_NAMES[moved_piece.piece_type]} greift den "
                        f"{target_name} auf {chess.square_name(square)} an und "
                        f"zwingt ihn zum Rückzug nach {destination}."
                    )

        square, target = targets[0]
        target_name = PIECE_NAMES[target.piece_type]
        if moved_piece.piece_type == chess.PAWN:
            return (
                f"Der Bauer auf {chess.square_name(move.to_square)} greift den "
                f"gegnerischen {target_name} auf {chess.square_name(square)} "
                "an und setzt ihn unter Druck."
            )
        return (
            f"Dein {PIECE_NAMES[moved_piece.piece_type]} greift den "
            f"{target_name} auf {chess.square_name(square)} an."
        )
    except (ValueError, TypeError, IndexError):
        return None


def _build_exchange_structure_explanation(
    *,
    before_fen: str,
    after_fen: str,
    mover_is_white: bool,
    opponent_pv: list[chess.Move] | None,
) -> str | None:
    """Erkennt eine Figurentauschfolge, die nachweislich Bauernschwächen hinterläßt."""
    try:
        before = chess.Board(before_fen)
        board = chess.Board(after_fen)
        mover = chess.WHITE if mover_is_white else chess.BLACK
        line = list(opponent_pv or [])
        if not before.is_valid() or not board.is_valid() or board.turn == mover or len(line) < 2:
            return None

        capture, recapture = line[0], line[1]
        if capture not in board.legal_moves or not board.is_capture(capture):
            return None
        capturing_piece = board.piece_at(capture.from_square)
        captured_square = _capture_square(board, capture)
        captured_piece = board.piece_at(captured_square)
        if captured_piece is None or captured_piece.color != mover:
            return None

        board.push(capture)
        if (
            recapture not in board.legal_moves
            or not board.is_capture(recapture)
            or recapture.to_square != capture.to_square
        ):
            return None
        recapturing_piece = board.piece_at(recapture.from_square)
        if (
            recapturing_piece is None
            or recapturing_piece.color != mover
            or board.piece_at(recapture.to_square) is None
        ):
            return None
        board.push(recapture)

        initial = _pawn_structure_profile(before, mover)
        final = _pawn_structure_profile(board, mover)
        new_isolated = final["isolated"] - initial["isolated"]
        new_doubled = {
            file_index: count
            for file_index, count in final["doubled"].items()
            if count > initial["doubled"].get(file_index, 0)
        }
        more_islands = final["islands"] > initial["islands"]
        if not new_isolated and not new_doubled and not more_islands:
            return None

        san_board = chess.Board(after_fen)
        capture_san = san_board.san(capture)
        san_board.push(capture)
        recapture_san = san_board.san(recapture)

        consequences = []
        if new_isolated:
            squares = ", ".join(chess.square_name(sq) for sq in sorted(new_isolated))
            consequences.append(
                f"Dadurch bleibt ein isolierter Bauer auf {squares} zurück."
            )
        if new_doubled:
            files_text = ", ".join(chess.FILE_NAMES[file_index] for file_index in sorted(new_doubled))
            consequences.append(
                f"Außerdem entstehen Doppelbauern auf der {files_text}-Linie."
            )
        if more_islands and not new_isolated:
            consequences.append("Dein Bauernverband wird dadurch stärker zersplittert.")

        if (
            capturing_piece is not None
            and capturing_piece.piece_type == captured_piece.piece_type
            and captured_piece.piece_type in {chess.BISHOP, chess.KNIGHT, chess.ROOK, chess.QUEEN}
        ):
            exchange_name = f"{PIECE_NAMES[captured_piece.piece_type]}abtausch"
        else:
            exchange_name = "Figurentausch"

        recapture_detail = ""
        if recapturing_piece.piece_type == chess.PAWN:
            pawn_file = chess.FILE_NAMES[chess.square_file(recapture.from_square)]
            target_square = chess.square_name(recapture.to_square)
            recapture_detail = (
                f"Du mußt dafür mit dem {pawn_file}-Bauern auf {target_square} "
                "zurücknehmen."
            )

        return (
            f"Der {exchange_name} {capture_san} {recapture_san} schwächt deine "
            f"Bauernstruktur. {recapture_detail} {' '.join(consequences)} "
            "Derartige Schwächen sind schwerer zu decken und können im "
            "Endspiel zum Nachteil werden."
        )
    except (ValueError, TypeError, IndexError):
        return None

def _build_capture_exchange_explanation(
    *,
    before_fen: str,
    move_number: int,
    played_move_uci: str,
    played_move_san: str,
    opponent_pv: list[chess.Move] | None,
) -> str | None:
    """
    Erklärt eine vollständige Schlagfolge, in der beide Seiten auf demselben
    Feld zurückschlagen. Die Materialbilanz beginnt vor dem Spielerzug.
    """
    if not opponent_pv or len(opponent_pv) < 3:
        return None

    try:
        board = chess.Board(before_fen)
        played = chess.Move.from_uci(played_move_uci)
        if played not in board.legal_moves or not board.is_capture(played):
            return None

        mover = board.turn
        starting_balance = _material_balance(board, mover)
        moved_piece = board.piece_at(played.from_square)
        captured_piece = board.piece_at(_capture_square(board, played))
        if moved_piece is None or captured_piece is None:
            return None

        target_square = played.to_square
        played_label = (
            f"{board.fullmove_number}." if mover == chess.WHITE
            else f"{board.fullmove_number}..."
        ) + f" {played_move_san}"

        board.push(played)
        labels = []
        capture_pieces = []

        for reply in opponent_pv[:3]:
            if (
                reply not in board.legal_moves
                or not board.is_capture(reply)
                or _capture_square(board, reply) != target_square
            ):
                return None

            prefix = (
                f"{board.fullmove_number}." if board.turn == chess.WHITE
                else f"{board.fullmove_number}..."
            )
            labels.append(f"{prefix} {board.san(reply)}")
            capture_pieces.append(board.piece_at(reply.from_square))
            board.push(reply)

        if any(piece is None for piece in capture_pieces):
            return None

        net_delta = _material_balance(board, mover) - starting_balance
        square_name = chess.square_name(target_square)
        first_capturer = capture_pieces[0]
        second_capturer = capture_pieces[1]

        parts = [
            f"{played_label} nimmt die gegnerische Figur "
            f"({PIECE_NAMES[captured_piece.piece_type]}) auf {square_name}.",
            f"Nach {labels[0]} wird dein "
            f"{PIECE_NAMES[moved_piece.piece_type]} auf {square_name} "
            f"geschlagen.",
            f"Mit {labels[1]} nimmst du die gegnerische Figur "
            f"({PIECE_NAMES[first_capturer.piece_type]}) auf {square_name}; "
            f"{labels[2]} schlägt daraufhin deine Figur "
            f"({PIECE_NAMES[second_capturer.piece_type]}) zurück.",
        ]

        if abs(net_delta) < 50:
            if (
                moved_piece.piece_type == chess.BISHOP
                and captured_piece.piece_type == chess.KNIGHT
                and first_capturer.piece_type == chess.QUEEN
                and second_capturer.piece_type == chess.QUEEN
            ):
                parts.append(
                    "Damit wird der Läufer gegen den Springer getauscht; "
                    "anschließend werden die Damen abgetauscht. Es entsteht "
                    "kein zusätzlicher Nettomaterialgewinn. Das ist ein "
                    "Abtausch und kein Figurenopfer."
                )
            else:
                parts.append(
                    "Die vollständige Schlagfolge gleicht Gewinn und Verlust "
                    "aus; es bleibt kein zusätzlicher Nettomaterialgewinn."
                )
        elif net_delta > 0:
            parts.append(
                f"Nach der vollständigen Folge behältst du netto einen "
                f"Materialgewinn von etwa {_format_pawns(net_delta)} Bauern."
            )
        else:
            parts.append(
                f"Nach der vollständigen Folge gibst du netto etwa "
                f"{_format_pawns(net_delta)} Bauern an Material ab."
            )

        return " ".join(parts)
    except (ValueError, TypeError, IndexError, KeyError):
        return None


def _build_positional_explanation(
    *,
    before_fen: str,
    after_fen: str,
    move_number: int,
    mover_is_white: bool,
    played_move_uci: str,
    played_move_san: str,
    opponent_pv: list[chess.Move] | None = None,
) -> str | None:
    """
    Beschreibt nur Stellungsverbesserungen, die sich aus beiden Stellungen
    konkret ablesen lassen. Die Regeln ersetzen keine Engine-Bewertung.
    """
    try:
        before = chess.Board(before_fen)
        after = chess.Board(after_fen)
        move = chess.Move.from_uci(played_move_uci)
        if not before.is_valid() or not after.is_valid() or move not in before.legal_moves:
            return None

        replay = before.copy(stack=False)
        color = before.turn
        piece = before.piece_at(move.from_square)
        if piece is None:
            return None
        replay.push(move)
        # Ohne berechnete Antwortvariante beschreiben wir nur den unmittelbar
        # sichtbaren Stellungszustand. Mit PV muß der Stein die Folge überleben.
        moved_piece_survives = (
            after.piece_at(move.to_square) == piece
            if not opponent_pv
            else _piece_survives_reply_line(
                after,
                move.to_square,
                opponent_pv,
            )
        )
        if (
            replay.board_fen() != after.board_fen()
            or replay.turn != after.turn
            or replay.castling_rights != after.castling_rights
        ):
            return None

        side_prefix = f"{move_number}." if mover_is_white else f"{move_number}..."
        move_label = f"{side_prefix} {played_move_san}"
        parts: list[str] = []

        pressure = _build_piece_pressure_explanation(
            after_fen=after_fen,
            played_move_uci=played_move_uci,
            opponent_pv=opponent_pv,
        )
        if pressure:
            parts.append(pressure)

        exchange = _build_exchange_structure_explanation(
            before_fen=before_fen,
            after_fen=after_fen,
            mover_is_white=mover_is_white,
            opponent_pv=opponent_pv,
        )
        if exchange:
            parts.append(exchange)

        if piece.piece_type == chess.KING:
            before_safety = _king_safety_profile(before, color)
            after_safety = _king_safety_profile(after, color)
            if before_safety and after_safety:
                before_shield = before_safety["shield_pawns"]
                after_shield = after_safety["shield_pawns"]
                before_pressure = before_safety["attacked_zone_squares"]
                after_pressure = after_safety["attacked_zone_squares"]
                before_attackers = before_safety["enemy_attackers"]
                after_attackers = after_safety["enemy_attackers"]
                is_castling = before.is_castling(move)

                if (
                    after_shield >= 2
                    and (
                        after_shield > before_shield
                        or after_pressure < before_pressure
                        or after_attackers < before_attackers
                        or is_castling
                    )
                ):
                    if is_castling:
                        parts.append(
                            f"Mit {move_label} rochierst du und bringst den König "
                            f"auf den Flügel hinter einen Bauernschirm aus "
                            f"{after_shield} eigenen Bauern."
                        )
                    else:
                        parts.append(
                            f"Mit {move_label} zieht der König auf "
                            f"{chess.square_name(move.to_square)} in den Schutz "
                            f"eigener Bauern. Sein unmittelbarer Bauernschirm "
                            f"wächst von {before_shield} auf {after_shield} Bauern."
                        )

                    if after_pressure < before_pressure:
                        parts.append(
                            f"Zugleich sinkt die Zahl der vom Gegner angegriffenen "
                            f"Felder im direkten Königsumfeld von {before_pressure} "
                            f"auf {after_pressure}."
                        )
                    if after_attackers < before_attackers:
                        parts.append(
                            f"Auch die Zahl der gegnerischen Angreifer in diesem "
                            f"Umfeld sinkt von {before_attackers} auf {after_attackers}."
                        )
                    parts.append(
                        "Der Zug verbessert damit konkret die Königssicherheit, "
                        "ohne daß dafür ein unmittelbarer Materialgewinn nötig ist."
                    )

        if moved_piece_survives and piece.piece_type in {chess.KNIGHT, chess.BISHOP}:
            if piece.piece_type == chess.KNIGHT:
                home_squares = (
                    {chess.B1, chess.G1}
                    if color == chess.WHITE
                    else {chess.B8, chess.G8}
                )
            else:
                home_squares = (
                    {chess.C1, chess.F1}
                    if color == chess.WHITE
                    else {chess.C8, chess.F8}
                )
            if move.from_square in home_squares:
                piece_name = PIECE_NAMES[piece.piece_type]
                parts.append(
                    f"Mit {move_label} entwickelst du den {piece_name} "
                    f"aus seiner Ausgangsstellung auf ein aktiveres Feld."
                )

        before_central = _central_control_count(before, color)
        after_central = _central_control_count(after, color)
        if moved_piece_survives and after_central > before_central:
            parts.append(
                f"Der Zug stärkt außerdem deine Kontrolle über das Zentrum: "
                f"Du greifst nun {after_central} der vier zentralen Felder an, "
                f"zuvor waren es {before_central}."
            )

        if piece.piece_type == chess.ROOK:
            before_file = _rook_file_status(before, color, move.from_square)
            after_file = _rook_file_status(after, color, move.to_square)
            if moved_piece_survives and after_file and after_file != before_file:
                parts.append(
                    f"Der Turm gelangt auf eine {after_file} Linie. "
                    "Dort versperren keine eigenen Bauern seinen Wirkungsweg."
                )

        return " ".join(parts) if parts else None

    except (ValueError, TypeError, IndexError):
        return None


def _build_best_alternative_reason(
    *,
    before_fen: str,
    played_move_uci: str,
    played_move_san: str,
    best_move_san: str | None,
    best_pv: list[chess.Move] | None,
    opponent_pv: list[chess.Move] | None,
    actual_positional: str | None,
    move_number: int,
    mover_is_white: bool,
) -> str | None:
    """Erklärt den Vorteil des besten Kandidatenzuges anhand belegbarer Motive."""
    if not best_pv:
        return None

    try:
        before = chess.Board(before_fen)
        played = chess.Move.from_uci(played_move_uci)
        best = best_pv[0]
        if (
            not before.is_valid()
            or played not in before.legal_moves
            or best not in before.legal_moves
            or best == played
        ):
            return None

        best_san = best_move_san or before.san(best)
        best_board = before.copy(stack=False)
        best_piece = best_board.piece_at(best.from_square)
        if best_piece is None:
            return None
        best_board.push(best)
        best_reply = list(best_pv[1:])
        best_piece_survives = _piece_survives_reply_line(
            best_board,
            best.to_square,
            best_reply,
        )
        actual_board = before.copy(stack=False)
        actual_board.push(played)
        side_prefix = f"{move_number}." if mover_is_white else f"{move_number}..."
        reasons: list[str] = []

        if best_piece_survives and best_piece.piece_type in {chess.KNIGHT, chess.BISHOP}:
            home_squares = (
                {chess.B1, chess.G1} if before.turn == chess.WHITE
                else {chess.B8, chess.G8}
            ) if best_piece.piece_type == chess.KNIGHT else (
                {chess.C1, chess.F1} if before.turn == chess.WHITE
                else {chess.C8, chess.F8}
            )
            if best.from_square in home_squares:
                reasons.append(
                    f"Der Zug entwickelt den {PIECE_NAMES[best_piece.piece_type]} "
                    "aus seiner Ausgangsstellung und bringt ihn ins Spiel."
                )

        if best_piece.piece_type == chess.KING:
            before_safety = _king_safety_profile(before, before.turn)
            best_safety = _king_safety_profile(best_board, before.turn)
            actual_safety = _king_safety_profile(actual_board, before.turn)
            if before_safety and best_safety and actual_safety:
                if (
                    best_safety["shield_pawns"] > actual_safety["shield_pawns"]
                    or best_safety["attacked_zone_squares"] < actual_safety["attacked_zone_squares"]
                    or best_safety["enemy_attackers"] < actual_safety["enemy_attackers"]
                ):
                    reasons.append(
                        f"Der König stünde nach {best_san} sicherer: "
                        f"{best_safety['shield_pawns']} Bauern schützen ihn "
                        f"statt {actual_safety['shield_pawns']} nach deinem Zug."
                    )

        if best_piece.piece_type == chess.ROOK:
            best_file = _rook_file_status(best_board, before.turn, best.to_square)
            rook_survives = _piece_survives_reply_line(
                best_board,
                best.to_square,
                best_reply,
            )
            if rook_survives and best_file:
                reasons.append(
                    f"Der Turm gelangt mit {best_san} auf eine {best_file} Linie "
                    "und erhält dadurch freiere Wirkung."
                )

        # Konkreter Angriff auf eine Figur, deren Rückzug die Engine empfiehlt.
        pressure = _build_piece_pressure_explanation(
            after_fen=best_board.fen(),
            played_move_uci=best.uci(),
            opponent_pv=best_reply,
        )
        if pressure:
            reasons.append(pressure)

        # Der Kandidatenzug verbessert die Kontrolle über das Zentrum stärker
        # als der tatsächlich gespielte Zug.
        best_central = _central_control_count(best_board, before.turn)
        actual_central = _central_control_count(actual_board, before.turn)
        if best_piece_survives and best_central > actual_central:
            reasons.append(
                f"Zug {best_san} kontrolliert danach {best_central} der vier "
                f"zentralen Felder statt {actual_central} nach {played_move_san}."
            )

        # Eine Alternative hält die Figur zurück, die der gespielte Zug
        # unmittelbar zum strukturell nachteiligen Abtausch anbietet.
        played_piece = before.piece_at(played.from_square)
        if (
            actual_positional
            and "Bauernstruktur" in actual_positional
            and played_piece is not None
            and best_board.piece_at(played.from_square) == played_piece
            and opponent_pv
            and opponent_pv[0] in actual_board.legal_moves
            and actual_board.is_capture(opponent_pv[0])
            and opponent_pv[0].to_square == played.to_square
        ):
            piece_name = PIECE_NAMES[played_piece.piece_type]
            reasons.append(
                f"Mit {side_prefix} {best_san} hältst du deinen {piece_name} "
                f"zunächst auf {chess.square_name(played.from_square)}. "
                "Der sofortige Abtausch, der deine Bauernstruktur schwächen "
                "würde, bleibt dadurch zunächst aus."
            )

        # Ein nachweisbarer Nettomaterialvorteil der besten Variante.
        best_gain = _material_delta_for_pv(
            before_fen,
            best_pv,
            min_plies=4,
            max_plies=12,
        )
        played_line = [played, *(opponent_pv or [])]
        actual_gain = _material_delta_for_pv(
            before_fen,
            played_line,
            min_plies=4,
            max_plies=12,
        )
        if (
            best_gain is not None
            and actual_gain is not None
            and best_gain - actual_gain >= 100
        ):
            difference = best_gain - actual_gain
            reasons.append(
                f"Die berechnete beste Folge bringt dir ungefähr "
                f"{_format_pawns(difference)} Bauern mehr Material als die "
                "Fortsetzung nach deinem Zug."
            )

        if not reasons:
            return None

        return (
            f"Stockfish bevorzugt {side_prefix} {best_san}. "
            + " ".join(reasons)
        )
    except (ValueError, TypeError, IndexError):
        return None

def _build_miss_explanation(
    *,
    before_fen: str,
    move_number: int,
    mover_is_white: bool,
    played_move_uci: str,
    played_move_san: str,
    best_move_san: str | None,
    best_pv: list[chess.Move] | None,
    best_pv_san: str | None,
    opponent_pv: list[chess.Move] | None,
) -> str:
    """Erklärt eine verpasste größere Materialchance auch bei eigenem Bauerngewinn."""
    side_prefix = f"{move_number}." if mover_is_white else f"{move_number}..."
    played_capture = _played_capture_detail(before_fen, played_move_uci)
    parts = []

    if played_capture:
        parts.append(
            f"Du hast mit {side_prefix} {played_move_san} zwar "
            f"{played_capture['captured_phrase']} auf {played_capture['square']} "
            "geschlagen. Dieser unmittelbare Gewinn ist jedoch kleiner "
            "als die ausgelassene taktische Möglichkeit."
        )
    else:
        parts.append(
            f"Mit {side_prefix} {played_move_san} hast du die beste "
            "taktische Gewinnmöglichkeit ausgelassen."
        )

    if best_move_san and best_move_san != played_move_san:
        parts.append(
            f"Die stärkere Fortsetzung war {side_prefix} {best_move_san}. "
            "Sie hätte einen größeren Materialgewinn ermöglicht."
        )

    best_gain = _material_delta_for_pv(before_fen, best_pv)
    actual_line = [chess.Move.from_uci(played_move_uci)]
    actual_line.extend(list(opponent_pv or []))
    played_gain = _material_delta_for_pv(before_fen, actual_line)

    if best_gain is not None and played_gain is not None:
        missed_gain = best_gain - played_gain
        if missed_gain >= 100:
            parts.append(
                f"In der geprüften Hauptvariante wäre dein Materialgewinn "
                f"um etwa {_format_pawns(missed_gain)} Bauern höher gewesen "
                "als nach dem gespielten Zug. Der gewonnene Bauer macht den "
                "Zug daher nicht zu einem guten Zug: Er war nur ein kleinerer "
                "Gewinn als die ausgelassene taktische Möglichkeit."
            )
        elif best_gain > played_gain:
            parts.append(
                "Die beste Variante bringt in der geprüften Folge mehr "
                "Material als der gespielte Zug; die genaue Differenz lässt "
                "sich aus den vorliegenden Varianten nicht zuverlässig beziffern."
            )

    parts.append(
        "„Miss“ bezeichnet hier keine unmittelbare Materialniederlage, "
        "sondern eine verpasste, konkrete Gewinnchance."
    )
    return " ".join(parts)


def _material_loss_from_line(
    before_fen: str,
    after_fen: str,
    played_move_uci: str,
    mover_is_white: bool,
    opponent_pv: list[chess.Move] | None,
) -> tuple[int | None, dict | None]:
    """
    Prüft gegnerische Schläge ausschließlich ab der tatsächlichen Stellung
    nach dem gespielten Zug. Die Stellung nach dem Zug muss exakt zur
    Ausgangsstellung und zum gespielten Zug passen.
    """
    try:
        before_board = chess.Board(before_fen)
        if not before_board.is_valid():
            return None, None

        mover = before_board.turn
        expected_mover = chess.WHITE if mover_is_white else chess.BLACK
        if mover != expected_mover:
            return None, None

        starting_balance = _material_balance(before_board, mover)
        played_move = chess.Move.from_uci(played_move_uci)
        if played_move not in before_board.legal_moves:
            return None, None

        before_board.push(played_move)
        if before_board.fen() != after_fen:
            return None, None

        board = chess.Board(after_fen)
        if not board.is_valid() or board.turn == mover:
            return None, None

        piece_ids: dict[chess.Square, int] = {}
        next_id = 1
        for square in board.piece_map():
            piece_ids[square] = next_id
            next_id += 1

        capture_events = []

        for move in list(opponent_pv or [])[:14]:
            # Niemals eine nur teilweise oder aus einer anderen Stellung
            # stammende Variante zur Behauptung eines Figurenverlusts nutzen.
            if move not in board.legal_moves:
                return None, None

            moving_color = board.turn
            moving_piece = board.piece_at(move.from_square)
            moving_id = piece_ids.pop(move.from_square, None)
            san = board.san(move)

            rook_id = None
            rook_to = None
            if board.is_castling(move):
                rank = chess.square_rank(move.from_square)
                king_side = move.to_square > move.from_square
                rook_from = chess.square(7 if king_side else 0, rank)
                rook_to = chess.square(5 if king_side else 3, rank)
                rook_id = piece_ids.pop(rook_from, None)

            captured_square = (
                _capture_square(board, move)
                if board.is_capture(move)
                else None
            )
            captured_piece = (
                board.piece_at(captured_square)
                if captured_square is not None
                else None
            )
            captured_id = (
                piece_ids.pop(captured_square, None)
                if captured_square is not None
                else None
            )

            if captured_id is not None:
                for event in capture_events:
                    if event["attacker_id"] == captured_id:
                        event["attacker_recaptured"] = True

            if captured_piece is not None and moving_piece is not None:
                capture_events.append({
                    "capturing_color": moving_color,
                    "victim_color": captured_piece.color,
                    "victim_type": captured_piece.piece_type,
                    "victim_square": chess.square_name(captured_square),
                    "capture_san": san,
                    "attacker_id": moving_id,
                    "attacker_recaptured": False,
                })

            board.push(move)
            if moving_id is not None:
                piece_ids[move.to_square] = moving_id
            if rook_id is not None and rook_to is not None:
                piece_ids[rook_to] = rook_id

        material_delta = _material_balance(board, mover) - starting_balance
        if material_delta > -100:
            return material_delta, None

        lasting_losses = [
            event for event in capture_events
            if (
                event["capturing_color"] != mover
                and event["victim_color"] == mover
                and event["victim_type"] in {
                    chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN
                }
                and not event["attacker_recaptured"]
            )
        ]
        if lasting_losses:
            strongest = max(
                lasting_losses,
                key=lambda event: PIECE_VALUES.get(event["victim_type"], 0),
            )
            return material_delta, strongest

        return material_delta, None

    except (ValueError, TypeError, IndexError):
        return None, None

def _format_pawns(cp: int) -> str:
    return f"{abs(cp) / 100:.1f}".replace(".", ",")


def _format_signed_pawns(cp: int) -> str:
    """Bewahrt das Vorzeichen der Stellungsbewertung aus Spielersicht."""
    return f"{cp / 100:+.1f}".replace(".", ",")


def build_move_explanation(
    *,
    classification: str,
    before_fen: str,
    after_fen: str,
    move_number: int,
    mover_is_white: bool,
    played_move_uci: str,
    played_move_san: str,
    best_move_san: str | None,
    opponent_best_move_san: str | None,
    opponent_pv: list[chess.Move] | None,
    opponent_pv_san: str | None,
    before_cp_for_mover: int | None,
    after_cp_for_mover: int | None,
    before_mate_for_mover: int | None,
    after_mate_for_mover: int | None,
    best_pv: list[chess.Move] | None = None,
    best_pv_san: str | None = None,
) -> str | None:
    """Erstellt eine belegbare Erklärung für Fehler, Patzer und verpasste Chancen."""
    if classification == "missed_mate":
        side_prefix = f"{move_number}." if mover_is_white else f"{move_number}..."
        parts = [
            f"Mit {side_prefix} {played_move_san} hast du eine forcierte Mattchance ausgelassen."
        ]
        if best_move_san and best_move_san != played_move_san:
            parts.append(
                f"Stockfish bevorzugt {side_prefix} {best_move_san}; "
                "dieser Zug hält die Mattdrohung aufrecht."
            )
        elif before_mate_for_mover is not None and before_mate_for_mover > 0:
            parts.append(
                "Der beste Zug hätte die forcierte Mattdrohung aufrechterhalten."
            )
        if before_mate_for_mover is not None and before_mate_for_mover > 0:
            parts.append(
                f"Vor deinem Zug bestand eine forcierte Mattfolge in "
                f"{before_mate_for_mover} Zügen."
            )
        return " ".join(parts)

    if classification == "miss":
        return _build_miss_explanation(
            before_fen=before_fen,
            move_number=move_number,
            mover_is_white=mover_is_white,
            played_move_uci=played_move_uci,
            played_move_san=played_move_san,
            best_move_san=best_move_san,
            best_pv=best_pv,
            best_pv_san=best_pv_san,
            opponent_pv=opponent_pv,
        )

    exchange_explanation = (
        _build_capture_exchange_explanation(
            before_fen=before_fen,
            move_number=move_number,
            played_move_uci=played_move_uci,
            played_move_san=played_move_san,
            opponent_pv=opponent_pv,
        )
        if classification in {"best", "excellent", "good", "great"}
        else None
    )
    if exchange_explanation:
        if after_cp_for_mover is not None:
            exchange_explanation += (
                f" Die Engine-Bewertung bleibt dabei bei etwa "
                f"{_format_signed_pawns(after_cp_for_mover)} Bauern aus deiner Sicht."
            )
        return exchange_explanation

    positional = _build_positional_explanation(
        before_fen=before_fen,
        after_fen=after_fen,
        move_number=move_number,
        mover_is_white=mover_is_white,
        played_move_uci=played_move_uci,
        played_move_san=played_move_san,
        opponent_pv=opponent_pv,
    )

    alternative = (
        _build_best_alternative_reason(
            before_fen=before_fen,
            played_move_uci=played_move_uci,
            played_move_san=played_move_san,
            best_move_san=best_move_san,
            best_pv=best_pv,
            opponent_pv=opponent_pv,
            actual_positional=positional,
            move_number=move_number,
            mover_is_white=mover_is_white,
        )
        if best_move_san and best_move_san != played_move_san
        else None
    )

    piece_loss, material_delta = (None, None)
    if classification in {"mistake", "blunder"}:
        piece_loss, material_delta = _piece_loss_explanation(
            before_fen=before_fen,
            after_fen=after_fen,
            played_move_uci=played_move_uci,
            mover_is_white=mover_is_white,
            opponent_pv=opponent_pv,
        )
        if piece_loss:
            side_prefix = f"{move_number}." if mover_is_white else f"{move_number}..."
            played_label = f"{side_prefix} {played_move_san}"
            parts = [f"Nach {played_label}: {piece_loss}"]
            if best_move_san and best_move_san != played_move_san:
                parts.append(
                    f"Stockfish bevorzugt {side_prefix} {best_move_san}."
                )
            if (
                before_cp_for_mover is not None
                and after_cp_for_mover is not None
            ):
                parts.append(
                    f"Die Bewertung aus deiner Sicht fällt von etwa "
                    f"{_format_signed_pawns(before_cp_for_mover)} auf "
                    f"{_format_signed_pawns(after_cp_for_mover)} Bauern."
                )
            return " ".join(parts)

    if classification not in {"mistake", "blunder"}:
        has_measurable_eval_loss = (
            before_cp_for_mover is not None
            and after_cp_for_mover is not None
            and before_cp_for_mover - after_cp_for_mover >= 10
        )
        if (
            classification in {"inaccuracy", "good", "excellent"}
            and best_move_san
            and best_move_san != played_move_san
            and (alternative is not None or has_measurable_eval_loss)
        ):
            parts = []
            if alternative:
                parts.append(alternative)
                if positional:
                    parts.append(f"Nach {played_move_san}: {positional}")
            else:
                parts.append(f"Stockfish bevorzugt {best_move_san}.")
                if positional:
                    parts.append(f"Dein Zug: {positional}")
                if (
                    before_cp_for_mover is not None
                    and after_cp_for_mover is not None
                    and before_cp_for_mover - after_cp_for_mover >= 10
                ):
                    loss = before_cp_for_mover - after_cp_for_mover
                    parts.append(
                        f"Die beste Fortsetzung hält deine Stellung laut Engine "
                        f"um etwa {_format_pawns(loss)} Bauern besser."
                    )
                elif not positional:
                    parts.append(
                        "Der Unterschied liegt in der Gesamtbewertung; aus der "
                        "kurzen Hauptvariante läßt sich kein einzelner taktischer "
                        "oder strategischer Grund sicher herauslösen."
                    )
            return " ".join(parts)

        if classification in {"book", "best", "excellent", "good", "great", "brilliant"}:
            return positional
        return None

    # Bei schweren Fehlern darf eine zufällig angegriffene gegnerische Figur
    # den eigentlichen taktischen Grund nicht verdecken. Eine nachgewiesene
    # Verschlechterung der Bauernstruktur ist dagegen selbst eine Erklärung.
    if positional and "Bauernstruktur" in positional:
        if alternative:
            return alternative + f" Nach {played_move_san}: {positional}"
        if best_move_san and best_move_san != played_move_san:
            return f"Stockfish bevorzugt {best_move_san}. {positional}"
        return positional

    side_prefix = f"{move_number}." if mover_is_white else f"{move_number}..."
    played = f"{side_prefix} {played_move_san}"
    parts = []

    if alternative:
        parts.append(alternative)
    elif best_move_san and best_move_san != played_move_san:
        if _best_move_piece_is_captured(before_fen, best_pv):
            parts.append(
                f"Stockfish bevorzugt stattdessen {side_prefix} {best_move_san}. "
                "Auch dieser Kandidatenzug führt in der berechneten Folge "
                "zum Verlust der gezogenen Figur."
            )
        else:
            parts.append(
                f"Stockfish bevorzugt {side_prefix} {best_move_san}. "
                "Der konkrete strategische Vorteil läßt sich aus der "
                "berechneten Hauptvariante hier nicht eindeutig isolieren."
            )
    else:
        parts.append(f"Nach {played} verschlechtert sich deine Stellung deutlich.")

    if before_mate_for_mover is not None and before_mate_for_mover > 0:
        if (
            after_mate_for_mover is None
            or after_mate_for_mover <= 0
            or after_mate_for_mover > before_mate_for_mover
        ):
            parts.append(
                "Vor deinem Zug bestand eine forcierte Mattchance. "
                "Der gespielte Zug lässt diese Möglichkeit entkommen."
            )

    if after_mate_for_mover is not None and after_mate_for_mover < 0:
        mate_distance = abs(after_mate_for_mover)
        reply = opponent_best_move_san or "die beste gegnerische Fortsetzung"
        detail = f"Der Gegner kann mit {reply} eine forcierte Mattfolge einleiten."
        if mate_distance > 0:
            detail += f" Stockfish meldet Matt in {mate_distance}."
        parts.append(detail)
        return " ".join(parts)

    if material_delta is not None and material_delta <= -100:
        material_amount = _format_pawns(material_delta)
        parts.append(
            f"Die nachgespielte Engine-Hauptvariante endet mit einem "
            f"Netto-Materialnachteil von ungefähr {material_amount} Bauern. "
            "Die genaue Abwicklung ist in der angezeigten Zugfolge zu sehen."
        )
    else:
        reply = opponent_best_move_san
        if reply:
            parts.append(
                f"Die stärkste gegnerische Antwort ist {reply}. "
                "Sie verschlechtert deine Stellung deutlich; ein dauerhafter "
                "Figurenverlust läßt sich in der geprüften Folge jedoch nicht "
                "belegen."
            )
        else:
            parts.append(
                "Die geprüfte Engine-Folge bestätigt einen deutlichen "
                "Stellungsverlust, ohne einen einzelnen Materialschlag als "
                "Ursache nachzuweisen."
            )

    if (
        before_cp_for_mover is not None
        and after_cp_for_mover is not None
        and after_mate_for_mover is None
    ):
        before = _format_signed_pawns(before_cp_for_mover)
        after = _format_signed_pawns(after_cp_for_mover)
        parts.append(
            f"Die Bewertung aus deiner Sicht fällt dabei von etwa "
            f"{before} auf {after} Bauern."
        )

    return " ".join(parts)
