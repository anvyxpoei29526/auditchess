"use client";

import dynamic from "next/dynamic";
import Image from "next/image";
import Link from "next/link";
import { Chess, type Square } from "chess.js";
import type { PieceDropHandlerArgs, SquareHandlerArgs } from "react-chessboard";
import { useEffect, useRef, useState } from "react";

const Chessboard = dynamic(
  () => import("react-chessboard").then((module) => module.Chessboard),
  {
    ssr: false,
    loading: () => (
      <div className="flex aspect-square items-center justify-center rounded-xl bg-slate-900 text-sm text-slate-500">
        Schachbrett wird geladen ...
      </div>
    ),
  }
);

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const START_FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";
const FILES = "abcdefgh";
const PIECE_GLYPHS: Record<string, string> = {
  K: "♔", Q: "♕", R: "♖", B: "♗", N: "♘", P: "♙",
  k: "♚", q: "♛", r: "♜", b: "♝", n: "♞", p: "♟",
};
const WHITE_PIECES = ["K", "Q", "R", "B", "N", "P"];
const BLACK_PIECES = ["k", "q", "r", "b", "n", "p"];
const SESSION_KEY = "auditchess.sandbox.session.v1";

type LimitMode = "time" | "depth" | "nodes";
type EngineSide = "off" | "white" | "black";

type EngineLine = {
  rank: number;
  evaluation_cp_white: number | null;
  mate_white: number | null;
  best_move_san: string | null;
  best_move_uci: string | null;
  pv_san: string | null;
  depth: number | null;
  nodes: number | null;
};

type PositionAnalysis = {
  fen: string;
  evaluation_cp_white: number | null;
  mate_white: number | null;
  best_move_san: string | null;
  best_move_uci: string | null;
  pv_san: string | null;
  depth: number | null;
  nodes: number | null;
  lines: EngineLine[];
};

type SequencePosition = {
  fen: string;
  evaluation_cp_white: number | null;
  mate_white: number | null;
  best_move_uci: string | null;
  best_move_san: string | null;
  pv_san: string | null;
  depth: number | null;
  nodes: number | null;
};

type MoveRating = {
  classification: string;
  label: string;
  loss_cp: number | null;
  best_move_san: string | null;
  opponent_best_move_san: string | null;
  evaluation_before_cp: number | null;
  evaluation_after_cp: number | null;
  mate_before_white: number | null;
  mate_after_white: number | null;
  explanation?: string | null;
};

const MOVE_ICON_FILES: Record<string, string> = {
  book: "book",
  brilliant: "brilliant",
  great: "great",
  best: "best",
  excellent: "excellent",
  good: "good",
  inaccuracy: "inaccuracy",
  mistake: "mistake",
  blunder: "blunder",
  missed_mate: "miss",
  forced_loss: "miss",
  miss: "miss",
};

function moveIconFile(classification: string | null | undefined): string | null {
  return classification ? MOVE_ICON_FILES[classification] ?? null : null;
}

function classificationLabel(classification: string): string {
  const labels: Record<string, string> = {
    book: "Eröffnungszug",
    brilliant: "Brillanter Zug",
    great: "Großartiger Zug",
    best: "Bester Zug",
    excellent: "Ausgezeichneter Zug",
    good: "Guter Zug",
    inaccuracy: "Ungenauigkeit",
    mistake: "Fehler",
    blunder: "Patzer",
    missed_mate: "Matt verpasst",
    miss: "Gewinnchance verpasst",
    forced_loss: "Bereits verlorene Stellung",
    unclassified: "Nicht bewertet",
  };
  return labels[classification] ?? classification;
}

function evaluationWhitePercent(cp: number | null, mate: number | null): number {
  if (mate !== null) return mate > 0 ? 100 : mate < 0 ? 0 : 50;
  if (cp === null) return 50;
  return Math.max(3, Math.min(97, 50 + 47 * Math.tanh(cp / 450)));
}


function parseFenPieces(fen: string): Record<string, string> {
  const placement = fen.trim().split(/\s+/)[0] ?? "";
  const result: Record<string, string> = {};
  const ranks = placement.split("/");
  if (ranks.length !== 8) return result;

  ranks.forEach((rankText, rankIndex) => {
    let fileIndex = 0;
    for (const token of rankText) {
      if (/^[1-8]$/.test(token)) {
        fileIndex += Number(token);
      } else if (/[prnbqkPRNBQK]/.test(token) && fileIndex < 8) {
        result[FILES[fileIndex] + String(8 - rankIndex)] = token;
        fileIndex += 1;
      }
    }
  });

  return result;
}

function buildPlacement(pieces: Record<string, string>): string {
  const ranks: string[] = [];
  for (let rank = 8; rank >= 1; rank -= 1) {
    let row = "";
    let empty = 0;
    for (const file of FILES) {
      const piece = pieces[file + String(rank)];
      if (piece) {
        if (empty > 0) row += String(empty);
        row += piece;
        empty = 0;
      } else {
        empty += 1;
      }
    }
    if (empty > 0) row += String(empty);
    ranks.push(row);
  }
  return ranks.join("/");
}

function formatEvaluation(line: EngineLine | PositionAnalysis): string {
  if (line.mate_white !== null) {
    return line.mate_white > 0
      ? "Weiß setzt in " + line.mate_white
      : "Schwarz setzt in " + Math.abs(line.mate_white);
  }
  if (line.evaluation_cp_white === null) return "Keine Bewertung";
  const pawns = line.evaluation_cp_white / 100;
  return (pawns > 0 ? "+" : "") + pawns.toFixed(2);
}

function pieceLabel(piece: string): string {
  const names: Record<string, string> = {
    K: "Weißer König", Q: "Weiße Dame", R: "Weißer Turm",
    B: "Weißer Läufer", N: "Weißer Springer", P: "Weißer Bauer",
    k: "Schwarzer König", q: "Schwarze Dame", r: "Schwarzer Turm",
    b: "Schwarzer Läufer", n: "Schwarzer Springer", p: "Schwarzer Bauer",
  };
  return names[piece] ?? "Figur";
}

function formatEvaluationForMover(
  position: SequencePosition,
  mover: "w" | "b"
): string {
  const sign = mover === "w" ? 1 : -1;
  if (position.mate_white !== null) {
    const mateForMover = position.mate_white * sign;
    if (mateForMover > 0) return `Matt für dich in ${mateForMover}`;
    if (mateForMover < 0) return `Du stehst in ${Math.abs(mateForMover)} matt`;
    return "Mattstellung";
  }
  if (position.evaluation_cp_white === null) return "nicht verfügbar";
  const cp = position.evaluation_cp_white * sign;
  const pawns = cp / 100;
  return `${pawns > 0 ? "+" : ""}${pawns.toFixed(2).replace(".", ",")} Bauern`;
}

function uciForMove(fen: string, san: string): string {
  const board = new Chess(fen);
  const move = board.move(san);
  if (!move) throw new Error("Der Zug konnte nicht in UCI-Notation umgewandelt werden.");
  return move.from + move.to + (move.promotion ?? "");
}

function buildSandboxMoveExplanation(
  san: string,
  before: SequencePosition,
  after: SequencePosition,
  rating: MoveRating
): string {
  if (rating.explanation?.trim()) return rating.explanation;

  const board = new Chess(before.fen);
  const mover = board.turn();
  const moverName = mover === "w" ? "Weiß" : "Schwarz";
  const moveNumber = board.moveNumber();
  const movePrefix = `${moveNumber}${mover === "w" ? "." : "..."}`;
  const played = board.move(san);
  if (!played) throw new Error("Der Zug konnte für die Erklärung nicht nachgespielt werden.");

  const pieceNames: Record<string, string> = {
    p: "Bauer",
    n: "Springer",
    b: "Läufer",
    r: "Turm",
    q: "Dame",
    k: "König",
  };
  const description = played.isKingsideCastle()
    ? "rochiert kurz"
    : played.isQueensideCastle()
      ? "rochiert lang"
      : played.isCapture() && played.captured
        ? `schlägt mit dem ${pieceNames[played.piece]} auf ${played.to} einen ${pieceNames[played.captured]}`
        : `zieht den ${pieceNames[played.piece]} von ${played.from} nach ${played.to}`;

  const parts = [`${movePrefix} ${played.san}: ${moverName} ${description}.`];
  if (board.isCheckmate()) {
    parts.push("Der Zug setzt matt.");
  } else if (board.isCheck()) {
    parts.push("Der Zug gibt Schach.");
  }

  const isBest = rating.classification === "best";
  if (isBest) {
    parts.push("Das ist Stockfishs stärkster Zug in dieser Stellung.");
  } else if (rating.best_move_san && rating.best_move_san !== played.san) {
    parts.push(`Stockfish bevorzugt ${rating.best_move_san}.`);
  }

  const beforeValue = formatEvaluationForMover(before, mover);
  const afterValue = formatEvaluationForMover(after, mover);
  if (beforeValue !== "nicht verfügbar" && afterValue !== "nicht verfügbar") {
    parts.push(`Die Bewertung aus Sicht von ${moverName} verändert sich von ${beforeValue} auf ${afterValue}.`);
  }

  const lossCp = rating.loss_cp;
  if (!isBest && rating.best_move_san && rating.best_move_san !== played.san) {
    if (lossCp !== null && lossCp >= 15) {
      parts.push(`Nach diesem Zug verliert die Stellung aus Sicht von ${moverName} ungefähr ${(lossCp / 100).toFixed(2).replace(".", ",")} Bauern an Bewertung.`);
    } else {
      parts.push("Obwohl Stockfish einen anderen Zug an die erste Stelle setzt, bleibt die Stellungsbewertung nach dem gespielten Zug nahezu gleich. Der abweichende Favorit allein bedeutet hier keinen großen Bewertungsverlust.");
    }
  }

  const opponentReply = rating.opponent_best_move_san ?? after.best_move_san;
  if (
    opponentReply &&
    ["inaccuracy", "mistake", "blunder", "missed_mate", "miss"].includes(rating.classification)
  ) {
    parts.push(`Die stärkste Antwort des Gegners ist ${opponentReply}.`);
  }

  parts.push(`Einstufung wie in der Partieanalyse: ${classificationLabel(rating.classification)}.`);
  return parts.join(" ");
}

async function requestPositionAnalysis(
  fen: string,
  settings: {
    limit_mode: LimitMode;
    seconds: number;
    depth: number;
    nodes: number;
    multipv: number;
  },
  signal?: AbortSignal
): Promise<PositionAnalysis> {
  const response = await fetch(API + "/api/analyze/position", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    cache: "no-store",
    signal,
    body: JSON.stringify({ fen, ...settings }),
  });
  const payload = await response.json().catch(() => null);
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload
        ? (payload as { detail: unknown }).detail
        : null;
    throw new Error(
      typeof detail === "string"
        ? detail
        : "Die Stellung konnte nicht analysiert werden."
    );
  }
  return { ...(payload as PositionAnalysis), fen };
}

export default function SandboxPage() {
  const [gameFen, setGameFen] = useState(START_FEN);
  const [positionHistory, setPositionHistory] = useState<string[]>([START_FEN]);
  const [moveHistory, setMoveHistory] = useState<string[]>([]);
  const [moveRatings, setMoveRatings] = useState<MoveRating[]>([]);
  const [ratingLoading, setRatingLoading] = useState(false);
  const [ratingError, setRatingError] = useState("");
  const [moveExplanations, setMoveExplanations] = useState<Record<number, string>>({});
  const [expandedExplanationIndex, setExpandedExplanationIndex] = useState<number | null>(null);
  const [explainingMoveIndex, setExplainingMoveIndex] = useState<number | null>(null);
  const [explanationError, setExplanationError] = useState("");
  const explanationRequestRef = useRef(0);
  const ratingRequestRef = useRef(0);
  const ratingSettingsKeyRef = useRef<string | null>(null);
  const ratingAbortRef = useRef<AbortController | null>(null);
  const [whiteName, setWhiteName] = useState("Weiß");
  const [blackName, setBlackName] = useState("Schwarz");
  const [savingGame, setSavingGame] = useState(false);
  const [savedGameId, setSavedGameId] = useState<number | null>(null);
  const [saveError, setSaveError] = useState("");
  const [sessionRestored, setSessionRestored] = useState(false);
  const [engineSide, setEngineSide] = useState<EngineSide>("off");
  const [analysisEnabled, setAnalysisEnabled] = useState(false);
  const [analysis, setAnalysis] = useState<PositionAnalysis | null>(null);
  const [analysisLoading, setAnalysisLoading] = useState(false);
  const [analysisError, setAnalysisError] = useState("");
  const [hint, setHint] = useState<PositionAnalysis | null>(null);
  const [hintLoading, setHintLoading] = useState(false);
  const [engineThinking, setEngineThinking] = useState(false);
  const [engineError, setEngineError] = useState("");
  const [engineRetry, setEngineRetry] = useState(0);
  const [boardOrientation, setBoardOrientation] = useState<"white" | "black">("white");
  const [selectedSquare, setSelectedSquare] = useState<Square | null>(null);
  const [legalTargets, setLegalTargets] = useState<Square[]>([]);
  const [pendingPromotion, setPendingPromotion] = useState<{ from: Square; to: Square } | null>(null);
  const [limitMode, setLimitMode] = useState<LimitMode>("time");
  const [seconds, setSeconds] = useState(1);
  const [depth, setDepth] = useState(24);
  const [nodes, setNodes] = useState(1000000);
  const [multipv, setMultipv] = useState(3);
  const [editorMode, setEditorMode] = useState(false);
  const [editorSquares, setEditorSquares] = useState<Record<string, string>>(
    () => parseFenPieces(START_FEN)
  );
  const [editorTurn, setEditorTurn] = useState<"white" | "black">("white");
  const [editorSelection, setEditorSelection] = useState<string | null>(null);
  const [fenDraft, setFenDraft] = useState(START_FEN);
  const [statusMessage, setStatusMessage] = useState("");
  const engineAttemptedKeyRef = useRef<string | null>(null);

  const editorFen =
    buildPlacement(editorSquares) + " " + (editorTurn === "white" ? "w" : "b") + " - - 0 1";
  const boardFen = editorMode ? editorFen : gameFen;
  const boardPieces = editorMode ? editorSquares : parseFenPieces(gameFen);
  const settings = { limit_mode: limitMode, seconds, depth, nodes, multipv };

  useEffect(() => {
    try {
      const raw = window.sessionStorage.getItem(SESSION_KEY);
      if (raw) {
        const saved = JSON.parse(raw) as {
          gameFen?: string;
          positionHistory?: string[];
          moveHistory?: string[];
          boardOrientation?: "white" | "black";
          engineSide?: EngineSide;
          moveRatings?: MoveRating[];
          whiteName?: string;
          blackName?: string;
          savedGameId?: number | null;
        };
        if (
          typeof saved.gameFen === "string" &&
          Array.isArray(saved.positionHistory) &&
          Array.isArray(saved.moveHistory) &&
          saved.positionHistory.length === saved.moveHistory.length + 1
        ) {
          const historyIsValid = saved.positionHistory.every((fen) => {
            try {
              new Chess(fen);
              return true;
            } catch {
              return false;
            }
          });
          if (historyIsValid && saved.positionHistory[saved.positionHistory.length - 1] === saved.gameFen) {
            setGameFen(saved.gameFen);
            setFenDraft(saved.gameFen);
            setPositionHistory(saved.positionHistory);
            setMoveHistory(saved.moveHistory);
            setEditorSquares(parseFenPieces(saved.gameFen));
            setEditorTurn(saved.gameFen.split(/\s+/)[1] === "b" ? "black" : "white");
            setBoardOrientation(saved.boardOrientation === "black" ? "black" : "white");
            setEngineSide(saved.engineSide === "white" || saved.engineSide === "black" ? saved.engineSide : "off");
            setMoveRatings(
              Array.isArray(saved.moveRatings)
                ? saved.moveRatings.filter(
                    (item): item is MoveRating =>
                      Boolean(item && typeof item === "object" &&
                        "classification" in item &&
                        typeof (item as MoveRating).classification === "string")
                  )
                : []
            );
            setWhiteName(typeof saved.whiteName === "string" ? saved.whiteName : "Weiß");
            setBlackName(typeof saved.blackName === "string" ? saved.blackName : "Schwarz");
            setSavedGameId(typeof saved.savedGameId === "number" ? saved.savedGameId : null);
          }
        }
      }
    } catch {
      // Sitzungsspeicher darf gesperrt oder beschädigt sein; das Spiel bleibt benutzbar.
    } finally {
      setSessionRestored(true);
    }
  }, []);

  useEffect(() => {
    if (!sessionRestored) return;
    try {
      window.sessionStorage.setItem(SESSION_KEY, JSON.stringify({
        gameFen,
        positionHistory,
        moveHistory,
        boardOrientation,
        engineSide,
        moveRatings,
        whiteName,
        blackName,
        savedGameId,
      }));
    } catch {
      // Bei gesperrtem Speicher bleibt die Partie bis zum Verlassen der Seite im Arbeitsspeicher.
    }
  }, [sessionRestored, gameFen, positionHistory, moveHistory, boardOrientation, engineSide, moveRatings, whiteName, blackName, savedGameId]);

  function clearBoardSelection() {
    setSelectedSquare(null);
    setLegalTargets([]);
  }

  function clearMoveExplanations() {
    explanationRequestRef.current += 1;
    setMoveExplanations({});
    setExpandedExplanationIndex(null);
    setExplainingMoveIndex(null);
    setExplanationError("");
  }

  function recordPosition(nextChess: Chess, san: string) {
    ratingRequestRef.current += 1;
    ratingAbortRef.current?.abort();
    ratingAbortRef.current = null;
    setRatingLoading(false);
    const nextFen = nextChess.fen();
    setGameFen(nextFen);
    setFenDraft(nextFen);
    setPositionHistory((current) => [...current, nextFen]);
    setMoveHistory((current) => [...current, san]);
    setRatingError("");
    clearMoveExplanations();
    setSavedGameId(null);
    setSaveError("");
    setAnalysis(null);
    setHint(null);
    setAnalysisError("");
    setEngineError("");
    setStatusMessage("");
    setPendingPromotion(null);
    clearBoardSelection();
  }

  function executeMove(from: Square, to: Square, promotion?: "q" | "r" | "b" | "n"): boolean {
    if (editorMode || engineThinking || savingGame) return false;
    try {
      const chess = new Chess(gameFen);
      const movingPiece = chess.get(from);
      const isPromotion =
        movingPiece?.type === "p" && (to[1] === "1" || to[1] === "8");

      if (isPromotion && !promotion) {
        setPendingPromotion({ from, to });
        clearBoardSelection();
        return false;
      }

      const move = chess.move({
        from,
        to,
        ...(isPromotion && promotion ? { promotion } : {}),
      });
      if (!move) return false;
      setPendingPromotion(null);
      recordPosition(chess, move.san);
      return true;
    } catch {
      return false;
    }
  }

  function handlePieceDrop({ sourceSquare, targetSquare }: PieceDropHandlerArgs): boolean {
    if (!targetSquare || engineThinking || savingGame || pendingPromotion) return false;
    if (editorMode) {
      const piece = editorSquares[sourceSquare];
      if (!piece) return false;
      setEditorSquares((current) => {
        const next = { ...current };
        delete next[sourceSquare];
        next[targetSquare] = piece;
        return next;
      });
      return true;
    }
    return executeMove(sourceSquare as Square, targetSquare as Square);
  }

  function handleSquareClick({ square }: SquareHandlerArgs) {
    if (engineThinking || savingGame || pendingPromotion) return;
    const clickedSquare = square as Square;

    if (editorMode) {
      if (editorSelection === "erase") {
        setEditorSquares((current) => {
          const next = { ...current };
          delete next[square];
          return next;
        });
      } else if (editorSelection) {
        setEditorSquares((current) => ({ ...current, [square]: editorSelection }));
      } else {
        const piece = editorSquares[square];
        if (piece) setEditorSelection(piece);
      }
      return;
    }

    try {
      const chess = new Chess(gameFen);
      if (selectedSquare === square) {
        clearBoardSelection();
        return;
      }

      if (selectedSquare) {
        const selectedMoves = chess.moves({ square: selectedSquare, verbose: true });
        if (selectedMoves.some((move) => move.to === clickedSquare)) {
          if (executeMove(selectedSquare, clickedSquare)) return;
        }
      }

      const piece = chess.get(clickedSquare);
      if (piece && piece.color === chess.turn()) {
        const moves = chess.moves({ square: clickedSquare, verbose: true });
        setSelectedSquare(clickedSquare);
        setLegalTargets(moves.map((move) => move.to as Square));
      } else {
        clearBoardSelection();
      }
    } catch {
      clearBoardSelection();
    }
  }

  function startEditor() {
    setPendingPromotion(null);
    setEditorSquares(parseFenPieces(gameFen));
    setEditorTurn(gameFen.split(/\s+/)[1] === "b" ? "black" : "white");
    setEditorSelection(null);
    setEditorMode(true);
    setHint(null);
    setAnalysis(null);
    setAnalysisLoading(false);
    setEngineThinking(false);
    clearBoardSelection();
  }

  function acceptEditorPosition() {
    try {
      const chess = new Chess(editorFen);
      setPendingPromotion(null);
      const nextFen = chess.fen();
      setGameFen(nextFen);
      setFenDraft(nextFen);
      setPositionHistory([nextFen]);
      setMoveHistory([]);
      setMoveRatings([]);
      setRatingError("");
      clearMoveExplanations();
      setSavedGameId(null);
      setSaveError("");
      setEditorMode(false);
      setEditorSelection(null);
      setHint(null);
      setAnalysis(null);
      setStatusMessage("Die neue Stellung ist übernommen.");
      setAnalysisError("");
      setEngineError("");
      engineAttemptedKeyRef.current = null;
      clearBoardSelection();
    } catch (error) {
      setStatusMessage(
        error instanceof Error
          ? "Diese Stellung ist noch ungültig: " + error.message
          : "Diese Stellung ist noch ungültig."
      );
    }
  }

  function loadFenDraft() {
    try {
      const chess = new Chess(fenDraft.trim());
      setPendingPromotion(null);
      const nextFen = chess.fen();
      setGameFen(nextFen);
      setFenDraft(nextFen);
      setPositionHistory([nextFen]);
      setMoveHistory([]);
      setMoveRatings([]);
      setRatingError("");
      clearMoveExplanations();
      setSavedGameId(null);
      setSaveError("");
      setEditorSquares(parseFenPieces(nextFen));
      setEditorTurn(nextFen.split(/\s+/)[1] === "b" ? "black" : "white");
      setEditorMode(false);
      setAnalysis(null);
      setHint(null);
      setStatusMessage("FEN-Stellung geladen.");
      setAnalysisError("");
      setEngineError("");
      engineAttemptedKeyRef.current = null;
      clearBoardSelection();
    } catch (error) {
      setStatusMessage(
        error instanceof Error
          ? "FEN konnte nicht geladen werden: " + error.message
          : "FEN konnte nicht geladen werden."
      );
    }
  }

  function resetGame() {
    setPendingPromotion(null);
    setGameFen(START_FEN);
    setFenDraft(START_FEN);
    setPositionHistory([START_FEN]);
    setMoveHistory([]);
    setMoveRatings([]);
    setRatingError("");
    clearMoveExplanations();
    setSavedGameId(null);
    setSaveError("");
    setEditorMode(false);
    setEditorSquares(parseFenPieces(START_FEN));
    setEditorTurn("white");
    setEditorSelection(null);
    setHint(null);
    setAnalysis(null);
    setAnalysisError("");
    setEngineError("");
    setStatusMessage("Neue Partie begonnen.");
    clearBoardSelection();
    engineAttemptedKeyRef.current = null;
  }

  function undoMove() {
    if (editorMode || positionHistory.length <= 1 || engineThinking || savingGame || pendingPromotion) return;

    let pliesToUndo = 1;
    const onePlyBackFen = positionHistory[positionHistory.length - 2];
    if (engineSide !== "off" && positionHistory.length >= 3) {
      try {
        const onePlyBack = new Chess(onePlyBackFen);
        const engineWouldBeNext =
          (engineSide === "white" && onePlyBack.turn() === "w") ||
          (engineSide === "black" && onePlyBack.turn() === "b");
        if (engineWouldBeNext) pliesToUndo = 2;
      } catch {
        pliesToUndo = 1;
      }
    }

    const nextHistory = positionHistory.slice(0, -pliesToUndo);
    const previousFen = nextHistory[nextHistory.length - 1];
    setPositionHistory(nextHistory);
    setGameFen(previousFen);
    setFenDraft(previousFen);
    setMoveHistory((current) => current.slice(0, -pliesToUndo));
    setMoveRatings((current) => current.slice(0, nextHistory.length - 1));
    setRatingError("");
    clearMoveExplanations();
    setSavedGameId(null);
    setSaveError("");
    setAnalysis(null);
    setHint(null);
    setStatusMessage("");
    engineAttemptedKeyRef.current = null;
    clearBoardSelection();
  }

  async function rateMoves() {
    if (editorMode || engineThinking || savingGame || pendingPromotion || moveHistory.length === 0) return;
    const requestId = ++ratingRequestRef.current;
    ratingAbortRef.current?.abort();
    const controller = new AbortController();
    ratingAbortRef.current = controller;
    const requestedPositions = [...positionHistory];
    const requestedMoves = [...moveHistory];
    const requestedSettings = { ...settings };
    const settingsKey = JSON.stringify(requestedSettings);
    const settingsChanged = ratingSettingsKeyRef.current !== settingsKey;
    const startIndex = settingsChanged
      ? 0
      : Math.min(moveRatings.length, requestedMoves.length - 1);
    ratingSettingsKeyRef.current = settingsKey;
    const positionsToRate = requestedPositions.slice(startIndex);
    const movesToRate = requestedMoves.slice(startIndex);
    setRatingLoading(true);
    setRatingError("");
    setStatusMessage("");
    try {
      const movesUci = movesToRate.map((san, index) =>
        uciForMove(positionsToRate[index], san)
      );
      const response = await fetch(API + "/api/analyze/sequence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        signal: controller.signal,
        body: JSON.stringify({
          fens: positionsToRate,
          moves_uci: movesUci,
          ...requestedSettings,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail =
          payload && typeof payload === "object" && "detail" in payload
            ? (payload as { detail: unknown }).detail
            : null;
        throw new Error(typeof detail === "string" ? detail : "Die Zugfolge konnte nicht bewertet werden.");
      }

      const result = payload as {
        positions: SequencePosition[];
        move_ratings: MoveRating[];
      };
      if (
        !Array.isArray(result.positions) ||
        result.positions.length !== positionsToRate.length ||
        !Array.isArray(result.move_ratings) ||
        result.move_ratings.length !== movesToRate.length
      ) {
        throw new Error("Stockfish lieferte keine vollständige Zugbewertung.");
      }

      const ratings = result.move_ratings.map((rating) => ({
        ...rating,
        label: classificationLabel(rating.classification),
      }));
      if (requestId !== ratingRequestRef.current) return;
      setMoveRatings([...moveRatings.slice(0, startIndex), ...ratings]);
      setMoveExplanations((current) => {
        const next = { ...current };
        ratings.forEach((rating, index) => {
          const moveIndex = startIndex + index;
          if (rating.explanation?.trim()) {
            next[moveIndex] = rating.explanation;
          } else {
            delete next[moveIndex];
          }
        });
        return next;
      });
      setStatusMessage("Die Züge wurden mit derselben Klassifikation wie in der Partieanalyse bewertet.");
    } catch (error) {
      if (requestId === ratingRequestRef.current && !(error instanceof DOMException && error.name === "AbortError")) {
        setRatingError(error instanceof Error ? error.message : "Die Zugbewertung ist fehlgeschlagen.");
      }
    } finally {
      if (requestId === ratingRequestRef.current) {
        setRatingLoading(false);
        ratingAbortRef.current = null;
      }
    }
  }

  async function explainSandboxMove(index: number) {
    if (expandedExplanationIndex === index) {
      setExpandedExplanationIndex(null);
      return;
    }

    setExpandedExplanationIndex(index);
    setExplanationError("");
    const cached = moveExplanations[index] ?? moveRatings[index]?.explanation ?? null;
    if (cached) {
      setMoveExplanations((current) => ({ ...current, [index]: cached }));
      return;
    }
    if (
      explainingMoveIndex !== null ||
      ratingLoading ||
      engineThinking ||
      savingGame ||
      editorMode
    ) {
      return;
    }

    const beforeFen = positionHistory[index];
    const afterFen = positionHistory[index + 1];
    const san = moveHistory[index];
    if (!beforeFen || !afterFen || !san) {
      setExplanationError("Für diesen Zug liegt keine vollständige Stellungsfolge vor.");
      return;
    }

    const requestId = ++explanationRequestRef.current;
    setExplainingMoveIndex(index);
    try {
      const response = await fetch(API + "/api/analyze/sequence", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({
          fens: [beforeFen, afterFen],
          moves_uci: [uciForMove(beforeFen, san)],
          ...settings,
        }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail =
          payload && typeof payload === "object" && "detail" in payload
            ? (payload as { detail: unknown }).detail
            : null;
        throw new Error(
          typeof detail === "string"
            ? detail
            : "Stockfish konnte den Zug nicht erklären."
        );
      }

      const result = payload as {
        positions: SequencePosition[];
        move_ratings: MoveRating[];
      };
      if (
        !Array.isArray(result.positions) ||
        result.positions.length !== 2 ||
        !Array.isArray(result.move_ratings) ||
        result.move_ratings.length !== 1
      ) {
        throw new Error("Stockfish lieferte keine vollständige Analyse für diesen Zug.");
      }

      if (requestId !== explanationRequestRef.current) return;
      const explanation = buildSandboxMoveExplanation(
        san,
        result.positions[0],
        result.positions[1],
        {
          ...result.move_ratings[0],
          label: classificationLabel(result.move_ratings[0].classification),
        }
      );
      setMoveExplanations((current) => ({ ...current, [index]: explanation }));
    } catch (error) {
      if (requestId === explanationRequestRef.current) {
        setExplanationError(
          error instanceof Error
            ? error.message
            : "Die Zugerklärung ist fehlgeschlagen."
        );
      }
    } finally {
      if (requestId === explanationRequestRef.current) {
        setExplainingMoveIndex(null);
      }
    }
  }

  function buildSandboxPgn(): string {
    const initialFen = positionHistory[0] ?? START_FEN;
    const board = new Chess(initialFen);
    const tokens: string[] = [];
    moveHistory.forEach((san, index) => {
      const sideToMove = board.turn();
      const moveNumber = board.moveNumber();
      const move = board.move(san);
      if (!move) throw new Error("Der Partieverlauf enthält einen ungültigen Zug.");
      if (sideToMove === "w") tokens.push(String(moveNumber) + ".");
      else if (index === 0) tokens.push(String(moveNumber) + "...");
      tokens.push(move.san);
    });

    const finalBoard = new Chess(gameFen);
    let result = "*";
    let termination = "unterminated";
    if (finalBoard.isCheckmate()) {
      result = finalBoard.turn() === "w" ? "0-1" : "1-0";
      termination = "normal";
    } else if (finalBoard.isDraw()) {
      result = "1/2-1/2";
      termination = "normal";
    }

    const safeHeader = (value: string) => value.replace(/\\/g, " ").replace(/"/g, "'").replace(/[\r\n]/g, " ").trim();
    const date = new Date().toISOString().slice(0, 10).replace(/-/g, ".");
    const headers = [
      '[Event "AuditChess Sandbox"]',
      '[Site "AuditChess"]',
      '[Date "' + date + '"]',
      '[Round "-"]',
      '[White "' + safeHeader(whiteName) + '"]',
      '[Black "' + safeHeader(blackName) + '"]',
      '[Result "' + result + '"]',
      '[PlyCount "' + moveHistory.length + '"]',
      '[Termination "' + termination + '"]',
    ];
    if (initialFen !== START_FEN) {
      headers.push('[SetUp "1"]');
      headers.push('[FEN "' + safeHeader(initialFen) + '"]');
    }
    return headers.join("\n") + "\n\n" + tokens.join(" ") + (tokens.length ? " " : "") + result;
  }

  async function saveGamePermanently() {
    if (savingGame || ratingLoading || engineThinking || pendingPromotion || savedGameId !== null || moveHistory.length === 0) return;
    setSavingGame(true);
    setSaveError("");
    setStatusMessage("");
    try {
      const pgn_text = buildSandboxPgn();
      const response = await fetch(API + "/api/games/sandbox", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        cache: "no-store",
        body: JSON.stringify({ white: whiteName.trim(), black: blackName.trim(), pgn_text }),
      });
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail =
          payload && typeof payload === "object" && "detail" in payload
            ? (payload as { detail: unknown }).detail
            : null;
        throw new Error(typeof detail === "string" ? detail : "Die Partie konnte nicht gespeichert werden.");
      }
      const saved = payload as { id: number; status: string; message?: string };
      setSavedGameId(saved.id);
      setStatusMessage("Partie dauerhaft als #" + saved.id + " gespeichert. " + (saved.message ?? ""));
    } catch (error) {
      setSaveError(error instanceof Error ? error.message : "Die Partie konnte nicht gespeichert werden.");
    } finally {
      setSavingGame(false);
    }
  }

  function completePromotion(promotion: "q" | "r" | "b" | "n") {
    const pending = pendingPromotion;
    if (!pending) return;
    setPendingPromotion(null);
    if (!executeMove(pending.from, pending.to, promotion)) {
      setStatusMessage("Die Umwandlung konnte nicht ausgeführt werden. Bitte prüfe die Stellung.");
    }
  }

  async function getBestMoveTip() {
    if (editorMode || hintLoading || engineThinking) return;
    setHintLoading(true);
    setStatusMessage("");
    try {
      const result = await requestPositionAnalysis(gameFen, settings);
      setHint(result);
      if (!result.best_move_uci) setStatusMessage("In dieser Stellung ist kein Zug mehr möglich.");
    } catch (error) {
      setStatusMessage(
        error instanceof Error ? error.message : "Der Zugtipp konnte nicht geladen werden."
      );
    } finally {
      setHintLoading(false);
    }
  }

  useEffect(() => {
    if (editorMode) return;

    let chess: Chess;
    try {
      chess = new Chess(gameFen);
    } catch {
      return;
    }

    if (chess.isGameOver()) {
      setEngineThinking(false);
      setAnalysisLoading(false);
      return;
    }

    const isEngineTurn =
      engineSide !== "off" &&
      ((engineSide === "white" && chess.turn() === "w") ||
        (engineSide === "black" && chess.turn() === "b"));
    const engineKey = gameFen + "|" + engineSide;
    const shouldEngineMove =
      isEngineTurn && engineAttemptedKeyRef.current !== engineKey;

    if (!shouldEngineMove && !analysisEnabled) {
      setEngineThinking(false);
      setAnalysisLoading(false);
      return;
    }

    const controller = new AbortController();
    let active = true;
    setEngineThinking(shouldEngineMove);
    setAnalysisLoading(analysisEnabled);
    setAnalysisError("");
    if (shouldEngineMove) setEngineError("");

    async function runPositionRequest() {
      try {
        const result = await requestPositionAnalysis(
          gameFen,
          { ...settings, multipv: analysisEnabled ? multipv : 1 },
          controller.signal
        );
        if (!active) return;

        if (analysisEnabled) setAnalysis(result);

        if (shouldEngineMove) {
          const uci = result.best_move_uci;
          if (!uci || uci.length < 4) {
            engineAttemptedKeyRef.current = engineKey;
            setEngineError("Die Engine fand in dieser Stellung keinen zulässigen Zug.");
            return;
          }

          const engineChess = new Chess(gameFen);
          const promotion = uci.length > 4
            ? (uci[4] as "q" | "r" | "b" | "n")
            : undefined;
          const move = engineChess.move({
            from: uci.slice(0, 2) as Square,
            to: uci.slice(2, 4) as Square,
            ...(promotion ? { promotion } : {}),
          });
          if (!move) {
            engineAttemptedKeyRef.current = engineKey;
            setEngineError("Der Engine-Zug konnte nicht auf das Brett übertragen werden.");
            return;
          }

          engineAttemptedKeyRef.current = engineKey;
          recordPosition(engineChess, move.san);
          setStatusMessage("Engine spielte " + move.san + ".");
        }
      } catch (error) {
        if (!active || (error instanceof Error && error.name === "AbortError")) return;
        if (shouldEngineMove) {
          setEngineError(
            error instanceof Error ? error.message : "Der Engine-Zug ist fehlgeschlagen."
          );
        } else {
          setAnalysisError(
            error instanceof Error ? error.message : "Die Analyse ist fehlgeschlagen."
          );
        }
      } finally {
        if (active) {
          setEngineThinking(false);
          setAnalysisLoading(false);
        }
      }
    }

    void runPositionRequest();
    return () => {
      active = false;
      controller.abort();
    };
  }, [
    gameFen,
    engineSide,
    analysisEnabled,
    editorMode,
    limitMode,
    seconds,
    depth,
    nodes,
    multipv,
    engineRetry,
  ]);

  useEffect(() => {
    if (!analysisEnabled || editorMode || moveHistory.length === 0) return;
    void rateMoves();
    // Bei aktivierter Stellungsanalyse werden die bisherigen Züge automatisch
    // neu bewertet, sobald sich die Zugfolge oder die Suchbegrenzung ändert.
  }, [analysisEnabled, editorMode, positionHistory, moveHistory, limitMode, seconds, depth, nodes, multipv]);

  const currentTurn = (() => {
    try {
      return new Chess(boardFen).turn() === "w" ? "Weiß" : "Schwarz";
    } catch {
      return editorTurn === "white" ? "Weiß" : "Schwarz";
    }
  })();

  const gameStatus = (() => {
    if (editorMode) return "Stellungseditor";
    try {
      const chess = new Chess(gameFen);
      if (chess.isCheckmate()) return "Schachmatt – " + (chess.turn() === "w" ? "Schwarz" : "Weiß") + " gewinnt";
      if (chess.isStalemate()) return "Patt – Remis";
      if (chess.isDraw()) return "Remisstellung";
      if (chess.isCheck()) return currentTurn + " steht im Schach";
      return currentTurn + " am Zug";
    } catch {
      return "Stellung prüfen";
    }
  })();

  const shownAnalysis = analysis?.fen === gameFen ? analysis : null;
  const shownHint = hint?.fen === gameFen ? hint : null;
  const hintFrom = shownHint?.best_move_uci?.slice(0, 2);
  const hintTo = shownHint?.best_move_uci?.slice(2, 4);
  const lastRatedMove = (() => {
    if (moveRatings.length === 0 || moveRatings.length !== moveHistory.length) return null;
    try {
      const replay = new Chess(START_FEN);
      let destination: Square | null = null;
      for (const san of moveHistory) {
        const move = replay.move(san);
        if (!move) return null;
        destination = move.to;
      }
      return destination ? { square: destination, rating: moveRatings[moveRatings.length - 1] } : null;
    } catch {
      return null;
    }
  })();

  return (
    <main className="min-h-screen bg-gradient-to-b from-[#0b1423] via-[#080d18] to-[#070b14] text-slate-100">
      <header className="border-b border-slate-800 bg-[#0c1422]">
        <div className="mx-auto flex max-w-[1440px] items-center justify-between gap-4 px-4 py-5 sm:px-6">
          <div>
            <div className="text-xs font-bold tracking-[0.3em] text-emerald-400">
              AUDITCHESS · FREIES SPIEL
            </div>
            <h1 className="mt-1 text-2xl font-bold tracking-tight">Sandbox</h1>
          </div>
          <Link
            href="/"
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:border-emerald-700 hover:text-emerald-300"
          >
            Zurück zu AuditChess
          </Link>
        </div>
      </header>

      <div className="mx-auto max-w-[1440px] space-y-5 px-4 py-6 sm:px-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-lg font-semibold">Freie Schachstellung</h2>
            <p className="mt-1 text-sm text-slate-500">
              Spiele beide Farben selbst, lass Stockfish antworten oder untersuche beliebige Stellungen.
            </p>
          </div>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={undoMove}
              disabled={positionHistory.length <= 1 || editorMode || engineThinking || ratingLoading || savingGame}
              className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:border-slate-500 disabled:opacity-40"
            >
              Zug zurücknehmen
            </button>
            <button
              type="button"
              onClick={() => setBoardOrientation((current) => current === "white" ? "black" : "white")}
              className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:border-slate-500"
            >
              Brett drehen
            </button>
            <button
              type="button"
              onClick={resetGame}
              disabled={ratingLoading || savingGame}
              className="rounded-lg border border-slate-700 px-3 py-2 text-sm text-slate-300 hover:border-slate-500 disabled:opacity-40"
            >
              Neue Partie
            </button>
          </div>
        </div>

        <div className="grid items-start gap-5 xl:grid-cols-[minmax(0,1.15fr)_minmax(350px,0.85fr)]">
          <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-3 sm:p-5">
            <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <span className={"h-2.5 w-2.5 rounded-full " + (editorMode ? "bg-amber-400" : engineThinking ? "bg-sky-400" : "bg-emerald-400")} />
                <span className="text-sm font-semibold text-slate-200">{gameStatus}</span>
              </div>
              <span className="text-xs text-slate-500">{moveHistory.length} Halbzüge</span>
            </div>

            <div className="mx-auto grid w-full max-w-[680px] grid-cols-[30px_minmax(0,1fr)] items-stretch gap-2">
              <div className="flex min-h-full flex-col items-center gap-1">
                <span className="text-[10px] font-mono font-semibold text-slate-300">
                  {shownAnalysis || shownHint ? formatEvaluation(shownAnalysis ?? shownHint!) : "–"}
                </span>
                <div className="relative min-h-0 flex-1 w-5 overflow-hidden rounded-sm border border-slate-600 bg-slate-950" aria-label="Stellungsbewertung" title="Weißer Vorteil">
                  <div
                    className={"absolute left-0 right-0 bg-slate-100 " + (boardOrientation === "white" ? "bottom-0" : "top-0")}
                    style={{ height: evaluationWhitePercent(
                      (shownAnalysis ?? shownHint)?.evaluation_cp_white ?? null,
                      (shownAnalysis ?? shownHint)?.mate_white ?? null
                    ) + "%" }}
                  />
                </div>
              </div>
              <div className="min-w-0">
              <Chessboard
                options={{
                  position: boardFen,
                  boardOrientation,
                  allowDragging: editorMode || (!engineThinking && !savingGame && !pendingPromotion && !new Chess(gameFen).isGameOver()),
                  showNotation: true,
                  onPieceDrop: handlePieceDrop,
                  onSquareClick: handleSquareClick,
                  squareRenderer: ({ square, children }) => (
                    <div className="relative h-full w-full">
                      {children}
                      {!editorMode &&
                        lastRatedMove?.square === square &&
                        moveIconFile(lastRatedMove.rating.classification) && (
                          <Image
                            src={`/move-icons/${moveIconFile(lastRatedMove.rating.classification)}.png`}
                            alt={lastRatedMove.rating.label}
                            title={lastRatedMove.rating.label}
                            width={28}
                            height={28}
                            sizes="28px"
                            className="pointer-events-none absolute right-0.5 top-0.5 z-20 h-5 w-5 object-contain drop-shadow-lg sm:h-7 sm:w-7"
                          />
                        )}
                      {!editorMode && square === selectedSquare && (
                        <span className="pointer-events-none absolute inset-1 z-10 rounded-md ring-4 ring-amber-400/90" />
                      )}
                      {!editorMode && legalTargets.includes(square as Square) && (
                        <span className={"pointer-events-none absolute z-10 rounded-full " + (
                          boardPieces[square]
                            ? "inset-1 border-4 border-emerald-400/80"
                            : "left-1/2 top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 bg-emerald-500/70"
                        )} />
                      )}
                      {!editorMode && (square === hintFrom || square === hintTo) && (
                        <span className={"pointer-events-none absolute inset-1 z-10 rounded-md border-4 " + (
                          square === hintFrom ? "border-amber-300/90" : "border-emerald-300/90"
                        )} />
                      )}
                    </div>
                  ),
                }}
              />
              </div>
            </div>

            {pendingPromotion && !editorMode && (
              <div className="mx-auto mt-4 max-w-[680px] rounded-xl border border-amber-700/70 bg-amber-950/30 p-4">
                <h3 className="text-sm font-semibold text-amber-200">Bauernumwandlung</h3>
                <p className="mt-1 text-xs text-slate-300">
                  Dein Bauer erreicht die letzte Reihe. Welche Figur soll daraus werden?
                </p>
                <div className="mt-3 grid grid-cols-4 gap-2">
                  {(["q", "r", "b", "n"] as const).map((piece) => {
                    const isWhite = new Chess(gameFen).turn() === "w";
                    const glyph = PIECE_GLYPHS[isWhite ? piece.toUpperCase() : piece];
                    const label = { q: "Dame", r: "Turm", b: "Läufer", n: "Springer" }[piece];
                    return (
                      <button
                        key={piece}
                        type="button"
                        onClick={() => completePromotion(piece)}
                        className="flex flex-col items-center justify-center rounded-lg border border-slate-700 bg-slate-900 px-2 py-3 text-slate-100 transition hover:border-emerald-500 hover:bg-emerald-950/40"
                      >
                        <span className="text-3xl leading-none">{glyph}</span>
                        <span className="mt-2 text-xs font-semibold">{label}</span>
                      </button>
                    );
                  })}
                </div>
                <button
                  type="button"
                  onClick={() => setPendingPromotion(null)}
                  className="mt-3 text-xs text-slate-400 underline hover:text-white"
                >
                  Umwandlungszug abbrechen
                </button>
              </div>
            )}

            {editorMode && (
              <div className="mx-auto mt-4 max-w-[680px] space-y-4 rounded-xl border border-amber-800/60 bg-amber-950/20 p-4">
                <div>
                  <h3 className="text-sm font-semibold text-amber-200">Figuren frei aufstellen</h3>
                  <p className="mt-1 text-xs leading-5 text-slate-400">
                    Wähle eine Figur und setze sie durch Anklicken auf ein Feld. Mit „Entfernen“ leerst Du Felder; vorhandene Figuren lassen sich auch verschieben.
                  </p>
                </div>

                <div className="space-y-2">
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Weiße Figuren</div>
                  <div className="flex flex-wrap gap-2">
                    {WHITE_PIECES.map((piece) => (
                      <button
                        key={piece}
                        type="button"
                        title={pieceLabel(piece)}
                        aria-pressed={editorSelection === piece}
                        onClick={() => setEditorSelection(piece)}
                        className={"flex h-10 w-10 items-center justify-center rounded-lg border text-2xl " + (
                          editorSelection === piece ? "border-amber-400 bg-amber-900/40" : "border-slate-700 bg-slate-900 hover:border-slate-500"
                        )}
                      >
                        {PIECE_GLYPHS[piece]}
                      </button>
                    ))}
                  </div>
                  <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500">Schwarze Figuren</div>
                  <div className="flex flex-wrap gap-2">
                    {BLACK_PIECES.map((piece) => (
                      <button
                        key={piece}
                        type="button"
                        title={pieceLabel(piece)}
                        aria-pressed={editorSelection === piece}
                        onClick={() => setEditorSelection(piece)}
                        className={"flex h-10 w-10 items-center justify-center rounded-lg border text-2xl " + (
                          editorSelection === piece ? "border-amber-400 bg-amber-900/40" : "border-slate-700 bg-slate-900 hover:border-slate-500"
                        )}
                      >
                        {PIECE_GLYPHS[piece]}
                      </button>
                    ))}
                    <button
                      type="button"
                      aria-pressed={editorSelection === "erase"}
                      onClick={() => setEditorSelection("erase")}
                      className={"rounded-lg border px-3 text-xs " + (
                        editorSelection === "erase" ? "border-rose-400 bg-rose-950/40 text-rose-200" : "border-slate-700 bg-slate-900 text-slate-300"
                      )}
                    >
                      Entfernen
                    </button>
                  </div>
                  {editorSelection && (
                    <p className="text-xs text-amber-200">
                      Ausgewählt: {editorSelection === "erase" ? "Feld leeren" : pieceLabel(editorSelection)}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <span className="mr-1 text-xs text-slate-400">Am Zug:</span>
                  <button
                    type="button"
                    onClick={() => setEditorTurn("white")}
                    className={"rounded-lg border px-3 py-2 text-xs " + (
                      editorTurn === "white" ? "border-emerald-500 bg-emerald-950/40 text-emerald-200" : "border-slate-700 text-slate-400"
                    )}
                  >
                    Weiß
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditorTurn("black")}
                    className={"rounded-lg border px-3 py-2 text-xs " + (
                      editorTurn === "black" ? "border-emerald-500 bg-emerald-950/40 text-emerald-200" : "border-slate-700 text-slate-400"
                    )}
                  >
                    Schwarz
                  </button>
                  <button
                    type="button"
                    onClick={() => setEditorSquares({})}
                    className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300"
                  >
                    Brett leeren
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEditorSquares(parseFenPieces(START_FEN));
                      setEditorTurn("white");
                      setEditorSelection(null);
                    }}
                    className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300"
                  >
                    Ausgangsstellung
                  </button>
                </div>

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    onClick={acceptEditorPosition}
                    className="rounded-lg bg-emerald-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-600"
                  >
                    Stellung übernehmen
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setEditorMode(false);
                      setEditorSelection(null);
                    }}
                    className="rounded-lg border border-slate-700 px-4 py-2.5 text-sm text-slate-300"
                  >
                    Abbrechen
                  </button>
                </div>
              </div>
            )}

            {!editorMode && (
              <div className="mx-auto mt-4 max-w-[680px] rounded-xl border border-slate-800 bg-slate-950/60 p-3">
                <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                  <h3 className="text-sm font-semibold">Partieverlauf</h3>
                  <span className="text-[10px] text-slate-500">Züge: {moveHistory.length}</span>
                </div>
                {moveHistory.length === 0 ? (
                  <p className="text-xs text-slate-500">Noch keine Züge gespielt.</p>
                ) : (
                  <>
                  <div className="flex max-h-64 flex-wrap items-start gap-2 overflow-y-auto">
                    {moveHistory.map((san, index) => {
                      const rating = moveRatings[index];
                      const isExpanded = expandedExplanationIndex === index;
                      return (
                        <div key={String(index) + "-" + san} className="flex items-center gap-1 rounded-md border border-slate-800 bg-slate-900 px-2 py-1">
                          <span className="text-xs text-slate-300" title={rating?.label ?? "Noch nicht bewertet"}>
                            <span className="mr-1 text-slate-600">{Math.floor(index / 2) + 1}{index % 2 === 0 ? "." : "..."}</span>
                            {san}
                            {rating && moveIconFile(rating.classification) && (
                              <Image
                                src={`/move-icons/${moveIconFile(rating.classification)}.png`}
                                alt={rating.label}
                                title={rating.label}
                                width={18}
                                height={18}
                                sizes="18px"
                                className="ml-1 inline-block h-[18px] w-[18px] object-contain align-text-bottom"
                              />
                            )}
                          </span>
                          <button
                            type="button"
                            onClick={() => void explainSandboxMove(index)}
                            disabled={explainingMoveIndex !== null || ratingLoading || engineThinking || savingGame || editorMode}
                            className={"rounded px-1.5 py-0.5 text-[10px] transition disabled:opacity-40 " + (isExpanded ? "bg-emerald-900/60 text-emerald-300" : "text-slate-400 hover:bg-slate-800 hover:text-white")}
                            title="Diesen Zug mit Stockfish erklären"
                          >
                            {explainingMoveIndex === index ? "..." : isExpanded ? "Ausblenden" : "Erklären"}
                          </button>
                        </div>
                      );
                    })}
                  </div>
                  {expandedExplanationIndex !== null && (
                    <div className="mt-3 rounded-lg border border-slate-700 bg-slate-900/80 p-3">
                      <h4 className="text-xs font-semibold text-emerald-300">
                        Zug {Math.floor(expandedExplanationIndex / 2) + 1}{expandedExplanationIndex % 2 === 0 ? "." : "..."} {moveHistory[expandedExplanationIndex] ?? ""}
                      </h4>
                      {explainingMoveIndex === expandedExplanationIndex ? (
                        <p className="mt-2 text-xs text-slate-400">
                          Stockfish prüft die Stellung vor und nach diesem Zug ...
                        </p>
                      ) : moveExplanations[expandedExplanationIndex] ? (
                        <p className="mt-2 whitespace-pre-line text-xs leading-5 text-slate-200">
                          {moveExplanations[expandedExplanationIndex]}
                        </p>
                      ) : null}
                    </div>
                  )}
                  {explanationError && (
                    <p className="mt-2 text-xs text-red-300">{explanationError}</p>
                  )}
                  </>
                )}
                <div className="mt-3 flex flex-wrap items-center gap-2">
                  <button type="button" onClick={() => void rateMoves()} disabled={ratingLoading || engineThinking || savingGame || editorMode || moveHistory.length === 0} className="rounded-lg bg-slate-700 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-600 disabled:opacity-40">
                    {ratingLoading ? "Bewerte Zugfolge ..." : "Züge mit Symbolen bewerten"}
                  </button>
                  {ratingError && <span className="text-xs text-red-300">{ratingError}</span>}
                </div>
                {moveRatings.length > 0 && (
                  <div className="mt-2 flex flex-wrap gap-x-3 gap-y-1">
                    {[
                      ["best", "Bester Zug"],
                      ["excellent", "Ausgezeichnet"],
                      ["good", "Gut"],
                      ["inaccuracy", "Ungenau"],
                      ["mistake", "Fehler"],
                      ["blunder", "Patzer"],
                    ].map(([classification, label]) => (
                      <span key={classification} className="inline-flex items-center gap-1 text-[10px] text-slate-500">
                        <Image
                          src={`/move-icons/${moveIconFile(classification)}.png`}
                          alt=""
                          width={16}
                          height={16}
                          sizes="16px"
                          className="h-4 w-4 object-contain"
                        />
                        {label}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {statusMessage && (
              <p className="mx-auto mt-3 max-w-[680px] text-xs leading-5 text-amber-200">
                {statusMessage}
              </p>
            )}
          </section>

          <aside className="space-y-4">
            <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-5">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h3 className="font-semibold">Spieloptionen</h3>
                  <p className="mt-1 text-xs text-slate-500">Der Computer kann eine Farbe übernehmen.</p>
                </div>
                <span className="rounded-full border border-slate-700 px-2.5 py-1 text-[10px] text-slate-400">SANDBOX</span>
              </div>

              <label className="mt-4 block text-xs text-slate-400">
                Engine spielt
                <select
                  value={engineSide}
                  onChange={(event) => {
                    setEngineSide(event.target.value as EngineSide);
                    setEngineError("");
                    engineAttemptedKeyRef.current = null;
                    setEngineRetry((current) => current + 1);
                  }}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm text-white"
                >
                  <option value="off">Aus – beide Seiten selbst spielen</option>
                  <option value="white">Weiß</option>
                  <option value="black">Schwarz</option>
                </select>
              </label>

              <label className="mt-4 flex cursor-pointer items-center justify-between gap-3 rounded-xl border border-slate-700 bg-slate-950/70 p-3">
                <span>
                  <span className="block text-sm font-medium text-slate-200">Stellungsanalyse</span>
                  <span className="mt-0.5 block text-[11px] text-slate-500">Bewertung und Varianten nach jedem Zug</span>
                </span>
                <input
                  type="checkbox"
                  checked={analysisEnabled}
                  onChange={(event) => setAnalysisEnabled(event.target.checked)}
                  className="h-4 w-4 accent-emerald-500"
                />
              </label>

              <div className="mt-4 grid grid-cols-2 gap-2">
                <button
                  type="button"
                  onClick={() => void getBestMoveTip()}
                  disabled={editorMode || hintLoading || engineThinking}
                  className="rounded-lg bg-emerald-700 px-3 py-2.5 text-sm font-semibold text-white hover:bg-emerald-600 disabled:opacity-40"
                >
                  {hintLoading ? "Suche Zug ..." : "Besten Zug zeigen"}
                </button>
                <button
                  type="button"
                  onClick={startEditor}
                  disabled={engineThinking || ratingLoading || savingGame}
                  className="rounded-lg border border-slate-700 px-3 py-2.5 text-sm text-slate-200 hover:border-amber-600 disabled:opacity-40"
                >
                  Figuren aufstellen
                </button>
              </div>

              {engineThinking && (
                <p className="mt-3 text-xs text-sky-300">Stockfish berechnet seinen Zug ...</p>
              )}
              {engineError && (
                <div className="mt-3 rounded-lg border border-red-900/70 bg-red-950/30 p-3 text-xs text-red-300">
                  {engineError}
                  <button
                    type="button"
                    onClick={() => {
                      engineAttemptedKeyRef.current = null;
                      setEngineRetry((current) => current + 1);
                    }}
                    className="mt-2 block font-semibold text-red-200 underline"
                  >
                    Enginezug erneut versuchen
                  </button>
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-5">
              <div>
                <h3 className="font-semibold">Stockfish-Einstellungen</h3>
                <p className="mt-1 text-xs text-slate-500">Gelten für Zugtipps, Analyse und Engine-Züge.</p>
              </div>
              <label className="mt-4 block text-xs text-slate-400">
                Suchbegrenzung
                <select
                  value={limitMode}
                  onChange={(event) => setLimitMode(event.target.value as LimitMode)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                >
                  <option value="time">Denkzeit</option>
                  <option value="depth">Tiefe</option>
                  <option value="nodes">Knotenzahl</option>
                </select>
              </label>
              {limitMode === "time" && (
                <label className="mt-3 block text-xs text-slate-400">
                  Sekunden
                  <input type="number" min="0.1" max="30" step="0.1" value={seconds}
                    onChange={(event) => setSeconds(Math.max(0.1, Math.min(30, Number(event.target.value) || 0.1)))}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" />
                </label>
              )}
              {limitMode === "depth" && (
                <label className="mt-3 block text-xs text-slate-400">
                  Maximale Tiefe
                  <input type="number" min="1" max="60" step="1" value={depth}
                    onChange={(event) => setDepth(Math.max(1, Math.min(60, Number(event.target.value) || 1)))}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" />
                </label>
              )}
              {limitMode === "nodes" && (
                <label className="mt-3 block text-xs text-slate-400">
                  Maximale Knotenzahl
                  <input type="number" min="10000" max="100000000" step="10000" value={nodes}
                    onChange={(event) => setNodes(Math.max(10000, Math.min(100000000, Number(event.target.value) || 10000)))}
                    className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" />
                </label>
              )}
              <label className="mt-3 block text-xs text-slate-400">
                Varianten anzeigen
                <select value={multipv} onChange={(event) => setMultipv(Number(event.target.value))}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white">
                  <option value={1}>1</option>
                  <option value={2}>2</option>
                  <option value={3}>3</option>
                </select>
              </label>
            </section>

            {(shownHint || hintLoading) && (
              <section className="rounded-2xl border border-emerald-900/70 bg-emerald-950/20 p-5">
                <h3 className="font-semibold text-emerald-200">Zugtipp</h3>
                {hintLoading ? (
                  <p className="mt-2 text-xs text-slate-400">Stockfish untersucht die Stellung ...</p>
                ) : shownHint ? (
                  <>
                    <div className="mt-3 flex items-center justify-between gap-3">
                      <span className="text-lg font-bold text-white">{shownHint.best_move_san ?? "Kein Zug"}</span>
                      <span className="font-mono text-sm text-emerald-200">{formatEvaluation(shownHint)}</span>
                    </div>
                    {shownHint.pv_san && <p className="mt-2 text-xs leading-5 text-slate-300">{shownHint.pv_san}</p>}
                    <p className="mt-2 text-[10px] text-slate-500">
                      Tiefe {shownHint.depth ?? "–"} · {shownHint.nodes?.toLocaleString("de-DE") ?? "–"} Knoten
                    </p>
                  </>
                ) : null}
              </section>
            )}

            {analysisEnabled && (
              <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-5">
                <div className="flex items-center justify-between gap-3">
                  <h3 className="font-semibold">Stellungsanalyse</h3>
                  {analysisLoading && <span className="text-[10px] text-sky-300">Berechnet ...</span>}
                </div>
                {analysisError && <p className="mt-2 text-xs text-red-300">{analysisError}</p>}
                {shownAnalysis ? (
                  <>
                    <div className="mt-3 flex items-center justify-between gap-3">
                      <span className="text-xl font-bold">{formatEvaluation(shownAnalysis)}</span>
                      <span className="text-[10px] text-slate-500">aus Sicht von Weiß</span>
                    </div>
                    <div className="mt-3 space-y-2">
                      {shownAnalysis.lines.map((line) => (
                        <div key={line.rank} className="rounded-lg border border-slate-700 bg-slate-950/70 p-3">
                          <div className="flex items-center justify-between gap-3">
                            <span className="text-xs font-semibold text-emerald-300">
                              {line.rank}. {line.best_move_san ?? "–"}
                            </span>
                            <span className="font-mono text-xs text-slate-300">{formatEvaluation(line)}</span>
                          </div>
                          {line.pv_san && <p className="mt-2 text-xs leading-5 text-slate-400">{line.pv_san}</p>}
                        </div>
                      ))}
                    </div>
                    <p className="mt-3 text-[10px] text-slate-500">
                      Tiefe {shownAnalysis.depth ?? "–"} · {shownAnalysis.nodes?.toLocaleString("de-DE") ?? "–"} Knoten
                    </p>
                  </>
                ) : !analysisLoading && !analysisError ? (
                  <p className="mt-2 text-xs text-slate-500">Noch keine Auswertung für diese Stellung vorhanden.</p>
                ) : null}
              </section>
            )}

            <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-5">
              <h3 className="font-semibold">Partie dauerhaft speichern</h3>
              <p className="mt-1 text-xs leading-5 text-slate-500">
                Erst nach Deinem ausdrücklichen Speichern wird die Partie in die Datenbank aufgenommen und zur vollständigen Analyse eingereiht.
              </p>
              <div className="mt-3 grid grid-cols-2 gap-2">
                <label className="text-xs text-slate-400">
                  Weiß
                  <input value={whiteName} onChange={(event) => { setWhiteName(event.target.value); setSaveError(""); }} maxLength={120} className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" />
                </label>
                <label className="text-xs text-slate-400">
                  Schwarz
                  <input value={blackName} onChange={(event) => { setBlackName(event.target.value); setSaveError(""); }} maxLength={120} className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white" />
                </label>
              </div>
              <button type="button" onClick={() => void saveGamePermanently()} disabled={savingGame || ratingLoading || engineThinking || savedGameId !== null || moveHistory.length === 0 || !whiteName.trim() || !blackName.trim()} className="mt-3 w-full rounded-lg bg-emerald-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-emerald-600 disabled:cursor-not-allowed disabled:opacity-40">
                {savingGame ? "Speichere Partie ..." : savedGameId !== null ? "Bereits gespeichert als #" + savedGameId : "Partie dauerhaft aufnehmen"}
              </button>
              {saveError && <p className="mt-2 text-xs text-red-300">{saveError}</p>}
            </section>
          </aside>
        </div>

        <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-4 sm:p-5">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div>
              <h3 className="font-semibold">Stellung als FEN</h3>
              <p className="mt-1 text-xs text-slate-500">Eine Stellung laden oder die gegenwärtige FEN kopieren.</p>
            </div>
            <button
              type="button"
              onClick={() => {
                void navigator.clipboard.writeText(boardFen).then(
                  () => setStatusMessage("FEN in die Zwischenablage kopiert."),
                  () => setStatusMessage("Die FEN konnte nicht kopiert werden.")
                );
              }}
              className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300 hover:border-slate-500"
            >
              FEN kopieren
            </button>
          </div>
          <div className="mt-3 flex flex-col gap-2 sm:flex-row">
            <input
              value={editorMode ? editorFen : fenDraft}
              onChange={(event) => setFenDraft(event.target.value)}
              readOnly={editorMode}
              className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-slate-200 read-only:text-slate-500"
              aria-label="FEN-Stellung"
            />
            <button
              type="button"
              onClick={loadFenDraft}
              disabled={editorMode || ratingLoading || savingGame}
              className="rounded-lg bg-slate-700 px-4 py-2 text-sm font-semibold text-white hover:bg-slate-600 disabled:opacity-40"
            >
              FEN laden
            </button>
          </div>
        </section>

        <p className="text-center text-[11px] text-slate-600">
          Der Spielstand wird innerhalb dieser Browsersitzung wiederhergestellt. Erst „Partie dauerhaft aufnehmen“ speichert ihn in der Datenbank.
        </p>
      </div>
    </main>
  );
}
