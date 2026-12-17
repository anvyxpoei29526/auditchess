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
        f"{previous}\n\nEinordnung: {explanation}".strip()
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


def _material_balance(board: chess.Board, color: chess.Color) -> int:
    """Materialsaldo einer Seite in Bauernwerten; Könige zählen nicht mit."""
    return sum(
        len(board.pieces(piece_type, color)) * value
        for piece_type, value in PIECE_VALUES.items()
        if piece_type != chess.KING
    ) - sum(
        len(board.pieces(piece_type, not color)) * value
        for piece_type, value in PIECE_VALUES.items()
        if piece_type != chess.KING
    )


def verify_tactical_findings(
    fen_after_player_move: str,
    principal_variation: list[chess.Move] | None,
    findings: list[dict],
    player_mate: int | None = None,
    max_plies: int = 20,
    fen_before_player_move: str | None = None,
    played_move_uci: str | None = None,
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

    # Wenn verfügbar, muß die Bilanz vor dem Spielerzug beginnen. Sonst
    # würde etwa Bxf6 ...Qxf6 Qxf6 Bxf6 den zuvor gewonnenen Springer
    # unterschlagen und den gegnerischen Antwortzug als zusätzlichen Gewinn
    # zählen.
    starting_material = _material_balance(initial_board, attacker_color)
    if fen_before_player_move and played_move_uci:
        try:
            before_player_move = chess.Board(fen_before_player_move)
            player_move = chess.Move.from_uci(played_move_uci)
            if (
                before_player_move.is_valid()
                and before_player_move.turn == player_color
                and player_move in before_player_move.legal_moves
            ):
                after_player_move = before_player_move.copy(stack=False)
                after_player_move.push(player_move)
                if (
                    after_player_move.board_fen() == initial_board.board_fen()
                    and after_player_move.turn == initial_board.turn
                ):
                    starting_material = _material_balance(
                        before_player_move,
                        attacker_color,
                    )
        except (ValueError, TypeError):
            pass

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
        target_capture_seen = False
        defender_replied_after_target_capture = False
        replayed_plies = 0

        for move in pv:
            if move not in board.legal_moves:
                break

            moving_color = board.turn
            is_capture = board.is_capture(move)
            captured_square = (
                _capture_square(board, move)
                if is_capture else None
            )
            captured_piece = (
                board.piece_at(captured_square)
                if captured_square is not None else None
            )

            if (
                moving_color == attacker_color
                and is_capture
                and captured_piece is not None
                and captured_piece.color == player_color
                and captured_square in targets
            ):
                target_capture_seen = True
            elif (
                moving_color == player_color
                and target_capture_seen
            ):
                defender_replied_after_target_capture = True

            board.push(move)
            replayed_plies += 1

        # Nicht den Bruttowert eines einzelnen Schlagziels zählen:
        # maßgeblich ist der Materialsaldo der gesamten Abwicklung,
        # einschließlich des vorangegangenen Spielerzuges.
        if target_capture_seen and defender_replied_after_target_capture:
            net_gain = _material_balance(board, attacker_color) - starting_material

            if net_gain > 0:
                results.append(_set_status(
                    finding,
                    "verified",
                    (
                        "Die vollständige geprüfte Hauptvariante – "
                        "einschließlich des vorherigen Spielerzuges – "
                        "hinterlässt nach der besten gezeigten Verteidigung "
                        f"einen Nettomaterialgewinn von {net_gain} "
                        "Bauernwerten für die angreifende Seite."
                    ),
                ))
            else:
                results.append(_set_status(
                    finding,
                    "refuted",
                    (
                        "Der Schlag gleicht in der vollständigen "
                        "Abwicklung nur den zuvor erzielten Materialgewinn "
                        "aus. Nach dem gespielten Zug und der besten "
                        "gezeigten Verteidigung verbleibt für die "
                        "angreifende Seite kein Nettomaterialgewinn."
                    ),
                ))

            continue

        # Ohne nachgewiesenen Zielschlag kann eine forcierte
        # Mattstellung für den ursprünglichen Spieler den Kandidaten
        # als erfolgreichen Materialangriff widerlegen.
        if player_mate is not None and player_mate != 0:
            mate_direction = (
                "zugunsten des Spielers"
                if player_mate > 0
                else "zugunsten des Gegners"
            )

            results.append(_set_status(
                finding,
                "superseded",
                (
                    f"Stockfish berechnet eine forcierte Mattfolge "
                    f"{mate_direction}. Das Materialmotiv ist für den "
                    "Partieausgang deshalb nicht ausschlaggebend. Die "
                    "geometrische Drohung kann dennoch tatsächlich "
                    "bestehen; sie wird durch die Mattfolge nicht "
                    "widerlegt."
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
                            "Die beste gezeigte Verteidigung nimmt dem "
                            "Angriff die unmittelbare Wirkung: Die "
                            "untersuchten Zielfelder können danach nicht "
                            "mehr mit dem erkannten Schlag angegriffen "
                            "werden. In dieser Variante ist daher kein "
                            "Materialgewinn nachgewiesen."
                        ),
                    ))
                    continue

        results.append(_set_status(
            finding,
            "uncertain",
            (
                "Die verfügbare Hauptvariante zeigt weder einen "
                "sicheren Materialgewinn noch eine vollständige "
                "Widerlegung. Der Befund bleibt ein Hinweis und darf "
                "nicht als bestätigte Taktik verstanden werden."
            ),
        ))

    return results
