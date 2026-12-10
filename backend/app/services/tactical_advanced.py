import chess


PIECE_NAMES = {
    chess.PAWN: "Bauer",
    chess.KNIGHT: "Springer",
    chess.BISHOP: "Läufer",
    chess.ROOK: "Turm",
    chess.QUEEN: "Dame",
    chess.KING: "König",
}

VALUABLE_PIECES = {
    chess.KNIGHT,
    chess.BISHOP,
    chess.ROOK,
    chess.QUEEN,
}


def _captured_square(
    board: chess.Board,
    move: chess.Move,
) -> chess.Square:
    if board.is_en_passant(move):
        return move.to_square + (
            -8 if board.turn == chess.WHITE else 8
        )
    return move.to_square


def build_previous_capture_context(
    board_before_move: chess.Board,
) -> dict | None:
    """
    Prüft, ob der letzte Zug der Partie ein Schlag war.

    Die Funktion wird vor dem aktuell untersuchten Zug aufgerufen.
    Sie rekonstruiert die Stellung vor dem letzten gegnerischen Zug,
    um den geschlagenen Stein und den Schlagenden zu bestimmen.
    """

    if not board_before_move.move_stack:
        return None

    history = board_before_move.copy(stack=True)
    previous_move = history.pop()

    if not history.is_capture(previous_move):
        return None

    capturing_piece = history.piece_at(previous_move.from_square)
    capture_square = _captured_square(history, previous_move)
    captured_piece = history.piece_at(capture_square)

    if capturing_piece is None or captured_piece is None:
        return None

    return {
        "capturer_square": previous_move.to_square,
        "capturer_color": capturing_piece.color,
        "capturer_piece_type": capturing_piece.piece_type,
        "captured_piece_type": captured_piece.piece_type,
        "captured_square": capture_square,
    }


def detect_intermezzo_candidate(
    fen_after_player_move: str,
    played_move_san: str,
    played_move_uci: str,
    previous_capture_context: dict | None,
    principal_variation: list[chess.Move] | None,
) -> dict | None:
    """
    Erkennt einen Zwischenzug-Kandidaten.

    Voraussetzungen:
    - Der vorherige gegnerische Zug war ein Materialschlag.
    - Der aktuelle Spielerzug gibt Schach.
    - Die Stockfish-Hauptvariante enthält eine gegnerische Antwort.
    - Der Spieler kann danach den zuletzt schlagenden Stein
      auf dessen ursprünglichem Zielfeld zurückschlagen.

    Die Erkennung bleibt ein Kandidat, da sie keine vollständige
    Mehrvarianten- oder Tiefenanalyse ersetzt.
    """

    if not previous_capture_context:
        return None

    captured_type = previous_capture_context.get(
        "captured_piece_type"
    )

    if captured_type not in VALUABLE_PIECES:
        return None

    try:
        board = chess.Board(fen_after_player_move)

        if not board.is_valid() or not board.is_check():
            return None

        target_square = previous_capture_context["capturer_square"]
        capturer_color = previous_capture_context["capturer_color"]

        pv = list(principal_variation or [])

        if len(pv) < 2:
            return None

        opponent_reply = pv[0]

        if opponent_reply not in board.legal_moves:
            return None

        reply_san = board.san(opponent_reply)
        board.push(opponent_reply)

        # Nach der gegnerischen Antwort muss wieder der Spieler ziehen.
        if board.turn == capturer_color:
            return None

        target_piece = board.piece_at(target_square)

        if (
            target_piece is None
            or target_piece.color != capturer_color
        ):
            return None

        recapture = pv[1]

        if recapture not in board.legal_moves:
            return None

        if not board.is_capture(recapture):
            return None

        if recapture.to_square != target_square:
            return None

        recapture_san = board.san(recapture)

        intermediate_move = chess.Move.from_uci(
            played_move_uci
        )

        captured_name = PIECE_NAMES.get(
            captured_type,
            "Figur",
        )
        capturer_name = PIECE_NAMES.get(
            previous_capture_context.get("capturer_piece_type"),
            "Figur",
        )

        return {
            "motif": "zwischenzug_candidate",
            "reply_move_san": reply_san,
            "attacker_square": chess.square_name(
                intermediate_move.to_square
            ),
            "target_squares": chess.square_name(target_square),
            "confidence": "candidate",
            "description": (
                f"Der Gegner schlug zuvor mit dem Stein "
                f"({capturer_name}) auf "
                f"{chess.square_name(target_square)} eine Figur "
                f"({captured_name}). Statt sofort zurückzuschlagen, "
                f"setzt der Spieler mit {played_move_san} ein Schach "
                "dazwischen. Dieses Schach zwingt den Gegner zunächst "
                f"zur Antwort {reply_san}; danach kann mit "
                f"{recapture_san} der schlagende Stein auf "
                f"{chess.square_name(target_square)} zurückgenommen "
                "werden. Der Zweck des Zwischenzugs ist, durch das "
                "Schach ein Tempo zu gewinnen und erst danach den "
                "Materialtausch zu vollenden. Die Engine-Hauptvariante "
                "stützt diese Idee; die vollständige Stellung bleibt "
                "maßgeblich."
            ),
        }

    except (ValueError, KeyError, TypeError):
        return None


def detect_forced_mate_finding(
    fen_after_player_move: str,
    principal_variation: list[chess.Move] | None,
    mate_for_player: int | None,
    first_reply_san: str | None = None,
    max_plies: int = 40,
) -> dict | None:
    """
    Erstellt einen Befund, wenn Stockfish nach dem Spielerzug
    ein forciertes Matt meldet.

    mate_for_player > 0:
        Der Spieler, der gerade gezogen hat, hat forciertes Matt.

    mate_for_player < 0:
        Der Gegner hat forciertes Matt.

    confirmed:
        Die legal nachgespielte Hauptvariante erreicht Matt.

    verified:
        Stockfish meldet forciertes Matt, aber die ausgegebene
        Hauptvariante endet vor der tatsächlichen Mattstellung.
    """

    if mate_for_player is None or mate_for_player == 0:
        return None

    try:
        board = chess.Board(fen_after_player_move)

        if not board.is_valid():
            return None

    except (ValueError, TypeError):
        return None

    player_color = not board.turn

    mating_color = (
        player_color
        if mate_for_player > 0
        else board.turn
    )

    losing_color = not mating_color

    mate_side_name = (
        "Weiß" if mating_color == chess.WHITE else "Schwarz"
    )

    line = []
    last_move = None
    reached_checkmate = False

    for move in list(principal_variation or [])[:max_plies]:
        if move not in board.legal_moves:
            break

        move_prefix = (
            f"{board.fullmove_number}."
            if board.turn == chess.WHITE
            else f"{board.fullmove_number}..."
        )
        line.append(f"{move_prefix}{board.san(move)}")
        board.push(move)
        last_move = move

        if board.is_checkmate():
            reached_checkmate = True
            break

        if board.is_game_over(claim_draw=False):
            break

    king_square = board.king(losing_color)

    if king_square is None:
        target_square_name = "–"
    else:
        target_square_name = chess.square_name(king_square)

    attacker_square_name = (
        chess.square_name(last_move.from_square)
        if reached_checkmate and last_move is not None
        else None
    )

    if reached_checkmate:
        confidence = "confirmed"
        ending = (
            "Die Mattstellung wurde durch Nachspielen "
            "der Hauptvariante erreicht."
        )
    else:
        confidence = "verified"
        ending = (
            "Die ausgegebene Hauptvariante endet vor dem "
            "tatsächlichen Matt."
        )

    if line:
        line_text = " ".join(line)
        variation_text = f"Hauptvariante: {line_text}. "
    else:
        variation_text = ""

    return {
        "motif": "forced_mate",
        "reply_move_san": (
            first_reply_san
            or (line[0] if line else "–")
        ),
        "attacker_square": attacker_square_name,
        "target_squares": target_square_name,
        "confidence": confidence,
        "description": (
            f"Stockfish berechnet eine erzwungene Mattfolge für "
            f"{mate_side_name} in {abs(mate_for_player)} Zügen. "
            f"{variation_text}{ending} Die angezeigte Folge zeigt, "
            "wie die verteidigende Seite den Mattangriff nicht mehr "
            "vollständig abwenden kann."
        ),
    }
