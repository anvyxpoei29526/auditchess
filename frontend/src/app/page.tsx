"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import Image from "next/image";
import { Chess, type Square } from "chess.js";
import type { PieceDropHandlerArgs, SquareHandlerArgs } from "react-chessboard";
import {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";

const Chessboard = dynamic(
  () =>
    import("react-chessboard").then(
      (module) => module.Chessboard
    ),
  {
    ssr: false,
    loading: () => (
      <div className="flex aspect-square items-center justify-center rounded-xl bg-slate-900 text-slate-400">
        Schachbrett wird geladen ...
      </div>
    ),
  }
);

const API = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

const START_FEN =
  "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1";

const TACTICAL_CONFIDENCE_LABELS: Record<
  string,
  { label: string; className: string }
> = {
  candidate: {
    label: "Kandidat",
    className: "border-amber-800 bg-amber-950/40 text-amber-300",
  },
  verified: {
    label: "Durch Hauptvariante gestützt",
    className: "border-emerald-800 bg-emerald-950/40 text-emerald-300",
  },
  confirmed: {
    label: "Auf dem Brett bestätigt",
    className: "border-emerald-800 bg-emerald-950/40 text-emerald-300",
  },
  refuted: {
    label: "In der Hauptvariante widerlegt",
    className: "border-rose-900 bg-rose-950/40 text-rose-300",
  },
  uncertain: {
    label: "Nicht eindeutig",
    className: "border-slate-700 bg-slate-800/70 text-slate-300",
  },
  superseded: {
    label: "Durch Mattfolge überlagert",
    className: "border-violet-900 bg-violet-950/40 text-violet-300",
  },
};

type Game = {
  id: number;
  white: string;
  black: string;
  result: string;
  termination?: string | null;
  event: string | null;
  game_date: string | null;
  eco: string | null;
  opening: string | null;
  status: string;
  progress_plies: number;
  total_plies: number;
  analysis_error: string | null;
  created_at: string;
  source?: string | null;
  source_username?: string | null;
  white_accuracy?: number | null;
  black_accuracy?: number | null;
};

type GameListFilter =
  | "recent"
  | "best"
  | "worst"
  | "white_wins"
  | "black_wins"
  | "draws"
  | "unfinished";

function gameQualityScore(game: Game): number | null {
  const whiteAccuracy =
    typeof game.white_accuracy === "number" && Number.isFinite(game.white_accuracy)
      ? game.white_accuracy
      : null;
  const blackAccuracy =
    typeof game.black_accuracy === "number" && Number.isFinite(game.black_accuracy)
      ? game.black_accuracy
      : null;

  // Bei Chess.com-Partien wird die Accuracy des importierten Spielers
  // verwendet. Bei gewöhnlichen PGN-Importen dient der Mittelwert beider
  // Seiten als neutrale Näherung für die Partiequalität.
  const trackedPlayer = (game.source_username ?? "").trim().toLowerCase();
  if (trackedPlayer && trackedPlayer === game.white.trim().toLowerCase()) {
    return whiteAccuracy;
  }
  if (trackedPlayer && trackedPlayer === game.black.trim().toLowerCase()) {
    return blackAccuracy;
  }

  const availableScores = [whiteAccuracy, blackAccuracy].filter(
    (score): score is number => score !== null
  );
  if (availableScores.length === 0) return null;
  return availableScores.reduce((total, score) => total + score, 0) /
    availableScores.length;
}

type TacticalFinding = {
  id: number;
  motif: string;
  reply_move_san: string;
  attacker_square: string | null;
  target_squares: string[];
  confidence: string;
  description: string;
};

type Move = {
  id: number;
  ply: number;
  move_number: number;
  color: string;
  san: string;
  uci: string;
  fen_before: string;
  fen_after: string;
  clock_white_seconds?: number | null;
  clock_black_seconds?: number | null;
  best_move_san: string | null;
  best_move_uci: string | null;
  evaluation_before_cp: number | null;
  evaluation_after_cp: number | null;
  evaluation_loss_cp: number;
  mate_before_white: number | null;
  mate_after_white: number | null;
  classification: string;
  explanation: string | null;
  depth: number | null;
  nodes: number | null;
  pv_san: string | null;
  opponent_best_move_san: string | null;
  opponent_best_move_uci: string | null;
  opponent_pv_san: string | null;
  tactical_findings: TacticalFinding[];
};

type GameDetail = Game & {
  move_count: number;
  moves: Move[];
};

type PositionAnalysisLine = {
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
  lines: PositionAnalysisLine[];
  terminal_status?: string | null;
  terminal_message?: string | null;
};

function formatMateWhite(mateWhite: number | null) {
  if (mateWhite === null) return "Nicht verfügbar";
  if (mateWhite > 0) return `M${mateWhite}`;
  if (mateWhite < 0) return `-M${Math.abs(mateWhite)}`;
  return "M0";
}

function formatClockTime(seconds: number | null | undefined): string {
  if (seconds === null || seconds === undefined || !Number.isFinite(seconds)) {
    return "–:––";
  }

  const remaining = Math.max(0, Math.floor(seconds));
  const hours = Math.floor(remaining / 3600);
  const minutes = Math.floor((remaining % 3600) / 60);
  const wholeSeconds = remaining % 60;
  if (hours > 0) {
    return `${hours}:${String(minutes).padStart(2, "0")}:${String(wholeSeconds).padStart(2, "0")}`;
  }
  return `${minutes}:${String(wholeSeconds).padStart(2, "0")}`;
}

function formatEvaluation(
  cp: number | null,
  mateWhite: number | null
) {
  if (mateWhite !== null) {
    return formatMateWhite(mateWhite);
  }

  if (cp === null) {
    return "Nicht verfügbar";
  }

  const pawns = cp / 100;
  return `${pawns > 0 ? "+" : ""}${pawns.toFixed(2)}`;
}

type BoardAnnotationArrow = {
  from: Square;
  to: Square;
  kind: "reply" | "attack";
  key: string;
};

function isBoardSquare(value: string | null | undefined): value is Square {
  return typeof value === "string" && /^[a-h][1-8]$/.test(value);
}

function replayUciHistory(startFen: string, movesUci: string[]): Chess | null {
  try {
    const chess = new Chess(startFen);
    for (const uci of movesUci) {
      const move = chess.move({
        from: uci.slice(0, 2) as Square,
        to: uci.slice(2, 4) as Square,
        ...(uci.length > 4
          ? { promotion: uci[4] as "q" | "r" | "b" | "n" }
          : {}),
      });
      if (!move) return null;
    }
    return chess;
  } catch {
    return null;
  }
}

function terminalPositionMessage(chess: Chess): string | null {
  if (chess.isCheckmate()) {
    return "Schachmatt. Die Partie ist beendet.";
  }
  if (chess.isStalemate()) {
    return "Patt: Remis. Es gibt keinen legalen Zug mehr.";
  }
  if (chess.isThreefoldRepetition()) {
    return "Remis durch dreifache Stellungswiederholung. Weitere Engine-Züge werden nicht mehr angezeigt.";
  }
  if (chess.isInsufficientMaterial()) {
    return "Remis wegen unzureichenden Materials.";
  }
  if (chess.isDraw()) {
    return "Die Stellung ist nach einer Remisregel ausgeglichen und beendet.";
  }
  return null;
}

function boardSquareCenter(
  square: Square,
  orientation: "white" | "black"
): { x: number; y: number } {
  const file = square.charCodeAt(0) - 97;
  const rank = Number(square[1]) - 1;
  return orientation === "white"
    ? { x: file + 0.5, y: 7 - rank + 0.5 }
    : { x: 7 - file + 0.5, y: rank + 0.5 };
}

function statusLabel(status: string) {
  switch (status) {
    case "queued":
      return "In Warteschlange";
    case "running":
      return "Wird analysiert";
    case "completed":
      return "Abgeschlossen";
    case "failed":
      return "Fehlgeschlagen";
    default:
      return status;
  }
}

function statusColor(status: string) {
  if (status === "completed") return "text-emerald-400";
  if (status === "failed") return "text-red-400";
  if (status === "running") return "text-blue-400";
  return "text-amber-400";
}

function gameResultLabel(result: string) {
  if (result === "1-0") return "Weiß gewinnt";
  if (result === "0-1") return "Schwarz gewinnt";
  if (result === "1/2-1/2") return "Remis";
  return "Offene Partie";
}

function terminationLabel(termination?: string | null) {
  if (!termination) return null;
  const labels: Record<string, string> = {
    resignation: "Aufgabe",
    resigned: "Aufgabe",
    timeout: "Zeitüberschreitung",
    abandoned: "Partie verlassen / abgebrochen",
    checkmate: "Schachmatt",
    stalemate: "Patt",
    agreed_draw: "Remis vereinbart",
    repetition: "Remis durch dreifache Stellungswiederholung",
    insufficient_material: "Unzureichendes Material",
    fifty_move_rule: "50-Züge-Regel",
    rules_infraction: "Regelverstoß",
    normal: "Reguläres Partieende",
    unterminated: "Nicht beendet",
  };
  return labels[termination.toLowerCase()] ?? termination;
}


function classificationLabel(value: string) {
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
    unclassified: "Noch nicht bewertet",
  };

  return labels[value] ?? value;
}

type AnalysisMoveContext = {
  uci: string;
  mover: "w" | "b";
  evaluationBeforeCp: number | null;
  mateBeforeWhite: number | null;
  bestMoveUci: string | null;
  beforeFen: string;
  playedMoveSan: string;
  bestPvSan: string | null;
};

type AnalysisPositionSnapshot = {
  fen: string;
  historyStartFen: string;
  historyUci: string[];
  moveLabel: string | null;
  lastMoveTo: string | null;
  lastMoveContext: AnalysisMoveContext | null;
  lastMoveClassification: string | null;
};


const LOCAL_MATERIAL_VALUES: Record<string, number> = {
  p: 100,
  n: 320,
  b: 330,
  r: 500,
  q: 900,
  k: 0,
};

function materialDeltaFromSanLine(
  beforeFen: string,
  sanLine: string | null
): number | null {
  if (!sanLine) return null;

  try {
    const board = new Chess(beforeFen);
    const mover = board.turn();

    const balance = (position: Chess) => {
      let own = 0;
      let opponent = 0;

      for (const row of position.board()) {
        for (const piece of row) {
          if (!piece) continue;
          const value = LOCAL_MATERIAL_VALUES[piece.type] ?? 0;
          if (piece.color === mover) own += value;
          else opponent += value;
        }
      }

      return own - opponent;
    };

    const startingBalance = balance(board);
    const sans = sanLine.trim().split(/\s+/).filter(Boolean);
    let appliedPlies = 0;

    for (const san of sans.slice(0, 12)) {
      try {
        const played = board.move(san);
        if (!played) break;
        appliedPlies += 1;
      } catch {
        break;
      }
    }

    if (appliedPlies < 4) return null;
    return balance(board) - startingBalance;
  } catch {
    return null;
  }
}

function classifyLocalAnalysisMove(
  context: AnalysisMoveContext | null,
  after: PositionAnalysis
): string | null {
  if (!context) return null;

  // Auch die interaktive Brettanalyse muß ein tatsächlich mattsetzendes
  // Manöver vor Material- und Mattchance-Heuristiken erkennen.
  try {
    const board = new Chess(context.beforeFen);
    const played = board.move({
      from: context.uci.slice(0, 2) as Square,
      to: context.uci.slice(2, 4) as Square,
      ...(context.uci.length > 4
        ? { promotion: context.uci[4] as "q" | "r" | "b" | "n" }
        : {}),
    });
    if (played && board.isCheckmate()) return "best";
  } catch {
    // Die übrige Einordnung bleibt auch bei unvollständigem Zugkontext möglich.
  }

  if (context.bestMoveUci && context.uci === context.bestMoveUci) {
    return "best";
  }

  const beforeMateForMover =
    context.mateBeforeWhite === null
      ? null
      : context.mateBeforeWhite * (context.mover === "w" ? 1 : -1);

  const afterMateForMover =
    after.mate_white === null
      ? null
      : after.mate_white * (context.mover === "w" ? 1 : -1);

  if (
    beforeMateForMover !== null &&
    beforeMateForMover > 0 &&
    (
      afterMateForMover === null ||
      afterMateForMover <= 0 ||
      afterMateForMover > beforeMateForMover
    )
  ) {
    return "missed_mate";
  }

  if (beforeMateForMover !== null && beforeMateForMover < 0) {
    return "forced_loss";
  }

  if (afterMateForMover !== null && afterMateForMover < 0) {
    return "blunder";
  }

  if (afterMateForMover !== null && afterMateForMover > 0) {
    return "good";
  }

  // Verpasste Materialchance vor einer bloßen Bewertung als "gut" prüfen.
  // Dazu wird der beste PV-Zweig vor dem Zug mit dem gespielten Zug samt
  // stärkster gegnerischer Antwort nach dem Zug verglichen.
  if (context.beforeFen && context.bestPvSan && context.playedMoveSan) {
    const bestGain = materialDeltaFromSanLine(
      context.beforeFen,
      context.bestPvSan
    );
    const playedGain = materialDeltaFromSanLine(
      context.beforeFen,
      [context.playedMoveSan, after.pv_san ?? ""].filter(Boolean).join(" ")
    );

    if (
      bestGain !== null &&
      playedGain !== null &&
      bestGain >= 100 &&
      bestGain - playedGain >= 150
    ) {
      return "miss";
    }
  }

  if (
    context.evaluationBeforeCp === null ||
    after.evaluation_cp_white === null
  ) {
    return "unclassified";
  }

  const sign = context.mover === "w" ? 1 : -1;
  const beforeCp = context.evaluationBeforeCp * sign;
  const afterCp = after.evaluation_cp_white * sign;
  const lossCp = Math.max(0, beforeCp - afterCp);

  const toWinPercent = (cp: number) => {
    const bounded = Math.max(-3000, Math.min(3000, cp));
    return 100 / (1 + Math.exp(-0.00368208 * bounded));
  };

  const probabilityLoss = Math.max(
    0,
    toWinPercent(beforeCp) - toWinPercent(afterCp)
  );

  if (probabilityLoss <= 1) return "excellent";
  if (probabilityLoss <= 5) return "good";
  if (probabilityLoss <= 10) return "inaccuracy";
  if (probabilityLoss <= 20) return "mistake";
  return "blunder";
}

function evaluationWhitePercent(
  cp: number | null,
  mateWhite: number | null
) {
  if (mateWhite !== null) {
    if (mateWhite > 0) return 100;
    if (mateWhite < 0) return 0;
    return 50;
  }

  if (cp === null) return 50;

  const bounded = Math.max(-1200, Math.min(1200, cp));
  const percentage = 100 / (1 + Math.exp(-bounded / 250));

  return Math.max(6, Math.min(94, percentage));
}

function buildMoveExplanationText(move: Move): string {
  if (move.explanation?.trim()) return move.explanation;

  const mover = move.color === "white" ? "Weiß" : "Schwarz";
  const moverSign = move.color === "white" ? 1 : -1;
  const movePrefix = `${move.move_number}${move.color === "white" ? "." : "..."}`;
  const parts = [
    `${movePrefix} ${move.san} wurde als ${classificationLabel(move.classification)} bewertet.`,
  ];

  try {
    const board = new Chess(move.fen_before);
    const played = board.move({
      from: move.uci.slice(0, 2) as Square,
      to: move.uci.slice(2, 4) as Square,
      ...(move.uci.length > 4
        ? { promotion: move.uci[4] as "q" | "r" | "b" | "n" }
        : {}),
    });

    if (played) {
      const pieceNames: Record<string, string> = {
        p: "Bauer",
        n: "Springer",
        b: "Läufer",
        r: "Turm",
        q: "Dame",
        k: "König",
      };
      if (played.isKingsideCastle()) {
        parts.push("Du rochierst kurz.");
      } else if (played.isQueensideCastle()) {
        parts.push("Du rochierst lang.");
      } else if (played.isCapture() && played.captured) {
        parts.push(
          `Dein ${pieceNames[played.piece] ?? "Stein"} schlägt auf ${played.to} ${pieceNames[played.captured] ?? "eine Figur"}.`
        );
      } else {
        parts.push(
          `Du ziehst den ${pieceNames[played.piece] ?? "Stein"} von ${played.from} nach ${played.to}.`
        );
      }

      if (played.promotion) {
        parts.push(
          `Der Bauer wird zur ${pieceNames[played.promotion] ?? "Figur"} umgewandelt.`
        );
      }
      if (board.isCheckmate()) {
        parts.push("Der Zug setzt den gegnerischen König matt.");
      } else if (board.isCheck()) {
        parts.push("Der Zug gibt Schach.");
      }
    }
  } catch {
    // Die gespeicherten Zugdaten bleiben auch ohne Zusatzbeschreibung nutzbar.
  }

  if (move.best_move_san && move.best_move_san !== move.san) {
    parts.push(
      `Stockfish bevorzugte in dieser Stellung ${move.best_move_san} statt des gespielten Zuges.`
    );
  } else if (
    move.best_move_san === move.san ||
    move.classification === "best"
  ) {
    parts.push("Der gespielte Zug entspricht Stockfishs stärkstem Vorschlag.");
  }

  const beforeCp = move.evaluation_before_cp === null
    ? null
    : move.evaluation_before_cp * moverSign;
  const afterCp = move.evaluation_after_cp === null
    ? null
    : move.evaluation_after_cp * moverSign;
  const beforeMate = move.mate_before_white === null
    ? null
    : move.mate_before_white * moverSign;
  const afterMate = move.mate_after_white === null
    ? null
    : move.mate_after_white * moverSign;

  if (
    (beforeCp !== null || beforeMate !== null) &&
    (afterCp !== null || afterMate !== null)
  ) {
    parts.push(
      `Die Bewertung aus Sicht von ${mover} verändert sich von ${formatEvaluation(beforeCp, beforeMate)} auf ${formatEvaluation(afterCp, afterMate)}.`
    );
  }

  if (move.pv_san) {
    parts.push(
      `Die stärkste Engine-Folge aus der Stellung vor dem Zug lautet: ${move.pv_san}.`
    );
  }

  if (move.opponent_best_move_san) {
    parts.push(
      `Nach deinem Zug ist ${move.opponent_best_move_san} die stärkste gegnerische Antwort.`
    );
  }

  if (move.opponent_pv_san) {
    parts.push(
      `Die berechnete Folge nach dem gespielten Zug lautet: ${move.opponent_pv_san}.`
    );
  }

  const tacticalDescriptions = move.tactical_findings
    .filter(
      (finding) =>
        !["refuted", "superseded"].includes(finding.confidence)
    )
    .slice(0, 2)
    .map((finding) => finding.description)
    .filter(Boolean);
  if (tacticalDescriptions.length > 0) {
    parts.push(`Taktischer Hinweis: ${tacticalDescriptions.join(" ")}`);
  }

  parts.push(
    "Die Erklärung stützt sich auf die gespeicherten Stockfish-Bewertungen und Hauptvarianten; sie behauptet keine weitergehende strategische Absicht, wenn diese daraus nicht eindeutig hervorgeht."
  );

  return parts.join(" ");
}


function EvaluationChart({
  moves,
  selectedPly,
  userColor,
}: {
  moves: Move[];
  selectedPly: number;
  userColor: "white" | "black";
}) {
  const maxIndex = Math.max(1, moves.length);

  const samples: {
    index: number;
    ownPercent: number;
    classification: string;
  }[] = [];

  if (moves.length > 0) {
    const initial = moves[0];

    if (
      initial.evaluation_before_cp !== null ||
      initial.mate_before_white !== null
    ) {
      const whitePercent = evaluationWhitePercent(
        initial.evaluation_before_cp,
        initial.mate_before_white
      );

      samples.push({
        index: 0,
        ownPercent:
          userColor === "white" ? whitePercent : 100 - whitePercent,
        classification: "start",
      });
    }
  }

  moves.forEach((move, index) => {
    if (
      move.evaluation_after_cp === null &&
      move.mate_after_white === null
    ) {
      return;
    }

    const whitePercent = evaluationWhitePercent(
      move.evaluation_after_cp,
      move.mate_after_white
    );

    samples.push({
      index: index + 1,
      ownPercent:
        userColor === "white" ? whitePercent : 100 - whitePercent,
      classification: move.classification,
    });
  });

  const plotted = samples.map((sample) => ({
    ...sample,
    x: 12 + (sample.index / maxIndex) * 696,
    y: 12 + ((100 - sample.ownPercent) / 100) * 136,
  }));

  const linePoints = plotted
    .map((point) => `${point.x},${point.y}`)
    .join(" ");

  const areaPoints = plotted.length > 1
    ? `${linePoints} 708,148 12,148`
    : "";

  const currentPoint = plotted.find(
    (point) => point.index === selectedPly
  );

  // Die gegnerische Farbe ist der Hintergrund.
  // Die eigene Farbe füllt ausschließlich die Fläche unter der Linie.
  const ownFill =
    userColor === "white" ? "#f8fafc" : "#262626";

  const opponentFill =
    userColor === "white" ? "#262626" : "#f8fafc";

  const ownText =
    userColor === "white" ? "#334155" : "#f8fafc";

  const opponentText =
    userColor === "white" ? "#f8fafc" : "#334155";

  const dotColors: Record<string, string> = {
    brilliant: "#22c55e",
    great: "#38bdf8",
    best: "#34d399",
    excellent: "#2dd4bf",
    good: "#60a5fa",
    inaccuracy: "#facc15",
    mistake: "#fb923c",
    blunder: "#ef4444",
    missed_mate: "#c084fc",
    forced_loss: "#ef4444",
    unclassified: "#94a3b8",
    start: "#d97706",
  };

  return (
    <div className="min-w-0">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold text-slate-200">
          Bewertungsverlauf
        </h3>
        <span className="text-[10px] text-slate-500">
          Eigene Farbe: {userColor === "white" ? "Weiß" : "Schwarz"}
        </span>
      </div>

      {plotted.length === 0 ? (
        <p className="mt-3 text-xs text-slate-500">
          Noch keine Engine-Bewertungen vorhanden.
        </p>
      ) : (
        <>
          <svg
            viewBox="0 0 720 160"
            preserveAspectRatio="none"
            role="img"
            aria-label="Bewertungsverlauf: eigene Farbe unterhalb, Gegnerfarbe oberhalb der Bewertungsgrenze"
            className="mt-2 h-32 w-full"
          >
            {/* Gegnerische Fläche oberhalb der Kurve */}
            <rect
              x="12"
              y="12"
              width="696"
              height="136"
              fill={opponentFill}
            />

            {/* Eigene Fläche unterhalb der Kurve */}
            {plotted.length > 1 && (
              <polygon
                points={areaPoints}
                fill={ownFill}
              />
            )}

            <text
              x="20"
              y="27"
              fill={opponentText}
              fontSize="10"
              fontWeight="bold"
            >
              GEGNER
            </text>

            <text
              x="20"
              y="139"
              fill={ownText}
              fontSize="10"
              fontWeight="bold"
            >
              ICH
            </text>

            {/* Gezackte Bewertungsgrenze */}
            {plotted.length > 1 && (
              <polyline
                points={linePoints}
                fill="none"
                stroke="#d97706"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            )}

            {/* Einzelne bewertete Züge */}
            {plotted.map((point) => (
              <circle
                key={point.index}
                cx={point.x}
                cy={point.y}
                r="2.8"
                fill={dotColors[point.classification] ?? "#d97706"}
              />
            ))}

            {/* Aktuell ausgewählter Halbzug */}
            {currentPoint && (
              <>
                <line
                  x1={currentPoint.x}
                  y1="12"
                  x2={currentPoint.x}
                  y2="148"
                  stroke="#06b6d4"
                  strokeWidth="1.5"
                  strokeDasharray="4 4"
                />
                <circle
                  cx={currentPoint.x}
                  cy={currentPoint.y}
                  r="5"
                  fill="#06b6d4"
                  stroke={opponentFill}
                  strokeWidth="2"
                />
              </>
            )}
          </svg>

          <div className="mt-1 flex justify-between text-[10px] text-slate-500">
            <span>Partiebeginn</span>
            <span>{moves.length} Halbzüge</span>
          </div>
        </>
      )}
    </div>
  );
}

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

function moveIconFile(classification: string | null): string | null {
  if (!classification) return null;
  return MOVE_ICON_FILES[classification] ?? null;
}

export default function Home() {
  const [currentTime, setCurrentTime] = useState("");

  useEffect(() => {
    const formatter = new Intl.DateTimeFormat("de-AT", {
      timeZone: "Europe/Vienna",
      hour: "2-digit",
      minute: "2-digit",
    });
    const updateTime = () => setCurrentTime(formatter.format(new Date()));

    updateTime();
    const interval = window.setInterval(updateTime, 30_000);
    return () => window.clearInterval(interval);
  }, []);

  const [games, setGames] = useState<Game[]>([]);
  const [visibleGamesCount, setVisibleGamesCount] = useState(10);
  const [gameNameFilter, setGameNameFilter] = useState("");
  const [gameListFilter, setGameListFilter] =
    useState<GameListFilter>("recent");
  const [gameFilterLoading, setGameFilterLoading] = useState(false);
  const [showImportTools, setShowImportTools] = useState(false);
  const [selectedGameId, setSelectedGameId] = useState<number | null>(null);
  const [selectedGame, setSelectedGame] = useState<GameDetail | null>(null);
  const [selectedPly, setSelectedPly] = useState(0);
  const [expandedMoveExplanationId, setExpandedMoveExplanationId] = useState<number | null>(null);
  const [showGameOverview, setShowGameOverview] = useState(false);
  const [manualPlayerColor, setManualPlayerColor] =
    useState<"white" | "black">("white");

  // Diese Stellung gehört ausschließlich zum freien Analysebrett.
  const [analysisFen, setAnalysisFen] = useState<string | null>(null);
  const [analysisLine, setAnalysisLine] = useState<AnalysisPositionSnapshot[]>([]);
  const [analysisLinePly, setAnalysisLinePly] = useState(0);
  const [analysisLastMoveTo, setAnalysisLastMoveTo] = useState<string | null>(null);
  const [analysisLastMoveContext, setAnalysisLastMoveContext] =
    useState<AnalysisMoveContext | null>(null);
  const [analysisLastMoveClassification, setAnalysisLastMoveClassification] =
    useState<string | null>(null);
  const [positionAnalysis, setPositionAnalysis] = useState<PositionAnalysis | null>(null);
  const [positionAnalyzing, setPositionAnalyzing] = useState(false);
  const [positionAnalysisError, setPositionAnalysisError] = useState("");

  const [analysisLimitMode, setAnalysisLimitMode] =
    useState<"time" | "depth" | "nodes">("time");
  const [analysisSeconds, setAnalysisSeconds] = useState(0.8);
  const [analysisDepth, setAnalysisDepth] = useState(24);
  const [analysisNodes, setAnalysisNodes] = useState(1000000);
  const [analysisMultiPv, setAnalysisMultiPv] = useState(3);

  const [selectedSquare, setSelectedSquare] = useState<string | null>(null);
  const [legalTargets, setLegalTargets] = useState<string[]>([]);
  const [pendingPromotion, setPendingPromotion] = useState<{
    from: string;
    to: string;
  } | null>(null);

  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");

  const [chessComUsername, setChessComUsername] = useState(() => {
    if (typeof window === "undefined") return "";
    try {
      return window.localStorage.getItem("auditchess.chesscom.username") ?? "";
    } catch {
      return "";
    }
  });
  const [chessComCount, setChessComCount] = useState(25);
  const [chessComPlayers, setChessComPlayers] = useState<string[]>([]);
  const [chessComCanRefresh, setChessComCanRefresh] = useState(false);
  const [chessComStatusLoading, setChessComStatusLoading] = useState(false);
  const [chessComExistingGames, setChessComExistingGames] = useState(0);
  const [chessComImportedGames, setChessComImportedGames] = useState(0);
  const [chessComBusy, setChessComBusy] = useState<"import" | "refresh" | null>(null);
  const [reanalyzingGame, setReanalyzingGame] = useState(false);
  const [retryingFailedAnalyses, setRetryingFailedAnalyses] = useState(false);
  const [failedGameCount, setFailedGameCount] = useState(0);
  const [selectedGameReloadKey, setSelectedGameReloadKey] = useState(0);

  const fileInput = useRef<HTMLInputElement>(null);
  const analysisSequence = useRef(0);
  const deepLinkPlyRef = useRef<number | null>(null);
  const gameNameFilterRef = useRef("");
  const gameListRequestSequenceRef = useRef(0);
  const gameFilterInitialEffectRef = useRef(true);
  const skipRestoredGameFilterEffectRef = useRef(false);

  const normalizedGameNameFilter = gameNameFilter.trim().toLowerCase();
  const nameFilteredGames = games.filter((game) => {
    if (!normalizedGameNameFilter) return true;
    return [game.white, game.black, game.source_username ?? ""].some((name) =>
      name.toLowerCase().includes(normalizedGameNameFilter)
    );
  });
  const resultFilteredGames = nameFilteredGames.filter((game) => {
    switch (gameListFilter) {
      case "white_wins":
        return game.result === "1-0";
      case "black_wins":
        return game.result === "0-1";
      case "draws":
        return game.result === "1/2-1/2";
      case "unfinished":
        return game.status !== "completed";
      default:
        return true;
    }
  });
  const filteredGames = [...resultFilteredGames];
  if (gameListFilter === "best" || gameListFilter === "worst") {
    filteredGames.sort((left, right) => {
      const leftScore = gameQualityScore(left);
      const rightScore = gameQualityScore(right);
      if (leftScore === null && rightScore === null) return 0;
      if (leftScore === null) return 1;
      if (rightScore === null) return -1;
      return gameListFilter === "best"
        ? rightScore - leftScore
        : leftScore - rightScore;
    });
  }

  const resetBoardAnalysis = useCallback(() => {
    setAnalysisFen(null);
    setAnalysisLine([]);
    setAnalysisLinePly(0);
    setAnalysisLastMoveTo(null);
    setAnalysisLastMoveContext(null);
    setAnalysisLastMoveClassification(null);
    setPositionAnalysis(null);
    setPositionAnalysisError("");
    setSelectedSquare(null);
    setLegalTargets([]);
    setPendingPromotion(null);
  }, []);

  const goToAnalysisPly = useCallback(
    (nextPly: number) => {
      const snapshot = analysisLine[nextPly];
      if (!snapshot) return;

      setAnalysisLinePly(nextPly);
      setAnalysisFen(snapshot.fen);
      setAnalysisLastMoveTo(snapshot.lastMoveTo);
      setAnalysisLastMoveContext(snapshot.lastMoveContext);
      setAnalysisLastMoveClassification(snapshot.lastMoveClassification);
      setPositionAnalysis(null);
      setPositionAnalysisError("");
      setSelectedSquare(null);
      setLegalTargets([]);
      setPendingPromotion(null);
    },
    [analysisLine]
  );

  const goToPly = useCallback(
    (nextPly: number | ((currentPly: number) => number)) => {
      resetBoardAnalysis();
      setSelectedPly(nextPly);
    },
    [resetBoardAnalysis]
  );

  const refreshGames = useCallback(async () => {
    const requestId = ++gameListRequestSequenceRef.current;
    const player = gameNameFilterRef.current.trim();
    const query = player ? `?player=${encodeURIComponent(player)}` : "";
    const [response, failedCountResponse] = await Promise.all([
      fetch(`${API}/api/games${query}`, {
        cache: "no-store",
      }),
      fetch(`${API}/api/games/failed-count`, {
        cache: "no-store",
      }).catch(() => null),
    ]);

    if (!response.ok) {
      throw new Error("Partien konnten nicht geladen werden.");
    }

    const data: Game[] = await response.json();
    if (requestId === gameListRequestSequenceRef.current) {
      setGames(data);
      if (failedCountResponse?.ok) {
        try {
          const countData = await failedCountResponse.json();
          setFailedGameCount(
            Number.isFinite(Number(countData.failed_count))
              ? Math.max(0, Number(countData.failed_count))
              : 0
          );
        } catch {
          // Die Partienliste bleibt auch ohne Zählerantwort verfügbar.
        }
      }
    }

    return data;
  }, []);

  // Die Partienliste wird während laufender Aufträge selbständig erneuert.
  // Ohne diese Abfrage blieb der Listenstatus bis zum manuellen Aktualisieren
  // auf dem alten Wert "In Warteschlange" stehen.
  useEffect(() => {
    if (!games.some((game) => game.status === "queued" || game.status === "running")) {
      return;
    }

    const timer = window.setInterval(() => {
      void refreshGames().catch((error) => {
        console.error("Laufende Partien konnten nicht aktualisiert werden:", error);
      });
    }, 2500);

    return () => window.clearInterval(timer);
  }, [games, refreshGames]);

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const requestedGameId = Number(params.get("game_id"));
    if (!Number.isSafeInteger(requestedGameId) || requestedGameId <= 0) {
      return;
    }

    const requestedPly = Number(params.get("ply"));
    deepLinkPlyRef.current =
      Number.isSafeInteger(requestedPly) && requestedPly > 0
        ? requestedPly
        : 0;
    const requestedColor = params.get("color");
    if (requestedColor === "white" || requestedColor === "black") {
      setManualPlayerColor(requestedColor);
    }
    setSelectedGame(null);
    setShowGameOverview(true);
    setSelectedGameId(requestedGameId);
  }, []);

  useEffect(() => {
    let savedPlayerFilter = "";
    try {
      savedPlayerFilter = window.localStorage.getItem("auditchess.gameNameFilter") ?? "";
    } catch {
      // Der Filter bleibt auch ohne verfügbaren Browserspeicher benutzbar.
    }

    if (savedPlayerFilter.trim()) {
      gameNameFilterRef.current = savedPlayerFilter;
      skipRestoredGameFilterEffectRef.current = true;
      setGameNameFilter(savedPlayerFilter);
    }
  }, []);

  useEffect(() => {
    if (gameFilterInitialEffectRef.current) {
      gameFilterInitialEffectRef.current = false;
      return;
    }
    if (skipRestoredGameFilterEffectRef.current) {
      skipRestoredGameFilterEffectRef.current = false;
      return;
    }

    const controller = new AbortController();
    setGameFilterLoading(true);

    const timer = window.setTimeout(async () => {
      const requestId = ++gameListRequestSequenceRef.current;
      const player = gameNameFilter.trim();
      const query = player ? `?player=${encodeURIComponent(player)}` : "";

      try {
        const response = await fetch(`${API}/api/games${query}`, {
          cache: "no-store",
          signal: controller.signal,
        });

        if (!response.ok) {
          throw new Error("Die gefilterten Partien konnten nicht geladen werden.");
        }

        const data: Game[] = await response.json();
        if (requestId === gameListRequestSequenceRef.current) {
          setGames(data);
          setVisibleGamesCount(10);
        }
      } catch (err) {
        if (!controller.signal.aborted) {
          setError(
            err instanceof Error
              ? err.message
              : "Die gefilterten Partien konnten nicht geladen werden."
          );
        }
      } finally {
        if (!controller.signal.aborted) {
          setGameFilterLoading(false);
        }
      }
    }, 350);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [gameNameFilter]);

  useEffect(() => {
    let active = true;

    async function initialLoad() {
      try {
        await refreshGames();
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Verbindung zum Backend fehlgeschlagen."
          );
        }
      } finally {
        if (active) setLoading(false);
      }
    }

    void initialLoad();

    return () => {
      active = false;
    };
  }, [refreshGames]);

  // Ausgewählte Partie laden und laufende Analyse überwachen.
  useEffect(() => {
    if (selectedGameId === null) {
      return;
    }

    let active = true;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function loadSelectedGame() {
      try {
        const response = await fetch(
          `${API}/api/games/${selectedGameId}`,
          { cache: "no-store" }
        );

        if (!response.ok) {
          let detail = "";
          try {
            const errorData = await response.json();
            detail = typeof errorData.detail === "string"
              ? errorData.detail
              : typeof errorData.message === "string"
                ? errorData.message
                : "";
          } catch {
            // Die Antwort enthält möglicherweise keinen JSON-Fehlertext.
          }

          if (response.status === 404) {
            throw new Error(
              `Partie #${selectedGameId} wurde in der Datenbank nicht gefunden. Wurde das PostgreSQL-Volume geleert, müssen die Partien erneut aus PGN oder Chess.com importiert werden.`
            );
          }

          throw new Error(
            detail || `Die Partieanalyse konnte nicht geladen werden (HTTP ${response.status}).`
          );
        }

        const data: GameDetail = await response.json();

        if (!active) return;

        setSelectedGame(data);

        if (deepLinkPlyRef.current !== null) {
          setSelectedPly(
            Math.min(deepLinkPlyRef.current, data.moves.length)
          );
          deepLinkPlyRef.current = null;
        }

        await refreshGames();

        if (
          active &&
          (data.status === "queued" || data.status === "running")
        ) {
          timer = setTimeout(loadSelectedGame, 1500);
        }
      } catch (err) {
        if (active) {
          setError(
            err instanceof Error
              ? err.message
              : "Fehler beim Laden der Analyse."
          );
        }
      }
    }

    void loadSelectedGame();

    return () => {
      active = false;
      if (timer) clearTimeout(timer);
    };
  }, [selectedGameId, selectedGameReloadKey, refreshGames]);

  useEffect(() => {
    const controller = new AbortController();

    async function loadChessComPlayers() {
      try {
        const response = await fetch(`${API}/api/chesscom/players`, {
          cache: "no-store",
          signal: controller.signal,
        });

        if (!response.ok) return;

        const data = await response.json();
        setChessComPlayers(
          Array.isArray(data.players) ? data.players : []
        );
      } catch {
        // Vorschläge sind optional; der Import bleibt verfügbar.
      }
    }

    void loadChessComPlayers();

    return () => controller.abort();
  }, []);

  useEffect(() => {
    const username = chessComUsername.trim();

    if (!username) {
      setChessComCanRefresh(false);
      setChessComStatusLoading(false);
      setChessComExistingGames(0);
      setChessComImportedGames(0);
      return;
    }

    const controller = new AbortController();
    setChessComStatusLoading(true);
    setChessComCanRefresh(false);

    const timer = window.setTimeout(async () => {
      try {
        const response = await fetch(
          `${API}/api/chesscom/status/${encodeURIComponent(username)}`,
          {
            cache: "no-store",
            signal: controller.signal,
          }
        );

        if (!response.ok) {
          setChessComCanRefresh(false);
          setChessComExistingGames(0);
          setChessComImportedGames(0);
          return;
        }

        const data = await response.json();
        const existingGamesCount = Number(data.existing_games_count ?? 0);
        const importedGamesCount = Number(data.chesscom_games_count ?? 0);
        setChessComCanRefresh(data.initialized === true || existingGamesCount > 0);
        setChessComExistingGames(existingGamesCount);
        setChessComImportedGames(importedGamesCount);
      } catch {
        if (!controller.signal.aborted) {
          setChessComCanRefresh(false);
          setChessComExistingGames(0);
          setChessComImportedGames(0);
        }
      } finally {
        if (!controller.signal.aborted) {
          setChessComStatusLoading(false);
        }
      }
    }, 350);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [chessComUsername]);

  async function handleUpload(
    event: React.FormEvent<HTMLFormElement>
  ) {
    event.preventDefault();

    setError("");
    setSuccess("");

    const file = fileInput.current?.files?.[0];

    if (!file) {
      setError("Bitte wähle eine PGN-Datei aus.");
      return;
    }

    if (!file.name.toLowerCase().endsWith(".pgn")) {
      setError("Nur PGN-Dateien sind erlaubt.");
      return;
    }

    setUploading(true);

    try {
      const formData = new FormData();
      formData.append("file", file);

      const response = await fetch(`${API}/api/games/import`, {
        method: "POST",
        body: formData,
      });

      const result = await response.json();

      if (!response.ok) {
        throw new Error(
          result.detail || "Der Import ist fehlgeschlagen."
        );
      }

      const importedGames = Array.isArray(result.games) ? result.games : [];
      const importedCount = Number(result.imported_count ?? importedGames.length ?? 1);
      const startedCount = Number(result.started_count ?? 0);
      const firstImportedGame = importedGames[0] ?? result;

      await refreshGames();

      setSuccess(
        `${importedCount} Partie(n) importiert; ${startedCount} Analyseauftrag/-aufträge gestartet.`
      );

      goToPly(0);
      setSelectedGame(null);
      setShowGameOverview(true);
      setSelectedGameId(firstImportedGame.id ?? result.id);

      if (fileInput.current) {
        fileInput.current.value = "";
      }
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Import fehlgeschlagen."
      );
    } finally {
      setUploading(false);
    }
  }

  async function handleChessComSync(mode: "import" | "refresh") {
    const username = chessComUsername.trim();

    setError("");
    setSuccess("");

    if (!username) {
      setError("Bitte gib einen Chess.com-Benutzernamen ein.");
      return;
    }

    try {
      window.localStorage.setItem(
        "auditchess.chesscom.username",
        username
      );
    } catch {
      // Der Import funktioniert auch dann, wenn lokaler Speicher gesperrt ist.
    }

    setChessComBusy(mode);

    try {
      const response = await fetch(`${API}/api/chesscom/${mode}`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          username,
          count: chessComCount,
        }),
      });

      const result = await response.json();

      if (!response.ok) {
        const detail =
          typeof result.detail === "string"
            ? result.detail
            : result.detail?.message;

        throw new Error(
          detail || "Der Chess.com-Import ist fehlgeschlagen."
        );
      }

      await refreshGames();

      setChessComStatusLoading(true);
      try {
        const statusResponse = await fetch(
          `${API}/api/chesscom/status/${encodeURIComponent(username)}`,
          { cache: "no-store" }
        );
        if (statusResponse.ok) {
          const statusData = await statusResponse.json();
          const existingGamesCount = Number(statusData.existing_games_count ?? 0);
          setChessComExistingGames(existingGamesCount);
          setChessComImportedGames(Number(statusData.chesscom_games_count ?? 0));
          setChessComCanRefresh(statusData.initialized === true || existingGamesCount > 0);
        }
      } catch {
        // Die erfolgreiche Synchronisierung bleibt auch ohne Status-Nachladen gültig.
      } finally {
        setChessComStatusLoading(false);
      }

      if (Array.isArray(result.games) && result.games.length > 0) {
        goToPly(0);
        setSelectedGame(null);
        setSelectedGameId(result.games[0].id);
      }

      setChessComCanRefresh(true);
      setSuccess(result.message || "Chess.com-Import abgeschlossen.");
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Chess.com-Import fehlgeschlagen."
      );
    } finally {
      setChessComBusy(null);
    }
  }

  async function handleReanalyzeGame() {
    if (selectedGameId === null) return;

    setError("");
    setSuccess("");
    setReanalyzingGame(true);

    try {
      const response = await fetch(
        `${API}/api/games/${selectedGameId}/reanalyze`,
        {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          body: JSON.stringify({
            limit_mode: analysisLimitMode,
            seconds: analysisSeconds,
            depth: analysisDepth,
            nodes: analysisNodes,
            multipv: analysisMultiPv,
          }),
        }
      );
      const result = await response.json();

      if (!response.ok) {
        const detail =
          typeof result.detail === "string"
            ? result.detail
            : result.detail?.message;
        throw new Error(detail || "Die vollständige Neu-Analyse ist fehlgeschlagen.");
      }

      goToPly(0);
      setSelectedGame((current) =>
        current
          ? {
              ...current,
              status: "queued",
              progress_plies: 0,
              analysis_error: null,
            }
          : current
      );

      await refreshGames();
      setSelectedGameReloadKey((key) => key + 1);
      setSuccess(
        result.message || "Die vollständige Partieanalyse wurde neu eingereiht."
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Die vollständige Neu-Analyse ist fehlgeschlagen."
      );
    } finally {
      setReanalyzingGame(false);
    }
  }

  async function handleRetryFailedAnalyses() {
    setError("");
    setSuccess("");
    setRetryingFailedAnalyses(true);

    try {
      const response = await fetch(`${API}/api/games/retry-failed`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
        },
        body: JSON.stringify({
          limit_mode: analysisLimitMode,
          seconds: analysisSeconds,
          depth: analysisDepth,
          nodes: analysisNodes,
          multipv: analysisMultiPv,
        }),
      });
      const result = await response.json();

      if (!response.ok) {
        const detail =
          typeof result.detail === "string"
            ? result.detail
            : result.detail?.message;
        throw new Error(detail || "Die fehlgeschlagenen Analysen konnten nicht neu gestartet werden.");
      }

      await refreshGames();

      const restartedIds: number[] = Array.isArray(result.game_ids)
        ? result.game_ids.map(Number)
        : [];
      if (selectedGameId !== null && restartedIds.includes(selectedGameId)) {
        setSelectedGame((current) =>
          current
            ? {
                ...current,
                status: "queued",
                progress_plies: 0,
                analysis_error: null,
              }
            : current
        );
        setSelectedGameReloadKey((key) => key + 1);
      }

      setSuccess(
        result.message ||
          `${Number(result.queued_count ?? 0)} fehlgeschlagene Analyse(n) erneut eingereiht.`
      );
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Die fehlgeschlagenen Analysen konnten nicht neu gestartet werden."
      );
    } finally {
      setRetryingFailedAnalyses(false);
    }
  }

  function selectGame(id: number) {
    setError("");
    setSuccess("");
    goToPly(0);

    if (selectedGameId !== id) {
      setSelectedGame(null);
    }

    setShowGameOverview(true);
    setSelectedGameId(id);
  }

  const moves = selectedGame?.moves ?? [];

  const sourceUsername = (
    selectedGame?.source_username ?? chessComUsername
  ).trim().toLocaleLowerCase();

  const whitePlayer = (selectedGame?.white ?? "")
    .trim()
    .toLocaleLowerCase();

  const blackPlayer = (selectedGame?.black ?? "")
    .trim()
    .toLocaleLowerCase();

  const detectedUserColor: "white" | "black" | null =
    sourceUsername && sourceUsername === whitePlayer
      ? "white"
      : sourceUsername && sourceUsername === blackPlayer
        ? "black"
        : null;

  const userColor = detectedUserColor ?? manualPlayerColor;

  const whiteGameAccuracy = selectedGame?.white_accuracy ?? null;
  const blackGameAccuracy = selectedGame?.black_accuracy ?? null;
  const ownGameAccuracy =
    userColor === "white" ? whiteGameAccuracy : blackGameAccuracy;

  const ownGameMoves = moves.filter(
    (move) => move.color === userColor
  );

  const gameClassificationCounts = ownGameMoves.reduce<Record<string, number>>(
    (counts, move) => {
      const category = move.classification || "unclassified";
      counts[category] = (counts[category] ?? 0) + 1;
      return counts;
    },
    {}
  );

  const classifiedGameMoves = ownGameMoves.filter(
    (move) => move.classification !== "unclassified"
  ).length;

  const selectedMove = selectedPly > 0
    ? moves[selectedPly - 1]
    : null;

  // Der nächste noch nicht abgespielte Halbzug.
  const nextMove = moves[selectedPly] ?? null;

  const nextMoveEvalDelta =
    nextMove &&
    nextMove.evaluation_before_cp !== null &&
    nextMove.evaluation_after_cp !== null
      ? (
          (nextMove.evaluation_after_cp - nextMove.evaluation_before_cp) *
          (nextMove.color === "white" ? 1 : -1)
        ) / 100
      : null;

  const nextMoveEvalText = nextMove
    ? nextMoveEvalDelta !== null
      ? `${nextMoveEvalDelta > 0 ? "+" : ""}${nextMoveEvalDelta.toFixed(2)} Bauern`
      : `${formatEvaluation(nextMove.evaluation_before_cp, nextMove.mate_before_white)} → ${formatEvaluation(nextMove.evaluation_after_cp, nextMove.mate_after_white)}`
    : null;

  // Bewertungsänderung des gerade ausgewählten Zuges aus Sicht des Spielers,
  // der diesen Zug ausgeführt hat. Ein Minus bedeutet eine Verschlechterung.
  const selectedMoveEvalDelta =
    selectedMove &&
    selectedMove.evaluation_before_cp !== null &&
    selectedMove.evaluation_after_cp !== null
      ? (
          (selectedMove.evaluation_after_cp - selectedMove.evaluation_before_cp) *
          (selectedMove.color === "white" ? 1 : -1)
        ) / 100
      : null;

  const currentFen =
    selectedPly === 0
      ? (moves[0]?.fen_before ?? START_FEN)
      : (moves[selectedPly - 1]?.fen_after ?? START_FEN);

  // Das freie Analysebrett überlagert die Partie nur lokal.
  const boardFen = analysisFen ?? currentFen;
  const analysisHistoryStartFen =
    analysisFen !== null
      ? (
          analysisLine[analysisLinePly]?.historyStartFen ??
          selectedGame?.moves?.[0]?.fen_before ??
          boardFen
        )
      : (selectedGame?.moves?.[0]?.fen_before ?? boardFen);
  const analysisHistoryMovesUci = useMemo(
    () => analysisFen !== null
      ? (analysisLine[analysisLinePly]?.historyUci ?? [])
      : (selectedGame?.moves ?? [])
          .slice(0, selectedPly)
          .map((move) => move.uci),
    [analysisFen, analysisLine, analysisLinePly, selectedGame?.moves, selectedPly]
  );
  const positionHistoryBoard = useMemo(
    () => replayUciHistory(analysisHistoryStartFen, analysisHistoryMovesUci),
    [analysisHistoryStartFen, analysisHistoryMovesUci]
  );
  const currentPositionTerminalMessage = positionHistoryBoard
    ? terminalPositionMessage(positionHistoryBoard)
    : null;
  const effectivePositionTerminalMessage =
    currentPositionTerminalMessage ?? positionAnalysis?.terminal_message ?? null;
  // Nach einem Remis darf die Erklärung des letzten Zuges keine Fortsetzung
  // des Gegners mehr als mögliche Fortsetzung ausgeben.
  const tacticalMove = effectivePositionTerminalMessage
    ? null
    : (selectedMove ?? moves[0] ?? null);
  const visibleTacticalFindings = (tacticalMove?.tactical_findings ?? []).filter(
    (finding) => !["refuted", "superseded"].includes(finding.confidence)
  );
  const clockSnapshotMove = selectedPly > 0 ? moves[selectedPly - 1] ?? null : null;
  const hasClockData = Boolean(
    clockSnapshotMove &&
    (
      clockSnapshotMove.clock_white_seconds !== null &&
      clockSnapshotMove.clock_white_seconds !== undefined
      || clockSnapshotMove.clock_black_seconds !== null &&
      clockSnapshotMove.clock_black_seconds !== undefined
    )
  );

  const lastMoveMarkerSquare =
    analysisFen !== null
      ? analysisLastMoveTo
      : (selectedMove?.uci ? selectedMove.uci.slice(2, 4) : null);

  const lastMoveMarkerLabel =
    analysisFen !== null
      ? (analysisLastMoveTo ? analysisLastMoveClassification : null)
      : (selectedMove?.classification ?? null);

  const boardAnnotationArrows: BoardAnnotationArrow[] = [];
  if (analysisFen === null && selectedMove && !effectivePositionTerminalMessage) {
    const seenArrows = new Set<string>();
    const addBoardArrow = (
      from: string | null | undefined,
      to: string | null | undefined,
      kind: "reply" | "attack"
    ) => {
      if (!isBoardSquare(from) || !isBoardSquare(to) || from === to) return;
      const key = [from, to, kind].join("-");
      if (seenArrows.has(key)) return;
      seenArrows.add(key);
      boardAnnotationArrows.push({ from, to, kind, key });
    };

    const allowedMotifs = new Set([
      "fork_candidate",
      "skewer_candidate",
      "absolute_pin",
    ]);
    const availableFindings = (selectedMove.tactical_findings ?? []).filter(
      (finding) =>
        allowedMotifs.has(finding.motif)
        && !["refuted", "superseded"].includes(finding.confidence)
    );
    const motifPriority = [
      "fork_candidate",
      "skewer_candidate",
      "absolute_pin",
    ] as const;
    const poorMove = [
      "inaccuracy", "mistake", "blunder", "miss", "missed_mate",
    ].includes(selectedMove.classification);

    // Die beste Antwort wird zuerst ermittelt und als erster Pfeil gezeichnet.
    // Angriffspfeile beziehen sich auf die Stellung NACH diesem Antwortzug.
    let replyFrom = selectedMove.opponent_best_move_uci?.slice(0, 2) ?? null;
    let replyTo = selectedMove.opponent_best_move_uci?.slice(2, 4) ?? null;
    let replyBoard: Chess | null = null;
    let replyColor: "w" | "b" | null = null;

    try {
      const candidateBoard = new Chess(selectedMove.fen_after);
      replyColor = candidateBoard.turn();

      if (isBoardSquare(replyFrom) && isBoardSquare(replyTo)) {
        const promotion = selectedMove.opponent_best_move_uci?.slice(4, 5);
        const playedReply = candidateBoard.move({
          from: replyFrom,
          to: replyTo,
          ...(promotion ? { promotion: promotion as "q" | "r" | "b" | "n" } : {}),
        });
        if (playedReply) {
          replyFrom = playedReply.from;
          replyTo = playedReply.to;
          replyBoard = candidateBoard;
        }
      }

      if (!replyBoard && selectedMove.opponent_best_move_san) {
        const sanBoard = new Chess(selectedMove.fen_after);
        const parsedReply = sanBoard.move(selectedMove.opponent_best_move_san);
        if (parsedReply) {
          replyFrom = parsedReply.from;
          replyTo = parsedReply.to;
          replyColor = sanBoard.turn() === "w" ? "b" : "w";
          replyBoard = sanBoard;
        }
      }
    } catch {
      replyBoard = null;
      replyColor = null;
      replyFrom = null;
      replyTo = null;
    }

    // Bei Fehlern immer den Antwortzug zeigen. Bei Motiven ebenfalls,
    // damit der Betrachter zuerst den auslösenden Zug sieht.
    if (poorMove || availableFindings.length > 0) {
      addBoardArrow(replyFrom, replyTo, "reply");
    }

    if (replyBoard && replyColor) {
      let attackArrowsAdded = false;

      // Pro Stellung nur das erste tatsächlich erkennbare Motiv zeichnen:
      // Gabel hat Vorrang, danach Spieß, zuletzt absolute Fesselung.
      for (const motif of motifPriority) {
        const motifFindings = availableFindings.filter(
          (finding) => finding.motif === motif
        );

        for (const finding of motifFindings) {
          if (!isBoardSquare(finding.attacker_square)) continue;

          const attacker = replyBoard.get(finding.attacker_square);
          if (!attacker || attacker.color !== replyColor) continue;

          // Nur besetzte gegnerische Felder, die nach der Antwort
          // tatsächlich angegriffen und nicht durch die eigene Seite gedeckt sind.
          const attackedTargets = [...new Set(finding.target_squares ?? [])]
            .filter(isBoardSquare)
            .filter((target) => {
              const targetPiece = replyBoard.get(target);
              return Boolean(
                targetPiece
                && targetPiece.color !== replyColor
                && replyBoard.isAttacked(target, replyColor)
                && !replyBoard.isAttacked(target, targetPiece.color)
              );
            });

          if (motif === "fork_candidate") {
            // Eine Gabel erhält zwei Pfeile, aber nur bei zwei
            // wirklich angegriffenen und ungedeckten gegnerischen Figuren.
            if (attackedTargets.length < 2) continue;
            for (const target of attackedTargets) {
              addBoardArrow(finding.attacker_square, target, "attack");
            }
            attackArrowsAdded = true;
          } else if (motif === "skewer_candidate") {
            // Beim Spieß ist nur die vordere Figur unmittelbar angegriffen.
            const frontTarget = attackedTargets[0];
            if (!frontTarget) continue;
            addBoardArrow(finding.attacker_square, frontTarget, "attack");
            attackArrowsAdded = true;
          } else if (motif === "absolute_pin") {
            const pinnedTarget = attackedTargets[0];
            if (!pinnedTarget) continue;
            addBoardArrow(finding.attacker_square, pinnedTarget, "attack");
            attackArrowsAdded = true;
          }

          if (attackArrowsAdded) break;
        }

        if (attackArrowsAdded) break;
      }
    }
  }

  const executeAnalysisMove = (
    sourceSquare: string,
    targetSquare: string,
    promotion?: "q" | "r" | "b" | "n"
  ): boolean => {
    try {
      if (effectivePositionTerminalMessage) return false;
      const chess = positionHistoryBoard ?? new Chess(boardFen);

      const nextGameMove = selectedGame?.moves?.[selectedPly] ?? null;
      const previousGameMove = selectedGame?.moves?.[selectedPly - 1] ?? null;
      const firstGameMove = selectedGame?.moves?.[0] ?? null;

      const evaluationBeforeCp =
        positionAnalysis?.evaluation_cp_white ??
        (
          analysisFen === null
            ? (
                nextGameMove?.evaluation_before_cp ??
                previousGameMove?.evaluation_after_cp ??
                firstGameMove?.evaluation_before_cp ??
                null
              )
            : null
        );

      const mateBeforeWhite =
        positionAnalysis?.mate_white ??
        (
          analysisFen === null
            ? (
                nextGameMove?.mate_before_white ??
                previousGameMove?.mate_after_white ??
                firstGameMove?.mate_before_white ??
                null
              )
            : null
        );

      const bestMoveUci =
        positionAnalysis?.best_move_uci ??
        nextGameMove?.best_move_uci ??
        null;

      const movingPiece = chess.get(sourceSquare as Square);
      const isPromotion =
        movingPiece?.type === "p"
        && (targetSquare[1] === "1" || targetSquare[1] === "8");

      if (isPromotion && !promotion) {
        setPendingPromotion({ from: sourceSquare, to: targetSquare });
        setSelectedSquare(null);
        setLegalTargets([]);
        return false;
      }

      const playedMove = chess.move({
        from: sourceSquare,
        to: targetSquare,
        ...(isPromotion && promotion ? { promotion } : {}),
      });

      if (!playedMove) return false;
      setPendingPromotion(null);

      const uci =
        playedMove.from +
        playedMove.to +
        (playedMove.promotion ?? "");

      const nextAnalysisContext: AnalysisMoveContext = {
        uci,
        mover: playedMove.color,
        evaluationBeforeCp,
        mateBeforeWhite,
        bestMoveUci,
        beforeFen: boardFen,
        playedMoveSan: playedMove.san,
        bestPvSan: positionAnalysis?.pv_san ?? nextGameMove?.pv_san ?? null,
      };
      const nextFen = chess.fen();
      const baseLine = analysisFen === null
        ? [{
            fen: boardFen,
            historyStartFen: analysisHistoryStartFen,
            historyUci: analysisHistoryMovesUci,
            moveLabel: null,
            lastMoveTo: null,
            lastMoveContext: null,
            lastMoveClassification: null,
          }]
        : analysisLine.slice(0, analysisLinePly + 1);
      const currentSnapshot = baseLine[baseLine.length - 1];
      const fullMoveNumber = Number(boardFen.trim().split(/\s+/)[5] ?? "1");
      const nextSnapshot: AnalysisPositionSnapshot = {
        fen: nextFen,
        historyStartFen: currentSnapshot?.historyStartFen ?? analysisHistoryStartFen,
        historyUci: [...(currentSnapshot?.historyUci ?? analysisHistoryMovesUci), uci],
        moveLabel: `${fullMoveNumber}${playedMove.color === "w" ? "." : "..."} ${playedMove.san}`,
        lastMoveTo: targetSquare,
        lastMoveContext: nextAnalysisContext,
        lastMoveClassification: "unclassified",
      };

      setAnalysisLine([...baseLine, nextSnapshot]);
      setAnalysisLinePly(baseLine.length);
      setAnalysisLastMoveContext(nextAnalysisContext);
      setAnalysisLastMoveClassification("unclassified");
      setAnalysisFen(nextFen);
      setAnalysisLastMoveTo(targetSquare);
      setPositionAnalysis(null);
      setPositionAnalysisError("");
      setSelectedSquare(null);
      setLegalTargets([]);

      return true;
    } catch {
      return false;
    }
  };

  const handlePieceDrop = (
    { sourceSquare, targetSquare }: PieceDropHandlerArgs
  ): boolean => {
    if (!targetSquare || pendingPromotion) return false;
    return executeAnalysisMove(sourceSquare, targetSquare);
  };

  const completePromotion = (promotion: "q" | "r" | "b" | "n") => {
    if (!pendingPromotion) return;
    const pending = pendingPromotion;
    setPendingPromotion(null);
    executeAnalysisMove(pending.from, pending.to, promotion);
  };

  const handleSquareClick = ({ square }: SquareHandlerArgs) => {
    if (pendingPromotion || effectivePositionTerminalMessage) return;
    const chess = positionHistoryBoard ?? new Chess(boardFen);

    if (selectedSquare === square) {
      setSelectedSquare(null);
      setLegalTargets([]);
      return;
    }

    if (selectedSquare !== null) {
      const selectedMoves = chess.moves({
        square: selectedSquare as Square,
        verbose: true,
      });

      const chosenMove = selectedMoves.find(
        (move) => move.to === square
      );

      if (chosenMove) {
        if (executeAnalysisMove(selectedSquare, square)) return;
      }
    }

    const piece = chess.get(square as Square);

    if (piece && piece.color === chess.turn()) {
      const possibleMoves = chess.moves({
        square: square as Square,
        verbose: true,
      });

      setSelectedSquare(square);
      setLegalTargets(possibleMoves.map((move) => move.to));
    } else {
      setSelectedSquare(null);
      setLegalTargets([]);
    }
  };

  const displayEvaluationCp = effectivePositionTerminalMessage
    ? (positionHistoryBoard?.isCheckmate() ? null : 0)
    : positionAnalysis
      ? positionAnalysis.evaluation_cp_white
      : analysisFen !== null
        ? null
        : selectedMove
          ? selectedMove.evaluation_after_cp
          : (moves[0]?.evaluation_before_cp ?? null);

  const displayMateWhite = effectivePositionTerminalMessage
    ? positionHistoryBoard?.isCheckmate()
      ? (positionHistoryBoard.turn() === "w" ? -1 : 1)
      : null
    : positionAnalysis
      ? positionAnalysis.mate_white
      : analysisFen !== null
        ? null
        : selectedMove
          ? selectedMove.mate_after_white
          : (moves[0]?.mate_before_white ?? null);

  const whitePercent = evaluationWhitePercent(
    displayEvaluationCp,
    displayMateWhite
  );
  // Die untere Hälfte der Bewertungsleiste gehört stets der Farbe,
  // die auch auf dem Brett unten steht.
  const bottomSidePercent = userColor === "white"
    ? whitePercent
    : 100 - whitePercent;
  const bottomSideClass = userColor === "white"
    ? "bg-slate-100"
    : "bg-slate-950";
  const topSideClass = userColor === "white"
    ? "bg-slate-950"
    : "bg-slate-100";
  const topSideLabel = userColor === "white" ? "S" : "W";
  const bottomSideLabel = userColor === "white" ? "W" : "S";

  const evaluationLabel =
    displayEvaluationCp === null && displayMateWhite === null
      ? "–"
      : formatEvaluation(displayEvaluationCp, displayMateWhite);

  // Die Engine speichert Bewertungen stets aus weißer Sicht. Für Schwarz
  // wird derselbe Wert mit umgekehrtem Vorzeichen gezeigt.
  const blackEvaluationLabel = formatEvaluation(
    displayEvaluationCp === null ? null : -displayEvaluationCp,
    displayMateWhite === null ? null : -displayMateWhite
  );
  const ownEvaluationLabel = userColor === "white"
    ? evaluationLabel
    : blackEvaluationLabel;

  const analysisReady = selectedGame?.status === "completed";
  const isFreeAnalysis = analysisFen !== null;

  const progress = selectedGame && selectedGame.total_plies > 0
    ? Math.min(
        100,
        (selectedGame.progress_plies / selectedGame.total_plies) * 100
      )
    : 0;

  // Pfeiltasten bewegen in einer freien Stellung durch die eigene Variante;
  // erst außerhalb dieser Variante blättern sie durch die gespeicherte Partie.
  useEffect(() => {
    if (selectedGame?.status !== "completed") return;

    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== "ArrowLeft" && event.key !== "ArrowRight") {
        return;
      }

      if (event.altKey || event.ctrlKey || event.metaKey) return;

      const target = event.target;

      if (
        target instanceof HTMLElement &&
        (
          target.isContentEditable ||
          target.closest("input, textarea, select, [contenteditable='true']")
        )
      ) {
        return;
      }

      event.preventDefault();

      if (analysisFen !== null) {
        const nextIndex = event.key === "ArrowLeft"
          ? Math.max(0, analysisLinePly - 1)
          : Math.min(Math.max(0, analysisLine.length - 1), analysisLinePly + 1);
        goToAnalysisPly(nextIndex);
        return;
      }

      resetBoardAnalysis();
      if (event.key === "ArrowLeft") {
        setSelectedPly((current) => Math.max(0, current - 1));
      } else {
        setSelectedPly((current) => Math.min(moves.length, current + 1));
      }
    }

    window.addEventListener("keydown", handleKeyDown);

    return () => {
      window.removeEventListener("keydown", handleKeyDown);
    };
  }, [
    selectedGame?.status,
    moves.length,
    analysisFen,
    analysisLine.length,
    analysisLinePly,
    goToAnalysisPly,
    resetBoardAnalysis,
  ]);

  const analyzeCurrentPosition = useCallback(
    async (
      fen: string,
      historyStartFen: string,
      historyMovesUci: string[],
      signal?: AbortSignal
    ) => {
      const requestId = ++analysisSequence.current;

      setPositionAnalyzing(true);
      setPositionAnalysis(null);
      setPositionAnalysisError("");

      try {
        const response = await fetch(`${API}/api/analyze/position`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
          },
          signal,
          body: JSON.stringify({
            fen,
            history_start_fen: historyStartFen,
            history_moves_uci: historyMovesUci,
            limit_mode: analysisLimitMode,
            seconds: analysisSeconds,
            depth: analysisDepth,
            nodes: analysisNodes,
            multipv: analysisMultiPv,
          }),
        });

        const data = await response.json();

        if (!response.ok) {
          throw new Error(
            typeof data.detail === "string"
              ? data.detail
              : "Die Stellungsanalyse ist fehlgeschlagen."
          );
        }

        if (requestId === analysisSequence.current) {
          const result = data as PositionAnalysis;
          setPositionAnalysis(result);
          const classification =
            classifyLocalAnalysisMove(analysisLastMoveContext, result) ??
            "unclassified";
          setAnalysisLastMoveClassification(classification);
          if (analysisLastMoveContext) {
            setAnalysisLine((current) =>
              current.map((snapshot, index) =>
                index === analysisLinePly
                  ? { ...snapshot, lastMoveClassification: classification }
                  : snapshot
              )
            );
          }
        }
      } catch (err) {
        if (err instanceof Error && err.name === "AbortError") {
          return;
        }

        if (requestId === analysisSequence.current) {
          setPositionAnalysisError(
            err instanceof Error
              ? err.message
              : "Die Stellungsanalyse ist fehlgeschlagen."
          );
        }
      } finally {
        if (requestId === analysisSequence.current) {
          setPositionAnalyzing(false);
        }
      }
    },
    [
      analysisLastMoveContext,
      analysisLinePly,
      analysisLimitMode,
      analysisSeconds,
      analysisDepth,
      analysisNodes,
      analysisMultiPv,
    ]
  );

  // Jede neue Brettstellung wird automatisch analysiert.
  // Eine kurze Verzögerung verhindert unnötige Analysen beim schnellen Blättern.
  useEffect(() => {
    if (!analysisReady) return;
    if (currentPositionTerminalMessage) {
      setPositionAnalysis(null);
      setPositionAnalyzing(false);
      return;
    }

    const controller = new AbortController();

    const timer = window.setTimeout(() => {
      void analyzeCurrentPosition(
        boardFen,
        analysisHistoryStartFen,
        analysisHistoryMovesUci,
        controller.signal
      );
    }, 450);

    return () => {
      window.clearTimeout(timer);
      controller.abort();
      analysisSequence.current += 1;
    };
  }, [
    boardFen,
    analysisReady,
    analyzeCurrentPosition,
    analysisHistoryStartFen,
    analysisHistoryMovesUci,
    currentPositionTerminalMessage,
  ]);

  return (
    <main className="min-h-screen bg-[#080d18] text-slate-100">

      <header className="border-b border-slate-800 bg-[#0c1422]">
        <div className="mx-auto flex max-w-[1500px] items-center justify-between px-6 py-5">
          <Link
            href="/"
            aria-label="AuditChess – zur Startseite"
            className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-4 focus-visible:ring-offset-[#0c1422]"
          >
            <div className="text-xs font-bold tracking-[0.3em] text-emerald-400">
              CHESS INTELLIGENCE
            </div>
            <h1 className="mt-1 text-2xl font-bold tracking-tight">
              AuditChess
            </h1>
          </Link>

          <div className="flex items-center gap-3">
            <a
              href="/players"
              className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:border-emerald-700 hover:text-emerald-300"
            >
              Spieleranalyse
            </a>
            <a
              href="/sandbox"
              className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:border-emerald-700 hover:text-emerald-300"
            >
              Sandbox
            </a>
            <div className="flex items-center gap-2 rounded-full border border-emerald-800 px-3 py-2 text-xs text-emerald-400">
              <span>LOCAL ANALYSIS</span>
              <span
                aria-label={currentTime ? `Uhrzeit in Wien: ${currentTime}` : "Uhrzeit in Wien"}
                className="border-l border-emerald-800 pl-2 font-semibold tabular-nums text-emerald-200"
              >
                {currentTime || "--:--"}
              </span>
            </div>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-[1500px] space-y-6 px-6 py-8">

        {error && (
          <div className="rounded-xl border border-red-900 bg-red-950/40 p-4 text-sm text-red-300">
            {error}
          </div>
        )}

        {success && (
          <div className="rounded-xl border border-emerald-900 bg-emerald-950/40 p-4 text-sm text-emerald-300">
            {success}
          </div>
        )}

        <section className="grid gap-6 lg:grid-cols-[340px_1fr]">

          {/* Linke Spalte: Import und Partienhistorie */}

          <aside className="space-y-5">

            <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-3">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h2 className="text-sm font-semibold">Partien importieren</h2>
                </div>
                <button
                  type="button"
                  aria-expanded={showImportTools}
                  aria-controls="game-import-options"
                  onClick={() => setShowImportTools((visible) => !visible)}
                  className="rounded-lg border border-slate-700 px-3 py-2 text-xs font-medium text-slate-300 transition hover:bg-slate-800"
                >
                  {showImportTools ? "Einklappen" : "Import öffnen"}
                </button>
              </div>

              {showImportTools && (
                <div id="game-import-options" className="mt-3 border-t border-slate-800 pt-3">
              <div className="space-y-3">
                <div>
                  <label
                    htmlFor="chesscom-username"
                    className="mb-1 block text-xs font-medium text-slate-400"
                  >
                    Chess.com-Benutzername
                  </label>

                  <input
                    id="chesscom-username"
                    type="text"
                    list="chesscom-player-suggestions"
                    autoComplete="on"
                    value={chessComUsername}
                    onChange={(event) => {
                      const value = event.target.value;
                      setChessComUsername(value);
                      setChessComCanRefresh(false);
                      setChessComStatusLoading(Boolean(value.trim()));
                      setChessComExistingGames(0);
                      setChessComImportedGames(0);

                      try {
                        window.localStorage.setItem(
                          "auditchess.chesscom.username",
                          value
                        );
                      } catch {
                        // Lokales Speichern ist optional.
                      }
                    }}
                    placeholder="z. B. MagnusCarlsen"
                    suppressHydrationWarning
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm text-white outline-none transition focus:border-emerald-500"
                  />

                  <datalist id="chesscom-player-suggestions">
                    {chessComPlayers.map((player) => (
                      <option key={player} value={player} />
                    ))}
                  </datalist>

                  {chessComStatusLoading && (
                    <p className="mt-2 text-[11px] text-slate-400">
                      Prüfe, ob bereits Partien für diesen Spieler vorliegen ...
                    </p>
                  )}

                  {!chessComStatusLoading && chessComUsername.trim() && chessComExistingGames > 0 && (
                    <p className="mt-2 text-[11px] leading-5 text-emerald-300">
                      {chessComExistingGames} bereits vorhandene Partie(n) mit diesem Spielernamen gefunden.
                      {chessComImportedGames > 0
                        ? ` Davon stammen ${chessComImportedGames} aus einem Chess.com-Import; neue Partien können aktualisiert werden.`
                        : " Vorhandene Partien werden beim ersten Abgleich mit Chess.com verknüpft, sofern ihre PGN die Chess.com-Spieladresse enthält."}
                    </p>
                  )}

                  {!chessComStatusLoading && chessComUsername.trim() && chessComExistingGames === 0 && (
                    <p className="mt-2 text-[11px] text-slate-500">
                      Noch keine lokal gespeicherten Partien für diesen Spielernamen gefunden.
                    </p>
                  )}
                </div>

                <div>
                  <label
                    htmlFor="chesscom-count"
                    className="mb-1 block text-xs font-medium text-slate-400"
                  >
                    Anzahl der jüngsten Partien pro Import
                  </label>

                  <input
                    id="chesscom-count"
                    type="number"
                    min={1}
                    max={100}
                    value={chessComCount}
                    onChange={(event) => {
                      const value = Number(event.target.value);
                      setChessComCount(
                        Math.max(1, Math.min(100, value || 1))
                      );
                    }}
                    className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2.5 text-sm text-white outline-none focus:border-emerald-500"
                  />
                </div>

                <button
                  type="button"
                  onClick={() => void handleChessComSync("import")}
                  disabled={chessComBusy !== null || uploading || !chessComUsername.trim()}
                  className="w-full rounded-xl bg-emerald-600 px-4 py-3 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {chessComBusy === "import"
                    ? "Lade Partien ..."
                    : chessComImportedGames > 0
                      ? `Bis zu ${chessComCount} neue Partien importieren`
                      : `Bis zu ${chessComCount} jüngste Partien herunterladen`}
                </button>

                <button
                  type="button"
                  onClick={() => void handleChessComSync("refresh")}
                  disabled={
                    chessComBusy !== null ||
                    uploading ||
                    !chessComUsername.trim() ||
                    !chessComCanRefresh
                  }
                  className="w-full rounded-xl border border-slate-600 bg-slate-800 px-4 py-3 text-sm font-semibold text-slate-200 transition hover:border-emerald-700 hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {chessComBusy === "refresh"
                    ? "Suche neue Partien ..."
                    : "Neue Partien aktualisieren"}
                </button>

              </div>

              <div className="my-5 border-t border-slate-800" />

              <h3 className="text-sm font-semibold text-slate-300">
                Alternativ: PGN-Datei hochladen
              </h3>

              <form onSubmit={handleUpload} className="mt-3 space-y-3">
                <input
                  ref={fileInput}
                  type="file"
                  accept=".pgn"
                  className="block w-full text-sm text-slate-400 file:mr-3 file:rounded-lg file:border-0 file:bg-slate-700 file:px-3 file:py-2 file:text-sm file:text-white hover:file:bg-slate-600"
                />

                <button
                  type="submit"
                  disabled={uploading || chessComBusy !== null}
                  className="w-full rounded-xl border border-slate-700 px-4 py-2.5 text-sm font-semibold text-slate-300 transition hover:bg-slate-800 disabled:cursor-not-allowed disabled:opacity-40"
                >
                  {uploading ? "Importiere ..." : "PGN-Datei importieren"}
                </button>
              </form>

                </div>
              )}
            </div>

            <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-5">
              <div className="flex items-center justify-between">
                <h2 className="font-semibold">
                  Deine Partien
                </h2>

                <button
                  onClick={() => refreshGames().catch(console.error)}
                  className="text-xs text-emerald-400 hover:text-emerald-300"
                >
                  Aktualisieren
                </button>
              </div>

              {failedGameCount > 0 && (
                <div className="mt-3 rounded-xl border border-red-900/70 bg-red-950/20 p-3">
                  <div className="flex items-center justify-between gap-3">
                    <div className="min-w-0">
                      <p className="text-xs font-semibold text-red-200">
                        {failedGameCount} fehlgeschlagene Analyse(n)
                      </p>
                      <p className="mt-1 text-[10px] leading-4 text-slate-400">
                        Alle fehlgeschlagenen Partien, unabhängig vom gesetzten Filter. Laufende und fertige Partien bleiben unberührt.
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => void handleRetryFailedAnalyses()}
                      disabled={retryingFailedAnalyses || loading || gameFilterLoading}
                      className="shrink-0 rounded-lg border border-red-800 bg-red-950/50 px-3 py-2 text-[11px] font-semibold text-red-100 transition hover:border-red-600 hover:bg-red-950 disabled:cursor-wait disabled:opacity-50"
                    >
                      {retryingFailedAnalyses
                        ? "Wird eingereiht ..."
                        : "Alle neu starten"}
                    </button>
                  </div>
                </div>
              )}

              <div className="mt-4">
                <label
                  htmlFor="game-name-filter"
                  className="mb-1 block text-xs font-medium text-slate-400"
                >
                  Partien nach Spielernamen filtern
                </label>
                <input
                  id="game-name-filter"
                  type="search"
                  value={gameNameFilter}
                  onChange={(event) => {
                    const value = event.target.value;
                    gameNameFilterRef.current = value;
                    setGameNameFilter(value);
                    try {
                      if (value.trim()) {
                        window.localStorage.setItem("auditchess.gameNameFilter", value);
                      } else {
                        window.localStorage.removeItem("auditchess.gameNameFilter");
                      }
                    } catch {
                      // Auch ohne Browserspeicher bleibt die laufende Filterung wirksam.
                    }
                    setGameFilterLoading(true);
                    setVisibleGamesCount(10);
                  }}
                  placeholder="Name von Weiß oder Schwarz"
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none transition focus:border-emerald-500"
                />
                <p className="mt-1 text-[10px] text-slate-500">
                  {gameFilterLoading
                    ? "Suche in allen gespeicherten Partien ..."
                    : `${filteredGames.length} passende Partie(n) geladen`}
                </p>
              </div>

              <div className="mt-3">
                <label
                  htmlFor="game-list-filter"
                  className="mb-1 block text-xs font-medium text-slate-400"
                >
                  Partien sortieren und filtern
                </label>
                <select
                  id="game-list-filter"
                  value={gameListFilter}
                  onChange={(event) => {
                    setGameListFilter(event.target.value as GameListFilter);
                    setVisibleGamesCount(10);
                  }}
                  className="w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white outline-none transition focus:border-emerald-500"
                >
                  <option value="recent">Neueste zuerst · alle Partien</option>
                  <option value="best">Beste Partien · höchste Accuracy</option>
                  <option value="worst">Schwächste Partien · niedrigste Accuracy</option>
                  <option value="white_wins">Nur Siege von Weiß</option>
                  <option value="black_wins">Nur Siege von Schwarz</option>
                  <option value="draws">Nur Remis</option>
                  <option value="unfinished">Noch nicht vollständig analysiert</option>
                </select>
                {(gameListFilter === "best" || gameListFilter === "worst") && (
                  <p className="mt-1 text-[10px] leading-4 text-slate-500">
                    Bei Chess.com-Partien zählt Deine Accuracy; bei PGN-Importen der Mittelwert beider Seiten.
                  </p>
                )}
              </div>

              <div className="mt-4 space-y-2">

                {loading && (
                  <p className="text-sm text-slate-500">
                    Lade Partien ...
                  </p>
                )}

                {!loading && !gameFilterLoading && filteredGames.length === 0 && (
                  <p className="text-sm text-slate-500">
                    {normalizedGameNameFilter
                      ? `Keine Partien für „${gameNameFilter.trim()}“ gefunden.`
                      : gameListFilter !== "recent"
                        ? "Keine Partien entsprechen diesem Filter."
                        : "Noch keine Partien importiert."}
                  </p>
                )}

                {filteredGames.slice(0, visibleGamesCount).map((game) => (
                  <button
                    key={game.id}
                    onClick={() => selectGame(game.id)}
                    className={`w-full rounded-xl border p-3 text-left transition ${
                      selectedGameId === game.id
                        ? "border-emerald-700 bg-emerald-950/30"
                        : "border-slate-800 bg-slate-900/50 hover:bg-slate-800"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs text-slate-500">
                        Partie #{game.id}
                      </span>
                      <span className={`text-xs ${statusColor(game.status)}`}>
                        {statusLabel(game.status)}
                      </span>
                    </div>

                    <div className="mt-2 text-sm font-medium">
                      {game.white} – {game.black}
                    </div>

                    <div className="mt-1 text-xs text-slate-400">
                      {game.result} · {gameResultLabel(game.result)} · {game.game_date ?? "Kein Datum"}
                    </div>
                    {(game.status === "queued" || game.status === "running") && (
                      <div className="mt-2">
                        <div className="flex items-center justify-between gap-2 text-[10px] text-slate-400">
                          <span>
                            {game.status === "running"
                              ? "Analysefortschritt"
                              : "Wartet auf Worker"}
                          </span>
                          <span className="tabular-nums">
                            {game.progress_plies} / {game.total_plies} Halbzüge
                          </span>
                        </div>
                        <div className="mt-1 h-1.5 overflow-hidden rounded-full bg-slate-800">
                          <div
                            className="h-full rounded-full bg-emerald-500 transition-all"
                            style={{
                              width: `${game.total_plies > 0
                                ? Math.min(100, (game.progress_plies / game.total_plies) * 100)
                                : 0}%`,
                            }}
                          />
                        </div>
                      </div>
                    )}
                    {game.status === "failed" && game.analysis_error && (
                      <p className="mt-2 line-clamp-2 text-[10px] text-red-300">
                        {game.analysis_error}
                      </p>
                    )}
                    {(terminationLabel(game.termination) || (game.result !== "*" ? "Endgrund nicht in PGN enthalten" : null)) && (
                      <div className="mt-1 text-[11px] font-medium text-amber-300">
                        Partieende: {terminationLabel(game.termination) ?? "Endgrund nicht in PGN enthalten"}
                      </div>
                    )}

                    <div className="mt-2 grid grid-cols-2 gap-2 text-[10px]">
                      <div className="text-slate-500">
                        Weiß:{" "}
                        <strong className="text-emerald-300">
                          {game.white_accuracy == null
                            ? "–"
                            : `${game.white_accuracy.toFixed(1)} %`}
                        </strong>
                      </div>
                      <div className="text-slate-500">
                        Schwarz:{" "}
                        <strong className="text-emerald-300">
                          {game.black_accuracy == null
                            ? "–"
                            : `${game.black_accuracy.toFixed(1)} %`}
                        </strong>
                      </div>
                    </div>
                  </button>
                ))}

                {filteredGames.length > 10 && (
                  <div className="flex items-center justify-between gap-3 pt-2">
                    <span className="text-[10px] text-slate-500">
                      {Math.min(visibleGamesCount, filteredGames.length)} von {filteredGames.length} Partien
                    </span>
                    {visibleGamesCount < filteredGames.length ? (
                      <button
                        type="button"
                        onClick={() =>
                          setVisibleGamesCount((count) =>
                            Math.min(filteredGames.length, count + 10)
                          )
                        }
                        className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300 transition hover:bg-slate-800"
                      >
                        Weitere Partien anzeigen
                      </button>
                    ) : (
                      <button
                        type="button"
                        onClick={() => setVisibleGamesCount(10)}
                        className="rounded-lg border border-slate-700 px-3 py-2 text-xs text-slate-300 transition hover:bg-slate-800"
                      >
                        Liste einklappen
                      </button>
                    )}
                  </div>
                )}

              </div>
            </div>
          </aside>

          {/* Rechte Spalte: Analyse */}

          <section className="min-w-0 space-y-5">

            {!selectedGame && (
              <div className="flex min-h-[420px] flex-col items-center justify-center rounded-2xl border border-slate-800 bg-[#111b2b] p-8 text-center">
                <div className="text-5xl text-emerald-500">♟</div>
                <h2 className="mt-5 text-2xl font-bold">
                  Willkommen bei AuditChess
                </h2>
                <p className="mt-3 max-w-md text-sm leading-6 text-slate-400">
                  Importiere deine erste Partie oder wähle
                  eine vorhandene Partie aus, um die
                  Stockfish-Analyse zu betrachten.
                </p>
              </div>
            )}

            {selectedGame && (
              <>
                <div className="grid gap-3 xl:grid-cols-[minmax(250px,0.72fr)_minmax(0,1.28fr)]">

                  {/* Eigenständige Titelkarte */}
                  <div className="rounded-xl border border-slate-800 bg-[#111b2b] p-3">
                    <div className="text-xs text-slate-500">
                      PARTIE #{selectedGame.id}
                    </div>

                    <h2 className="mt-1 text-lg font-bold">
                      {selectedGame.white} – {selectedGame.black}
                    </h2>

                    <p className="mt-1 text-xs text-slate-400">
                      {selectedGame.event ?? "Schachpartie"} · {selectedGame.result} · {gameResultLabel(selectedGame.result)}
                    </p>
                    {(terminationLabel(selectedGame.termination) || (selectedGame.result !== "*" ? "Endgrund nicht in PGN enthalten" : null)) && (
                      <p className="mt-1 text-xs font-medium text-amber-300">
                        Partieende: {terminationLabel(selectedGame.termination) ?? "Endgrund nicht in PGN enthalten"}
                      </p>
                    )}

                    {ownGameAccuracy !== null && (
                      <p className="mt-2 text-xs text-slate-400">
                        Deine Accuracy:
                        <strong className="ml-1 text-emerald-400">
                          {ownGameAccuracy.toFixed(1)} %
                        </strong>
                      </p>
                    )}

                    <div className={`mt-2 text-xs ${statusColor(selectedGame.status)}`}>
                      {statusLabel(selectedGame.status)}
                    </div>

                    {(selectedGame.status === "running" ||
                      selectedGame.status === "queued") && (
                      <div className="mt-3">
                        <div className="flex justify-between text-xs text-slate-400">
                          <span>Analysefortschritt</span>
                          <span>
                            {selectedGame.progress_plies} / {selectedGame.total_plies}
                          </span>
                        </div>

                        <div className="mt-2 h-2 overflow-hidden rounded-full bg-slate-800">
                          <div
                            className="h-full rounded-full bg-emerald-500 transition-all"
                            style={{ width: `${progress}%` }}
                          />
                        </div>
                      </div>
                    )}

                    {selectedGame.status === "failed" && (
                      <p className="mt-3 text-sm text-red-400">
                        {selectedGame.analysis_error ?? "Analyse fehlgeschlagen."}
                      </p>
                    )}

                    {selectedGame.status !== "completed" && (
                      <div className="mt-4">
                        <button
                          type="button"
                          onClick={() => void handleReanalyzeGame()}
                          disabled={reanalyzingGame}
                          className="w-full rounded-lg border border-amber-800 bg-amber-950/30 px-4 py-2.5 text-sm font-semibold text-amber-200 transition hover:border-amber-600 hover:bg-amber-950/50 disabled:cursor-wait disabled:opacity-50"
                        >
                          {reanalyzingGame
                            ? "Analyse wird neu gestartet ..."
                            : "Analyse neu starten"}
                        </button>
                        <p className="mt-2 text-[11px] leading-5 text-slate-500">
                          Auch bei einer festhängenden Warteschlange oder Analyse.
                          Der bisherige Auftrag wird abgelöst.
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Eigenständige Diagrammkarte – separates Geschwister-Div */}
                  <div className="rounded-xl border border-slate-800 bg-[#111b2b] p-3">
                    <div className="mb-2 flex justify-end">
                      {detectedUserColor ? (
                        <span className="text-[10px] text-slate-500">
                          Eigene Farbe automatisch erkannt
                        </span>
                      ) : (
                        <label className="flex items-center gap-2 text-xs text-slate-400">
                          Deine Farbe:
                          <select
                            value={manualPlayerColor}
                            onChange={(event) =>
                              setManualPlayerColor(
                                event.target.value as "white" | "black"
                              )
                            }
                            className="rounded-md border border-slate-700 bg-slate-950 px-2 py-1 text-xs text-white"
                          >
                            <option value="white">Weiß</option>
                            <option value="black">Schwarz</option>
                          </select>
                        </label>
                      )}
                    </div>

                    <EvaluationChart
                      moves={moves}
                      selectedPly={selectedPly}
                      userColor={userColor}
                    />
                  </div>

                </div>

                {showGameOverview && (
                  <div className="rounded-xl border border-slate-800 bg-[#111b2b] p-3">
                    <div className="flex flex-wrap items-center justify-between gap-3">
                      <div>
                        <h3 className="text-sm font-semibold">
                          Partienübersicht
                        </h3>
                        <p className="mt-1 text-xs text-slate-500">
                          Zusammenfassung beim Öffnen der Partie
                        </p>
                      </div>

                      <button
                        type="button"
                        onClick={() => setShowGameOverview(false)}
                        className="rounded-lg bg-emerald-700 px-3 py-2 text-xs font-semibold text-white transition hover:bg-emerald-600"
                      >
                        Übersicht schließen · Züge analysieren
                      </button>
                    </div>

                    <div className="mt-3 grid gap-2 sm:grid-cols-3">
                      <div className="rounded-lg border border-slate-800 bg-slate-900 p-3">
                        <div className="text-xs text-slate-500">
                          Weiß · {selectedGame.white}
                        </div>
                        <div className="mt-1 text-2xl font-bold text-emerald-400">
                          {whiteGameAccuracy === null
                            ? "–"
                            : `${whiteGameAccuracy.toFixed(1)} %`}
                        </div>
                      </div>

                      <div className="rounded-lg border border-slate-800 bg-slate-900 p-3">
                        <div className="text-xs text-slate-500">
                          Schwarz · {selectedGame.black}
                        </div>
                        <div className="mt-1 text-2xl font-bold text-emerald-400">
                          {blackGameAccuracy === null
                            ? "–"
                            : `${blackGameAccuracy.toFixed(1)} %`}
                        </div>
                      </div>

                      <div className="rounded-lg border border-slate-800 bg-slate-900 p-3">
                        <div className="text-xs text-slate-500">
                          Analysierte Halbzüge
                        </div>
                        <div className="mt-1 text-2xl font-bold text-slate-200">
                          {moves.length} / {selectedGame.total_plies}
                        </div>
                      </div>
                    </div>

                    <div className="mt-3">
                      <div className="mb-2 text-xs font-semibold text-slate-300">
                        Verteilung der Zugarten · eigene Züge ({userColor === "white" ? "Weiß" : "Schwarz"})
                      </div>

                      <div className="flex flex-wrap gap-2">
                        {Object.entries(gameClassificationCounts)
                          .filter(([, count]) => count > 0)
                          .sort((a, b) => b[1] - a[1])
                          .map(([category, count]) => (
                            <span
                              key={category}
                              title={classificationLabel(category)}
                              className="inline-flex items-center gap-1.5 rounded-md border border-slate-700 bg-slate-900 px-2 py-1 text-[11px] text-slate-300"
                            >
                              {moveIconFile(category) && (
                                <Image
                                  src={`/move-icons/${moveIconFile(category)}.png`}
                                  alt=""
                                  aria-hidden="true"
                                  width={20}
                                  height={20}
                                  sizes="20px"
                                  className="h-5 w-5 shrink-0 object-contain"
                                />
                              )}
                              {classificationLabel(category)}: {count}
                            </span>
                          ))}

                        {ownGameMoves.length === 0 ? (
                          <span className="text-xs text-slate-500">
                            Für die gewählte eigene Farbe wurden keine Züge gefunden.
                          </span>
                        ) : classifiedGameMoves === 0 ? (
                          <span className="text-xs text-slate-500">
                            Die eigenen Züge warten noch auf ihre Klassifikation.
                          </span>
                        ) : null}
                      </div>
                    </div>


                  </div>
                )}

                {analysisReady && (
                  <>
                    <div className="grid gap-5 xl:grid-cols-[minmax(300px,1fr)_minmax(280px,0.85fr)]">

                    {/* Schachbrett und Zugnavigation */}

                    <div className="min-w-0 space-y-3">

                    <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-3 sm:p-4">

                      <div className="mb-3">
                        <div className="flex items-center justify-between gap-3">
                          <h3 className="font-semibold">
                            Spielposition
                          </h3>
                          <span className="text-xs text-slate-400">
                            {selectedPly} / {moves.length} Halbzüge
                          </span>
                        </div>
                        {selectedMove && selectedMoveEvalDelta !== null && (
                          <p className="mt-1 text-[10px] leading-4 text-slate-400">
                            {selectedMove.move_number}{selectedMove.color === "white" ? "." : "..."} {selectedMove.san}:{" "}
                            <span className={selectedMoveEvalDelta < 0 ? "font-semibold text-red-400" : "font-semibold text-emerald-400"}>
                              {selectedMoveEvalDelta > 0 ? "+" : ""}{selectedMoveEvalDelta.toFixed(2)} Bauern aus Sicht von {selectedMove.color === "white" ? "Weiß" : "Schwarz"}
                            </span>
                            {" · "}{classificationLabel(selectedMove.classification)}
                          </p>
                        )}
                      </div>

                      <div className="mb-3 grid grid-cols-2 gap-2" aria-label="Verbleibende Bedenkzeit">
                        <div className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-[10px] font-medium text-slate-300" title={selectedGame?.white ?? "Weiß"}>{selectedGame?.white ?? "Weiß"}</span>
                            <span className="shrink-0 text-[9px] uppercase tracking-wide text-slate-500">Weiß</span>
                          </div>
                          <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-slate-100">
                            {formatClockTime(clockSnapshotMove?.clock_white_seconds)}
                          </div>
                        </div>
                        <div className="rounded-lg border border-slate-700 bg-slate-950/70 px-3 py-2">
                          <div className="flex items-center justify-between gap-2">
                            <span className="truncate text-[10px] font-medium text-slate-300" title={selectedGame?.black ?? "Schwarz"}>{selectedGame?.black ?? "Schwarz"}</span>
                            <span className="shrink-0 text-[9px] uppercase tracking-wide text-slate-500">Schwarz</span>
                          </div>
                          <div className="mt-0.5 font-mono text-lg font-semibold tabular-nums text-slate-100">
                            {formatClockTime(clockSnapshotMove?.clock_black_seconds)}
                          </div>
                        </div>
                        <p className="col-span-2 text-[10px] text-slate-500">
                          {hasClockData
                            ? isFreeAnalysis
                              ? "Uhrstand vor Beginn der freien Variante; die Zeit wird in dieser Analyse nicht weitergerechnet."
                              : selectedPly > 0
                                ? `Uhrstand nach ${selectedMove?.move_number ?? ""}${selectedMove?.color === "white" ? "." : "..."} ${selectedMove?.san ?? ""}.`
                                : "Anfangsstellung der Partie."
                            : "Keine Bedenkzeiten in den PGN-Uhrmarken vorhanden."}
                        </p>
                      </div>

                      <div className="mx-auto flex w-full max-w-[640px] items-stretch gap-2">
                        {/* Die Bewertungsleiste folgt der Brettausrichtung: eigene Farbe unten. */}
                        <div
                          className="flex w-8 shrink-0 flex-col items-center gap-1 self-stretch"
                          aria-label={`Bewertungsleiste: oben ${topSideLabel}, unten ${bottomSideLabel}; Weiß ${evaluationLabel}, Schwarz ${blackEvaluationLabel}`}
                        >
                          <span
                            className="whitespace-nowrap text-[9px] font-semibold text-slate-300"
                            title={`Bewertung aus Deiner Sicht: ${ownEvaluationLabel}`}
                          >
                            {ownEvaluationLabel}
                          </span>

                          <span className="text-[8px] leading-none text-slate-400">
                            {topSideLabel}
                          </span>
                          <div
                            className={`relative w-3 min-h-0 flex-1 overflow-hidden rounded-sm border border-slate-600 ${topSideClass}`}
                            title={`Weiß: ${evaluationLabel} · Schwarz: ${blackEvaluationLabel}`}
                          >
                            <div
                              className={`absolute inset-x-0 bottom-0 transition-all duration-300 ${bottomSideClass}`}
                              style={{ height: `${bottomSidePercent}%` }}
                            />
                            {displayMateWhite === null && (
                              <div
                                className="absolute inset-x-0 border-t-2 border-emerald-400"
                                style={{ top: `${100 - bottomSidePercent}%` }}
                              />
                            )}
                          </div>

                          <span className="text-[8px] leading-none text-slate-400">
                            {bottomSideLabel}
                          </span>
                        </div>

                        <div className="min-w-0 w-full max-w-[560px] flex-1">
                          <div className="relative">
                          <Chessboard
                            options={{
                              position: boardFen,
                              boardOrientation: userColor,
                              allowDragging: !pendingPromotion && !effectivePositionTerminalMessage,
                              showNotation: true,
                              // react-chessboard dimmt das Ursprungsstück
                              // beim Ziehen standardmäßig auf 50 % Deckkraft.
                              // Für eine gleichmäßige Darstellung bleibt es voll sichtbar.
                              draggingPieceGhostStyle: { opacity: 1 },
                              onPieceDrop: handlePieceDrop,
                              onSquareClick: handleSquareClick,
                              squareRenderer: ({ square, piece, children }) => (
                                <div className="relative h-full w-full">
                                  {children}

                                  {square === selectedSquare && (
                                    <span className="pointer-events-none absolute inset-1 z-10 rounded-md ring-4 ring-amber-400/90" />
                                  )}

                                  {legalTargets.includes(square) && (
                                    <span
                                      className={`pointer-events-none absolute z-10 rounded-full ${
                                        piece
                                          ? "inset-1 border-4 border-emerald-400/80"
                                          : "left-1/2 top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 bg-emerald-500/70 shadow"
                                      }`}
                                    />
                                  )}

                                  {square === lastMoveMarkerSquare &&
                                    lastMoveMarkerLabel &&
                                    moveIconFile(lastMoveMarkerLabel) && (
                                      <Image
                                        src={`/move-icons/${moveIconFile(lastMoveMarkerLabel)}.png`}
                                        alt={`Zugbewertung: ${lastMoveMarkerLabel}`}
                                        title={`Zugbewertung: ${lastMoveMarkerLabel}`}
                                        width={24}
                                        height={24}
                                        sizes="24px"
                                        className="pointer-events-none absolute right-0.5 top-0.5 z-20 h-5 w-5 object-contain drop-shadow-lg sm:h-6 sm:w-6"
                                      />
                                    )}
                                </div>
                              ),
                            }}
                          />
                          {boardAnnotationArrows.length > 0 && (
                            <svg
                              viewBox="0 0 8 8"
                              preserveAspectRatio="none"
                              className="pointer-events-none absolute inset-0 z-30 h-full w-full"
                              role="img"
                              aria-label="Rote Pfeile zeigen die beste gegnerische Antwort und erkannte Angriffe."
                            >
                              <defs>
                                <marker
                                  id="audit-chess-arrowhead-red"
                                  markerWidth="0.34"
                                  markerHeight="0.34"
                                  refX="0.29"
                                  refY="0.17"
                                  orient="auto"
                                  markerUnits="userSpaceOnUse"
                                >
                                  <path d="M 0 0 L 0.34 0.17 L 0 0.34 z" fill="#ef4444" />
                                </marker>
                                <marker
                                  id="audit-chess-arrowhead-amber"
                                  markerWidth="0.34"
                                  markerHeight="0.34"
                                  refX="0.29"
                                  refY="0.17"
                                  orient="auto"
                                  markerUnits="userSpaceOnUse"
                                >
                                  <path d="M 0 0 L 0.34 0.17 L 0 0.34 z" fill="#f59e0b" />
                                </marker>
                              </defs>
                              {boardAnnotationArrows.map((arrow) => {
                                const from = boardSquareCenter(arrow.from, userColor);
                                const to = boardSquareCenter(arrow.to, userColor);
                                return (
                                  <g key={arrow.key}>
                                    <line
                                      x1={from.x}
                                      y1={from.y}
                                      x2={to.x}
                                      y2={to.y}
                                      stroke={arrow.kind === "reply" ? "#ef4444" : "#f59e0b"}
                                      strokeWidth={arrow.kind === "reply" ? 0.13 : 0.085}
                                      strokeLinecap="round"
                                      strokeDasharray={arrow.kind === "reply" ? undefined : "0.16 0.12"}
                                      opacity={arrow.kind === "reply" ? 1 : 0.92}
                                      markerEnd={arrow.kind === "reply"
                                        ? "url(#audit-chess-arrowhead-red)"
                                        : "url(#audit-chess-arrowhead-amber)"}
                                    />
                                  </g>
                                );
                              })}
                            </svg>
                          )}
                          </div>
                          {boardAnnotationArrows.length > 0 && (
                            <p className="mt-2 text-[10px] leading-4 text-red-300/90">
                              Rot: Antwortzug. Gelb gestrichelt: ungedeckte angegriffene Figur bei einer Gabel, einem Spieß oder einer Fesselung.
                            </p>
                          )}
                          {pendingPromotion && (
                            <div className="mt-3 rounded-xl border border-emerald-800/70 bg-emerald-950/30 p-3">
                              <p className="text-sm font-semibold text-emerald-200">
                                Wähle die Umwandlungsfigur
                              </p>
                              <div className="mt-2 grid grid-cols-4 gap-2">
                                {([
                                  ["q", "Dame"],
                                  ["r", "Turm"],
                                  ["b", "Läufer"],
                                  ["n", "Springer"],
                                ] as const).map(([promotion, label]) => (
                                  <button
                                    key={promotion}
                                    type="button"
                                    onClick={() => completePromotion(promotion)}
                                    className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-2 text-sm text-slate-200 transition hover:border-emerald-500 hover:text-emerald-200"
                                  >
                                    {label}
                                  </button>
                                ))}
                              </div>
                              <button
                                type="button"
                                onClick={() => setPendingPromotion(null)}
                                className="mt-2 text-xs text-slate-500 transition hover:text-slate-300"
                              >
                                Abbrechen
                              </button>
                            </div>
                          )}
                        </div>
                      </div>

                      <div className="mt-4 flex flex-wrap items-center gap-2">
                        {analysisFen !== null && (
                          <button
                            type="button"
                            onClick={resetBoardAnalysis}
                            className="rounded-md border border-slate-600 px-2.5 py-1 text-[11px] text-slate-300 transition hover:border-emerald-600 hover:text-emerald-300"
                          >
                            Back to game
                          </button>
                        )}

                        <span className="text-xs text-slate-500">
                          {isFreeAnalysis
                            ? "Pfeiltasten links/rechts: eigene Variante zurück und vor."
                            : "Pfeiltasten links/rechts: Partie zurück und vor."}
                        </span>
                      </div>

                      {analysisFen !== null && (
                        <p className="mt-2 text-xs text-emerald-300">
                          Freie Analyseposition – Änderungen werden nicht in der Partie gespeichert.
                        </p>
                      )}

                      {positionAnalysisError && (
                        <p className="mt-3 text-sm text-red-400">
                          {positionAnalysisError}
                        </p>
                      )}

                      {effectivePositionTerminalMessage && (
                        <p
                          role="status"
                          className="mt-3 rounded-lg border border-amber-800/60 bg-amber-950/20 px-3 py-2 text-sm font-medium text-amber-200"
                        >
                          {effectivePositionTerminalMessage}
                        </p>
                      )}

                      {positionAnalyzing && (
                        <p className="mt-3 text-xs text-slate-400">
                          Stockfish analysiert die aktuelle Stellung ...
                        </p>
                      )}

                      <div className="mt-3 grid grid-cols-4 gap-2">
                        <button
                          disabled={isFreeAnalysis ? analysisLinePly === 0 : selectedPly === 0}
                          onClick={() => isFreeAnalysis ? goToAnalysisPly(0) : goToPly(0)}
                          className="rounded-lg bg-slate-800 py-2 text-xs hover:bg-slate-700 disabled:opacity-30"
                        >
                          |&lt;
                        </button>

                        <button
                          disabled={isFreeAnalysis ? analysisLinePly === 0 : selectedPly === 0}
                          onClick={() =>
                            isFreeAnalysis
                              ? goToAnalysisPly(Math.max(0, analysisLinePly - 1))
                              : goToPly((value) => Math.max(0, value - 1))
                          }
                          className="rounded-lg bg-slate-800 py-2 text-xs hover:bg-slate-700 disabled:opacity-30"
                        >
                          &lt;
                        </button>

                        <button
                          disabled={isFreeAnalysis
                            ? analysisLinePly >= analysisLine.length - 1
                            : selectedPly >= moves.length}
                          onClick={() =>
                            isFreeAnalysis
                              ? goToAnalysisPly(Math.min(analysisLine.length - 1, analysisLinePly + 1))
                              : goToPly((value) => Math.min(moves.length, value + 1))
                          }
                          className="rounded-lg bg-slate-800 py-2 text-xs hover:bg-slate-700 disabled:opacity-30"
                        >
                          &gt;
                        </button>

                        <button
                          disabled={isFreeAnalysis
                            ? analysisLinePly >= analysisLine.length - 1
                            : selectedPly >= moves.length}
                          onClick={() =>
                            isFreeAnalysis
                              ? goToAnalysisPly(analysisLine.length - 1)
                              : goToPly(moves.length)
                          }
                          className="rounded-lg bg-slate-800 py-2 text-xs hover:bg-slate-700 disabled:opacity-30"
                        >
                          &gt;|
                        </button>
                      </div>

                      <div className="mt-2 flex flex-wrap items-center justify-between gap-2 rounded-lg bg-slate-900 px-3 py-2 text-xs">
                        <span className="text-slate-300">
                          {isFreeAnalysis
                            ? (analysisLine[analysisLinePly]?.moveLabel ?? "Ausgangsstellung der Variante")
                            : selectedMove
                              ? `${selectedMove.move_number}${selectedMove.color === "white" ? "." : "..."} ${selectedMove.san}`
                              : "Ausgangsstellung"}
                        </span>

                        {!isFreeAnalysis && nextMove && (
                          <span className="text-slate-400">
                            Nächster Zug {nextMove.san} ({nextMove.color === "white" ? "Weiß" : "Schwarz"}):{" "}
                            <strong className={
                              nextMoveEvalDelta === null
                                ? "text-slate-300"
                                : nextMoveEvalDelta >= 0
                                  ? "text-emerald-400"
                                  : "text-red-400"
                            }>
                              {nextMoveEvalText}
                            </strong>
                          </span>
                        )}
                      </div>

                    </div>

                      <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-3">

                        <h3 className="font-semibold">
                          Zugliste
                        </h3>

                        <div className="mt-2 max-h-[210px] overflow-y-auto">
                          <div className="grid grid-cols-[48px_1fr_1fr] gap-2 border-b border-slate-800 pb-2 text-xs text-slate-500">
                            <span>Zug</span>
                            <span>Weiß</span>
                            <span>Schwarz</span>
                          </div>

                          {Array.from(
                            { length: Math.ceil(moves.length / 2) },
                            (_, rowIndex) => {
                              const whiteMove = moves[rowIndex * 2];
                              const blackMove = moves[rowIndex * 2 + 1];

                              return (
                                <div
                                  key={rowIndex}
                                  className="grid grid-cols-[48px_1fr_1fr] gap-2 border-b border-slate-800/60 py-2 text-sm"
                                >
                                  <span className="text-slate-500">
                                    {rowIndex + 1}.
                                  </span>

                                  <button
                                    data-ply={whiteMove.ply}
                                    onClick={() => goToPly(whiteMove.ply)}
                                    className={`rounded px-2 py-0.5 text-left text-xs ${
                                      selectedPly === whiteMove.ply
                                        ? "bg-emerald-900 text-emerald-300"
                                        : "hover:bg-slate-800"
                                    }`}
                                  >
                                    {whiteMove.san}
                                  </button>

                                  {blackMove ? (
                                    <button
                                      data-ply={blackMove.ply}
                                      onClick={() => goToPly(blackMove.ply)}
                                      className={`rounded px-2 py-0.5 text-left text-xs ${
                                        selectedPly === blackMove.ply
                                          ? "bg-emerald-900 text-emerald-300"
                                          : "hover:bg-slate-800"
                                      }`}
                                    >
                                      {blackMove.san}
                                    </button>
                                  ) : (
                                    <span className="text-slate-600">–</span>
                                  )}
                                </div>
                              );
                            }
                          )}
                        </div>
                      </div>


                  </div>

                    {/* Engine-Pfade und Stockfish-Einstellungen */}

                    <div className="min-w-0 space-y-3">




                    {tacticalMove && (
                      <div className="rounded-xl border border-slate-800 bg-[#111b2b] p-3">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div>
                            <h3 className="text-sm font-semibold text-slate-100">
                              Zugerklärung
                            </h3>
                            <p className="mt-1 text-[10px] text-slate-500">
                              {tacticalMove.move_number}{tacticalMove.color === "white" ? "." : "..."} {tacticalMove.san}
                              {" · "}{classificationLabel(tacticalMove.classification)}
                            </p>
                          </div>
                          <button
                            type="button"
                            onClick={() =>
                              setExpandedMoveExplanationId((current) =>
                                current === tacticalMove.id ? null : tacticalMove.id
                              )
                            }
                            className="rounded-lg border border-slate-600 px-3 py-1.5 text-xs text-slate-200 transition hover:border-emerald-600 hover:text-emerald-300"
                          >
                            {expandedMoveExplanationId === tacticalMove.id
                              ? "Erklärung ausblenden"
                              : "Zug erklären"}
                          </button>
                        </div>
                        {expandedMoveExplanationId === tacticalMove.id && (
                          <p className="mt-3 whitespace-pre-line text-sm leading-6 text-slate-200">
                            {buildMoveExplanationText(tacticalMove)}
                          </p>
                        )}
                      </div>
                    )}

                    <div className="rounded-xl border border-slate-800 bg-[#111b2b] p-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <h3 className="text-sm font-semibold">
                          Taktische Erklärungen
                        </h3>
                        <span className="text-[10px] text-slate-500">
                          {tacticalMove
                            ? `Zug ${tacticalMove.move_number}${tacticalMove.color === "white" ? "." : "..."} ${tacticalMove.san}`
                            : "Noch keine Zugdaten"}
                        </span>
                      </div>
                      <p className="mt-1 text-[10px] leading-4 text-slate-500">
                        Ein Kandidat bezeichnet zunächst ein mögliches Motiv.
                        Erst die Einordnung der Engine-Hauptvariante zeigt,
                        ob daraus tatsächlich Material gewonnen wird.
                      </p>

                      {visibleTacticalFindings.length > 0 ? (
                        <div className="mt-2 space-y-2">
                          {visibleTacticalFindings.map((finding) => (
                            <div
                              key={finding.id}
                              className="rounded-lg border border-slate-700 bg-slate-900 p-2"
                            >
                              <div className="flex flex-wrap items-center justify-between gap-2">
                                <div className="text-xs font-semibold text-emerald-400">
                                  {{
                                    check: "Schachgebot",
                                    fork_candidate: "Gabel",
                                    absolute_pin: "Absolute Fesselung",
                                    material_capture_candidate: "Materialschlag",
                                    skewer_candidate: "Spieß",
                                    hanging_piece_candidate: "Ungedeckte Figur",
                                    forced_mate: "Forcierte Mattfolge",
                                    zwischenzug_candidate: "Zwischenzug",
                                  }[finding.motif] ?? finding.motif}
                                </div>
                                <span
                                  className={`rounded-full border px-2 py-0.5 text-[10px] font-medium ${
                                    TACTICAL_CONFIDENCE_LABELS[finding.confidence]?.className ??
                                    "border-slate-700 bg-slate-800/70 text-slate-300"
                                  }`}
                                >
                                  {TACTICAL_CONFIDENCE_LABELS[finding.confidence]?.label ??
                                    "Einordnung offen"}
                                </span>
                              </div>
                              <p className="mt-2 whitespace-pre-line text-xs leading-5 text-slate-300">
                                {finding.description}
                              </p>
                              <div className="mt-1 text-[10px] text-slate-500">
                                Engine-Antwort: {finding.reply_move_san}
                                {finding.attacker_square &&
                                  ` · Angreifer: ${finding.attacker_square}`}
                              </div>
                            </div>
                          ))}
                        </div>
                      ) : (
                        <p className="mt-2 text-xs text-slate-500">
                          {analysisReady
                            ? "In der geprüften Hauptvariante bleibt für diesen Zug kein bestätigtes taktisches Motiv bestehen."
                            : "Taktische Erklärungen erscheinen mit den Analyseergebnissen."}
                        </p>
                      )}
                    </div>

                      <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-3 sm:p-4">
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <h3 className="font-semibold">
                            Drei beste Engine-Pfade
                          </h3>
                          <span className="text-[10px] text-slate-500">
                            Stockfish · aktuelle Stellung
                          </span>
                        </div>

                        <p className="mt-1 text-xs text-slate-500">
                          Die stärksten Fortsetzungen samt Varianten.
                        </p>

                        {positionAnalyzing && (
                          <p className="mt-3 text-xs text-slate-400">
                            Stockfish berechnet die Fortsetzungen ...
                          </p>
                        )}

                        {positionAnalysis && (
                          <div className="mt-3 space-y-3">
                            {positionAnalysis.lines.map((line) => (
                              <div
                                key={line.rank}
                                className="rounded-lg border border-slate-700 bg-slate-900 p-3"
                              >
                                <div className="flex flex-wrap items-center justify-between gap-2">
                                  <div className="flex items-center gap-2">
                                    <span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-800 text-xs font-bold text-slate-300">
                                      {line.rank}
                                    </span>
                                    <span className="font-semibold text-emerald-400">
                                      {line.best_move_san ?? "Kein Zug"}
                                    </span>
                                  </div>

                                  <span className="text-sm font-semibold text-slate-200">
                                    {formatEvaluation(
                                      line.evaluation_cp_white,
                                      line.mate_white
                                    )}
                                  </span>
                                </div>

                                <p className="mt-2 text-sm leading-6 text-slate-300">
                                  {line.pv_san ?? "Keine Folgevariante verfügbar"}
                                </p>
                              </div>
                            ))}
                          </div>
                        )}

                        {!positionAnalysis && !positionAnalyzing && (
                          <p className="mt-3 text-sm text-slate-500">
                            Für diese Stellung liegt noch keine Engine-Analyse vor.
                          </p>
                        )}

                        {positionAnalysis && (
                          <div className="mt-3 flex justify-between text-[10px] text-slate-500">
                            <span>
                              Tiefe: {positionAnalysis.depth ?? "–"}
                            </span>
                            <span>
                              {positionAnalysis.nodes?.toLocaleString("de-DE") ?? "–"} Knoten
                            </span>
                          </div>
                        )}

                        {positionAnalysisError && (
                          <p className="mt-3 text-xs text-red-400">
                            {positionAnalysisError}
                          </p>
                        )}

                        <details className="mt-4 rounded-lg border border-slate-700 bg-slate-900">
                          <summary className="cursor-pointer px-3 py-3 text-sm font-semibold text-slate-200">
                            Stockfish-Einstellungen
                          </summary>

                          <div className="grid gap-3 border-t border-slate-700 p-3 sm:grid-cols-2">
                            <label className="block text-xs text-slate-400">
                              Suchbegrenzung
                              <select
                                value={analysisLimitMode}
                                onChange={(event) =>
                                  setAnalysisLimitMode(
                                    event.target.value as "time" | "depth" | "nodes"
                                  )
                                }
                                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                              >
                                <option value="time">Zeit</option>
                                <option value="depth">Tiefe</option>
                                <option value="nodes">Knotenzahl</option>
                              </select>
                            </label>

                            {analysisLimitMode === "time" && (
                              <label className="block text-xs text-slate-400">
                                Denkzeit in Sekunden
                                <input
                                  type="number"
                                  min="0.1"
                                  max="30"
                                  step="0.1"
                                  value={analysisSeconds}
                                  onChange={(event) =>
                                    setAnalysisSeconds(
                                      Math.max(0.1, Math.min(30, Number(event.target.value) || 0.1))
                                    )
                                  }
                                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                                />
                              </label>
                            )}

                            {analysisLimitMode === "depth" && (
                              <label className="block text-xs text-slate-400">
                                Maximale Tiefe
                                <input
                                  type="number"
                                  min="1"
                                  max="60"
                                  step="1"
                                  value={analysisDepth}
                                  onChange={(event) =>
                                    setAnalysisDepth(
                                      Math.max(1, Math.min(60, Number(event.target.value) || 1))
                                    )
                                  }
                                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                                />
                              </label>
                            )}

                            {analysisLimitMode === "nodes" && (
                              <label className="block text-xs text-slate-400">
                                Maximale Knotenzahl
                                <input
                                  type="number"
                                  min="10000"
                                  max="100000000"
                                  step="10000"
                                  value={analysisNodes}
                                  onChange={(event) =>
                                    setAnalysisNodes(
                                      Math.max(10000, Math.min(100000000, Number(event.target.value) || 10000))
                                    )
                                  }
                                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                                />
                              </label>
                            )}

                            <label className="block text-xs text-slate-400">
                              Anzahl der Varianten
                              <select
                                value={analysisMultiPv}
                                onChange={(event) =>
                                  setAnalysisMultiPv(Number(event.target.value))
                                }
                                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white"
                              >
                                <option value={1}>1 Variante</option>
                                <option value={2}>2 Varianten</option>
                                <option value={3}>3 Varianten</option>
                              </select>
                            </label>

                            <p className="text-[11px] leading-5 text-slate-500 sm:col-span-2">
                              Diese Suchbegrenzung und Variantenanzahl gelten
                              sowohl für die aktuelle Stellung als auch für
                              „Gesamte Partie neu analysieren“.
                            </p>
                          </div>
                        </details>

                        <button
                          type="button"
                          onClick={() => void handleReanalyzeGame()}
                          disabled={reanalyzingGame || !selectedGame}
                          className="mt-3 w-full rounded-lg bg-emerald-700 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-600 disabled:cursor-wait disabled:opacity-50"
                        >
                          {reanalyzingGame
                            ? "Partie wird vollständig neu analysiert ..."
                            : selectedGame?.status === "completed"
                              ? "Gesamte Partie neu analysieren"
                              : "Analyse neu starten"}
                        </button>
                      </div>
                    </div>
                  </div>
                  </>
                )}
              </>
            )}
          </section>
        </section>

        <footer className="border-t border-slate-800 py-5 text-center text-xs text-slate-600">
          AuditChess · Local Chess Intelligence · Development Preview
        </footer>
      </div>
    </main>
  );
}
