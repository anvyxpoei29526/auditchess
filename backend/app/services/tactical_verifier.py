import chess


PIECE_VALUES = {
    chess.PAWN: 1,
    chess.KNIGHT: 3,
    chess.BISHOP: 3,
    chess.ROOK: 5,
    chess.QUEEN: 9,
    chess.KING: 100,
}

VERIFIABLE_MOTIFS = {
    "fork_candidate",
    "skewer_candidate",
    "hanging_piece_candidate",
    "material_capture_candidate",
}


def _capture_square(
    board: chess.Board,
    move: chess.Move,
) -> chess.Square:
    if board.is_en_passant(move):
        return move.to_square + (
            -8 if board.turn == chess.WHITE else 8
        )

    return move.to_square


def _specific_capture_is_legal(
    board: chess.Board,
    from_square: chess.Square,
    target_square: chess.Square,
) -> bool:
    piece = board.piece_at(from_square)

    if piece is None or board.piece_at(target_square) is None:
        return False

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
            return True

    return False


def _set_status(
    finding: dict,
    status: str,
    explanation: str,
) -> dict:
    result = dict(finding)
    result["confidence"] = status

    previous = result.get("description", "").strip()
    result["description"] = (
        f"{previous} {explanation}".strip()
    )

    return result


def _parse_targets(finding: dict) -> set[chess.Square]:
    raw_targets = finding.get("target_squares", "")

    if isinstance(raw_targets, list):
        names = raw_targets
    else:
        names = str(raw_targets).split(",")

    targets = set()

    for name in names:
        try:
            targets.add(chess.parse_square(str(name).strip()))
        except ValueError:
            continue

    return targets


def verify_tactical_findings(
    fen_after_player_move: str,
    principal_variation: list[chess.Move] | None,
    findings: list[dict],
    player_mate: int | None = None,
    max_plies: int = 20,
) -> list[dict]:
    """
    Prüft taktische Kandidaten anhand der vorhandenen Stockfish-PV.

    verified:
        Ein Ziel wird in der Hauptvariante geschlagen und der
        resultierende Materialgewinn bleibt nach einer Verteidigung
        positiv.

    refuted:
        Die Hauptvariante zeigt keinen entsprechenden Gewinn und
        die beste Verteidigung neutralisiert den Angriff oder erhält
        eine forcierte Mattstellung für den ursprünglichen Spieler.

    uncertain:
        Die vorhandene Variante reicht nicht für eine sichere Aussage.

    Die Funktion startet keine eigene Engine-Suche.
    """

    try:
        initial_board = chess.Board(fen_after_player_move)

        if not initial_board.is_valid():
            return [
                _set_status(
                    finding,
                    "uncertain",
                    "Die Stellung konnte nicht sicher geprüft werden.",
                )
                if finding.get("confidence") == "candidate"
                and finding.get("motif") in VERIFIABLE_MOTIFS
                else dict(finding)
                for finding in findings
            ]

    except (ValueError, TypeError):
        return [
            _set_status(
                finding,
                "uncertain",
                "Die Stellung konnte nicht sicher geprüft werden.",
            )
            if finding.get("confidence") == "candidate"
            and finding.get("motif") in VERIFIABLE_MOTIFS
            else dict(finding)
            for finding in findings
        ]

    attacker_color = initial_board.turn
    player_color = not attacker_color

    pv = list(principal_variation or [])[:max_plies]

    results = []

    for finding in findings:
        if (
            finding.get("confidence") != "candidate"
            or finding.get("motif") not in VERIFIABLE_MOTIFS
        ):
            results.append(dict(finding))
            continue

        targets = _parse_targets(finding)

        if not targets or not pv:
            results.append(_set_status(
                finding,
                "uncertain",
                "Keine ausreichende Engine-Hauptvariante zur Prüfung vorhanden.",
            ))
            continue

        board = initial_board.copy(stack=False)
        capture_events = []
        replayed_plies = 0

        for ply_index, move in enumerate(pv):
            if move not in board.legal_moves:
                break

            moving_color = board.turn
            moving_piece = board.piece_at(move.from_square)
            is_capture = board.is_capture(move)
            captured_square = (
                _capture_square(board, move)
                if is_capture else None
            )
            captured_piece = (
                board.piece_at(captured_square)
                if captured_square is not None else None
            )

            # Bereits entstandene Materialgewinne verfolgen:
            # Wurde die angreifende Figur später zurückgeschlagen?
            for event in capture_events:
                if (
                    moving_color == player_color
                    and is_capture
                    and captured_square == event["piece_square"]
                ):
                    event["recaptured"] = True
                    event["recapture_value"] = (
                        PIECE_VALUES.get(
                            moving_piece.piece_type,
                            0,
                        )
                        if moving_piece else 0
                    )

                elif (
                    moving_color == attacker_color
                    and move.from_square == event["piece_square"]
                ):
                    event["piece_square"] = move.to_square

                if (
                    moving_color == player_color
                    and ply_index > event["capture_ply"]
                ):
                    event["defender_reply_seen"] = True

            # Wurde eines der konkreten taktischen Ziele geschlagen?
            if (
                moving_color == attacker_color
                and is_capture
                and captured_piece is not None
                and captured_piece.color == player_color
                and captured_square in targets
                and moving_piece is not None
            ):
                capture_events.append({
                    "target_square": captured_square,
                    "target_value": PIECE_VALUES.get(
                        captured_piece.piece_type,
                        0,
                    ),
                    "piece_square": move.to_square,
                    "capture_value": PIECE_VALUES.get(
                        moving_piece.piece_type,
                        0,
                    ),
                    "capture_ply": ply_index,
                    "defender_reply_seen": False,
                    "recaptured": False,
                    "recapture_value": 0,
                })

            board.push(move)
            replayed_plies += 1

        # Tatsächliche Zielschläge aus der PV auswerten.
        evaluated_events = [
            event for event in capture_events
            if event["defender_reply_seen"]
        ]

        if evaluated_events:
            gains = [
                event["target_value"] - (
                    event["recapture_value"]
                    if event["recaptured"] else 0
                )
                for event in evaluated_events
            ]

            best_gain = max(gains)

            if best_gain > 0:
                results.append(_set_status(
                    finding,
                    "verified",
                    (
                        "Die Stockfish-Hauptvariante zeigt einen "
                        f"positiven Materialsaldo von mindestens "
                        f"{best_gain} Figurenwertpunkten nach einer "
                        "Verteidigung."
                    ),
                ))
            else:
                results.append(_set_status(
                    finding,
                    "refuted",
                    (
                        "Die angegriffene Figur wird zwar geschlagen, "
                        "der anschließende Rückschlag gleicht den "
                        "Materialgewinn jedoch aus oder übersteigt ihn."
                    ),
                ))

            continue

        # Ohne nachgewiesenen Zielschlag kann eine forcierte
        # Mattstellung für den ursprünglichen Spieler den Kandidaten
        # als erfolgreichen Materialangriff widerlegen.
        if player_mate is not None and player_mate != 0:
            mate_direction = (
                "für den Spieler"
                if player_mate > 0
                else "gegen den Spieler"
            )

            results.append(_set_status(
                finding,
                "superseded",
                (
                    f"Die Stockfish-Hauptvariante zeigt forciertes "
                    f"Matt {mate_direction}. Der geometrische "
                    "Taktik-Kandidat ist dadurch für den Partieausgang "
                    "nicht entscheidend. Er ist damit nicht "
                    "geometrisch widerlegt."
                ),
            ))
            continue

        # Die ersten beiden PV-Züge bilden die beste Antwort
        # des Angreifers und die beste Verteidigung des Spielers.
        if replayed_plies >= 2:
            defense_board = initial_board.copy(stack=False)
            legal_defense_line = True

            for move in pv[:2]:
                if move not in defense_board.legal_moves:
                    legal_defense_line = False
                    break
                defense_board.push(move)

            if legal_defense_line and defense_board.turn == attacker_color:
                attacker_square_name = finding.get("attacker_square")

                try:
                    attacker_square = chess.parse_square(
                        attacker_square_name
                    )
                except (ValueError, TypeError):
                    attacker_square = None

                attacker_piece = (
                    defense_board.piece_at(attacker_square)
                    if attacker_square is not None else None
                )

                remaining_threat = False

                if (
                    attacker_piece is not None
                    and attacker_piece.color == attacker_color
                ):
                    for target_square in targets:
                        target_piece = defense_board.piece_at(
                            target_square
                        )

                        if (
                            target_piece is None
                            or target_piece.color != player_color
                        ):
                            continue

                        if _specific_capture_is_legal(
                            defense_board,
                            attacker_square,
                            target_square,
                        ):
                            remaining_threat = True
                            break

                if not remaining_threat:
                    results.append(_set_status(
                        finding,
                        "refuted",
                        (
                            "Die beste Verteidigung neutralisiert den "
                            "unmittelbaren Angriff auf die untersuchten "
                            "Zielfelder."
                        ),
                    ))
                    continue

        results.append(_set_status(
            finding,
            "uncertain",
            (
                "Die verfügbare Stockfish-Hauptvariante reicht nicht "
                "für eine sichere Bestätigung oder Widerlegung."
            ),
        ))

    return results
