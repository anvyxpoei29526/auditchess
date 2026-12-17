import unittest

import chess

from app.services.move_explanations import build_move_explanation


class MoveExplanationTests(unittest.TestCase):
    def test_blunder_explanation_names_the_piece_and_capture_square(self):
        before_fen = "7r/4k3/8/8/8/8/P7/4K2R w - - 0 1"
        opponent_pv = [
            chess.Move.from_uci("h8h1"),
            chess.Move.from_uci("e1f2"),
            chess.Move.from_uci("e7f6"),
            chess.Move.from_uci("f2g3"),
        ]

        after_board = chess.Board(before_fen)
        after_board.push(chess.Move.from_uci("a2a3"))

        explanation = build_move_explanation(
            classification="blunder",
            before_fen=before_fen,
            after_fen=after_board.fen(),
            move_number=18,
            mover_is_white=True,
            played_move_uci="a2a3",
            played_move_san="a3",
            best_move_san="Rh2",
            opponent_best_move_san="Rxh1+",
            opponent_pv=opponent_pv,
            opponent_pv_san="Rxh1+ Kf2 Kf6 Kg3",
            before_cp_for_mover=0,
            after_cp_for_mover=-300,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("Turm", explanation)
        self.assertIn("h1", explanation)
        self.assertIn("Rxh1", explanation)
        self.assertIn("Stockfish bevorzugt 18. Rh2", explanation)
        self.assertIn("von etwa +0,0 auf -3,0 Bauern", explanation)


    def test_miss_explains_pawn_capture_but_prioritizes_larger_material_win(self):
        before_fen = "q6k/8/8/3p4/2B5/8/8/R3K3 w - - 0 1"
        best_pv = [
            chess.Move.from_uci("a1a8"),
            chess.Move.from_uci("h8g7"),
            chess.Move.from_uci("c4d5"),
            chess.Move.from_uci("g7h6"),
        ]
        opponent_pv = [
            chess.Move.from_uci("a8a1"),
            chess.Move.from_uci("e1f2"),
            chess.Move.from_uci("h8g7"),
            chess.Move.from_uci("f2e3"),
        ]

        after_board = chess.Board(before_fen)
        after_board.push(chess.Move.from_uci("c4d5"))

        explanation = build_move_explanation(
            classification="miss",
            before_fen=before_fen,
            after_fen=after_board.fen(),
            move_number=18,
            mover_is_white=True,
            played_move_uci="c4d5",
            played_move_san="Bxd5",
            best_move_san="Rxa8+",
            opponent_best_move_san="Qxa1+",
            opponent_pv=opponent_pv,
            opponent_pv_san="Qxa1+ Kf2 Kg7 Ke3",
            before_cp_for_mover=0,
            after_cp_for_mover=100,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
            best_pv=best_pv,
            best_pv_san="Rxa8+ Kg7 Bxd5 Kh6",
        )

        self.assertIsNotNone(explanation)
        self.assertIn("den Bauern auf d5", explanation)
        self.assertIn("unmittelbare Gewinn", explanation)
        self.assertIn("größere", explanation)
        self.assertIn("Rxa8+", explanation)
        self.assertIn("Materialgewinn", explanation)
        self.assertIn("Miss", explanation)


    def test_balanced_bishop_for_knight_exchange_is_explained_clearly(self):
        before_fen = "3q2k1/6b1/5n2/4B3/8/5Q2/5P2/4K3 w - - 0 1"
        before = chess.Board(before_fen)
        played = chess.Move.from_uci("e5f6")
        self.assertIn(played, before.legal_moves)
        after = before.copy(stack=False)
        after.push(played)

        explanation = build_move_explanation(
            classification="best",
            before_fen=before_fen,
            after_fen=after.fen(),
            move_number=14,
            mover_is_white=True,
            played_move_uci=played.uci(),
            played_move_san="Bxf6",
            best_move_san="Bxf6",
            opponent_best_move_san="Qxf6",
            opponent_pv=[
                chess.Move.from_uci(uci)
                for uci in ("d8f6", "f3f6", "g7f6")
            ],
            opponent_pv_san="Qxf6 Qxf6 Bxf6",
            before_cp_for_mover=76,
            after_cp_for_mover=73,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("nimmt die gegnerische Figur (Springer) auf f6", explanation)
        self.assertIn("wird dein Läufer auf f6 geschlagen", explanation)
        self.assertIn("nimmst du die gegnerische Figur (Dame)", explanation)
        self.assertIn("schlägt daraufhin deine Figur (Dame) zurück", explanation)
        self.assertIn("Damen abgetauscht", explanation)
        self.assertIn("kein zusätzlicher Nettomaterialgewinn", explanation)
        self.assertIn("+0,7 Bauern", explanation)

    def test_capture_explanation_uses_actual_piece_on_square_after_played_move(self):
        # Die schwarze Dame steht auf d7; auf f4 steht ein schwarzer Läufer.
        # Nach ...f5 kann Nxf4 daher nur den Läufer, niemals die Dame schlagen.
        before_fen = "4kb2/3q1p2/8/8/5b2/8/4N3/4K3 b - - 0 7"
        before_board = chess.Board(before_fen)
        played_move = chess.Move.from_uci("f7f5")
        self.assertIn(played_move, before_board.legal_moves)
        after_board = before_board.copy(stack=False)
        after_board.push(played_move)

        opponent_pv = [chess.Move.from_uci("e2f4")]
        self.assertIn(opponent_pv[0], after_board.legal_moves)

        explanation = build_move_explanation(
            classification="blunder",
            before_fen=before_fen,
            after_fen=after_board.fen(),
            move_number=7,
            mover_is_white=False,
            played_move_uci="f7f5",
            played_move_san="f5",
            best_move_san="Bd6",
            opponent_best_move_san="Nxf4",
            opponent_pv=opponent_pv,
            opponent_pv_san="Nxf4",
            before_cp_for_mover=0,
            after_cp_for_mover=-330,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("deinen Läufer auf f4", explanation)
        self.assertNotIn("deine Dame", explanation)
        self.assertNotIn("deinen Dame", explanation)
        self.assertIn("Nach 7... f5", explanation)

    def test_king_move_into_pawn_shelter_gets_positional_explanation(self):
        before_fen = "7k/8/8/8/5PPP/4K3/8/8 w - - 0 1"
        before_board = chess.Board(before_fen)
        played = chess.Move.from_uci("e3f3")
        self.assertIn(played, before_board.legal_moves)

        after_board = before_board.copy(stack=False)
        after_board.push(played)

        explanation = build_move_explanation(
            classification="best",
            before_fen=before_fen,
            after_fen=after_board.fen(),
            move_number=14,
            mover_is_white=True,
            played_move_uci=played.uci(),
            played_move_san="Kf3",
            best_move_san="Kf3",
            opponent_best_move_san=None,
            opponent_pv=None,
            opponent_pv_san=None,
            before_cp_for_mover=20,
            after_cp_for_mover=20,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("König", explanation)
        self.assertIn("Bauernschirm", explanation)
        self.assertIn("wächst von 1 auf 2 Bauern", explanation)
        self.assertIn("Königssicherheit", explanation)


    def test_developing_knight_explains_activity_and_centre_control(self):
        before_fen = chess.STARTING_FEN
        before_board = chess.Board(before_fen)
        played = chess.Move.from_uci("g1f3")
        self.assertIn(played, before_board.legal_moves)

        after_board = before_board.copy(stack=False)
        after_board.push(played)

        explanation = build_move_explanation(
            classification="best",
            before_fen=before_fen,
            after_fen=after_board.fen(),
            move_number=1,
            mover_is_white=True,
            played_move_uci=played.uci(),
            played_move_san="Nf3",
            best_move_san="Nf3",
            opponent_best_move_san=None,
            opponent_pv=None,
            opponent_pv_san=None,
            before_cp_for_mover=0,
            after_cp_for_mover=0,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("entwickelst du den Springer", explanation)
        self.assertIn("Kontrolle über das Zentrum", explanation)


    def test_pawn_advance_explains_that_it_drives_back_a_knight(self):
        before_fen = "4k3/8/8/3p4/8/2N5/8/4K3 b - - 0 1"
        before = chess.Board(before_fen)
        played = chess.Move.from_uci("d5d4")
        self.assertIn(played, before.legal_moves)

        after = before.copy(stack=False)
        after.push(played)
        reply = chess.Move.from_uci("c3e2")
        self.assertIn(reply, after.legal_moves)

        explanation = build_move_explanation(
            classification="best",
            before_fen=before_fen,
            after_fen=after.fen(),
            move_number=2,
            mover_is_white=False,
            played_move_uci=played.uci(),
            played_move_san="d4",
            best_move_san="d4",
            opponent_best_move_san="Ne2",
            opponent_pv=[reply],
            opponent_pv_san="Ne2",
            before_cp_for_mover=0,
            after_cp_for_mover=0,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("Bauer auf d4", explanation)
        self.assertIn("Springer auf c3", explanation)
        self.assertIn("zieht ihn nach e2 zurück", explanation)
        self.assertNotIn("Hauptvariante", explanation)

    def test_exchange_explains_new_isolated_pawn_after_recapture(self):
        before_fen = "2b1k3/5ppp/8/8/8/1B6/8/4K3 b - - 0 1"
        before = chess.Board(before_fen)
        played = chess.Move.from_uci("c8e6")
        self.assertIn(played, before.legal_moves)

        after_played = before.copy(stack=False)
        after_played.push(played)
        after = after_played.copy(stack=False)
        opponent_reply = chess.Move.from_uci("b3e6")
        recapture = chess.Move.from_uci("f7e6")
        self.assertIn(opponent_reply, after.legal_moves)
        after.push(opponent_reply)
        self.assertIn(recapture, after.legal_moves)

        explanation = build_move_explanation(
            classification="inaccuracy",
            before_fen=before_fen,
            after_fen=after_played.fen(),
            move_number=5,
            mover_is_white=False,
            played_move_uci=played.uci(),
            played_move_san="Be6",
            best_move_san="g5",
            opponent_best_move_san="Bxe6",
            opponent_pv=[opponent_reply, recapture],
            opponent_pv_san="Bxe6 fxe6",
            before_cp_for_mover=0,
            after_cp_for_mover=-80,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("Stockfish bevorzugt g5", explanation)
        self.assertIn("Läuferabtausch Bxe6 fxe6", explanation)
        self.assertIn("f-Bauern auf e6 zurücknehmen", explanation)
        self.assertIn("isolierter Bauer auf e6", explanation)
        self.assertNotIn("berechnete Folge lautet", explanation)


    def test_inaccuracy_names_better_move_and_structural_reason(self):
        before_fen = "2b1k3/5ppp/8/8/8/1B6/8/4K3 b - - 0 1"
        before = chess.Board(before_fen)
        played = chess.Move.from_uci("c8e6")
        self.assertIn(played, before.legal_moves)

        after_played = before.copy(stack=False)
        after_played.push(played)
        opponent_reply = chess.Move.from_uci("b3e6")
        recapture = chess.Move.from_uci("f7e6")
        self.assertIn(opponent_reply, after_played.legal_moves)
        exchange_board = after_played.copy(stack=False)
        exchange_board.push(opponent_reply)
        self.assertIn(recapture, exchange_board.legal_moves)

        best_reply_board = before.copy(stack=False)
        best_move = chess.Move.from_uci("g7g5")
        self.assertIn(best_move, best_reply_board.legal_moves)
        best_reply_board.push(best_move)
        best_reply = chess.Move.from_uci("b3c4")
        self.assertIn(best_reply, best_reply_board.legal_moves)

        explanation = build_move_explanation(
            classification="inaccuracy",
            before_fen=before_fen,
            after_fen=after_played.fen(),
            move_number=5,
            mover_is_white=False,
            played_move_uci=played.uci(),
            played_move_san="Be6",
            best_move_san="g5",
            opponent_best_move_san="Bxe6",
            opponent_pv=[opponent_reply, recapture],
            opponent_pv_san="Bxe6 fxe6",
            before_cp_for_mover=0,
            after_cp_for_mover=-80,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
            best_pv=[best_move, best_reply],
            best_pv_san="g5 Bc4",
        )

        self.assertIsNotNone(explanation)
        self.assertIn("Stockfish bevorzugt 5... g5", explanation)
        self.assertIn("hältst du deinen Läufer zunächst auf c8", explanation)
        self.assertIn("Läuferabtausch Bxe6 fxe6", explanation)
        self.assertIn("isolierter Bauer auf e6", explanation)
        self.assertNotIn("Hauptvariante lautet", explanation)


    def test_missed_mate_names_the_move_that_keeps_the_mate(self):
        explanation = build_move_explanation(
            classification="missed_mate",
            before_fen=chess.STARTING_FEN,
            after_fen=chess.STARTING_FEN,
            move_number=12,
            mover_is_white=True,
            played_move_uci="e2e4",
            played_move_san="e4",
            best_move_san="Qh7+",
            opponent_best_move_san=None,
            opponent_pv=None,
            opponent_pv_san=None,
            before_cp_for_mover=0,
            after_cp_for_mover=-200,
            before_mate_for_mover=3,
            after_mate_for_mover=None,
        )

        self.assertIn("forcierte Mattchance ausgelassen", explanation)
        self.assertIn("Stockfish bevorzugt 12. Qh7+", explanation)
        self.assertIn("hält die Mattdrohung aufrecht", explanation)


    def test_blunder_explains_a_knight_left_under_a_pawn_attack(self):
        before_fen = "6k1/2p5/8/n7/1P6/8/8/6K1 b - - 0 16"
        before = chess.Board(before_fen)
        played = chess.Move.from_uci("c7c6")
        self.assertIn(played, before.legal_moves)

        after = before.copy(stack=False)
        after.push(played)
        reply = chess.Move.from_uci("b4a5")
        self.assertIn(reply, after.legal_moves)

        explanation = build_move_explanation(
            classification="blunder",
            before_fen=before_fen,
            after_fen=after.fen(),
            move_number=16,
            mover_is_white=False,
            played_move_uci=played.uci(),
            played_move_san="c6",
            best_move_san="Rxe2",
            opponent_best_move_san="bxa5",
            opponent_pv=[reply],
            opponent_pv_san="bxa5",
            before_cp_for_mover=720,
            after_cp_for_mover=140,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNotNone(explanation)
        self.assertIn("Springer auf a5 stand bereits", explanation)
        self.assertIn("gegnerischen Bauern auf b4", explanation)
        self.assertIn("läßt du ihn auf diesem Feld stehen", explanation)
        self.assertIn("bxa5", explanation)
        self.assertIn("kostet dich einen Springer", explanation)
        self.assertNotIn("Turm gelangt", explanation)
        self.assertNotIn("offene Linie", explanation)

    def test_best_rook_move_is_not_described_as_active_when_pv_captures_it(self):
        before_fen = "r6k/p7/8/8/8/8/8/4R2K b - - 0 1"
        before = chess.Board(before_fen)
        played = chess.Move.from_uci("a7a6")
        best = chess.Move.from_uci("a8e8")
        self.assertIn(played, before.legal_moves)
        self.assertIn(best, before.legal_moves)

        after = before.copy(stack=False)
        after.push(played)
        actual_reply = chess.Move.from_uci("e1e2")
        self.assertIn(actual_reply, after.legal_moves)

        best_board = before.copy(stack=False)
        best_board.push(best)
        rook_capture = chess.Move.from_uci("e1e8")
        self.assertIn(rook_capture, best_board.legal_moves)

        explanation = build_move_explanation(
            classification="blunder",
            before_fen=before_fen,
            after_fen=after.fen(),
            move_number=1,
            mover_is_white=False,
            played_move_uci=played.uci(),
            played_move_san="a6",
            best_move_san="Re8",
            opponent_best_move_san="Re2",
            opponent_pv=[actual_reply],
            opponent_pv_san="Re2",
            before_cp_for_mover=0,
            after_cp_for_mover=-300,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
            best_pv=[best, rook_capture],
            best_pv_san="Re8 Rxe8",
        )

        self.assertIsNotNone(explanation)
        self.assertIn("Stockfish bevorzugt stattdessen 1... Re8", explanation)
        self.assertNotIn("offene Linie", explanation)
        self.assertNotIn("greift den Turm", explanation)

    def test_ordinary_move_does_not_get_a_blunder_explanation(self):
        explanation = build_move_explanation(
            classification="good",
            before_fen=chess.STARTING_FEN,
            after_fen=chess.STARTING_FEN,
            move_number=1,
            mover_is_white=True,
            played_move_uci="e2e4",
            played_move_san="e4",
            best_move_san="d4",
            opponent_best_move_san="e5",
            opponent_pv=[chess.Move.from_uci("e7e5")],
            opponent_pv_san="e5",
            before_cp_for_mover=0,
            after_cp_for_mover=0,
            before_mate_for_mover=None,
            after_mate_for_mover=None,
        )

        self.assertIsNone(explanation)


if __name__ == "__main__":
    unittest.main()
