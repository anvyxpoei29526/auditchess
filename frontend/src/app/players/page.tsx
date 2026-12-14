"use client";

import dynamic from "next/dynamic";
import Link from "next/link";
import Image from "next/image";
import { Chess, type Square } from "chess.js";
import type { PieceDropHandlerArgs, SquareHandlerArgs } from "react-chessboard";
import { useEffect, useState, type FormEvent } from "react";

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

const API =
  process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

type PlayerIntelligence = {
  player: string;
  scope: {
    games_found: number;
    completed_games: number;
    queued_games: number;
    running_games: number;
    failed_games: number;
  };
  results: {
    wins: number;
    draws: number;
    losses: number;
    unknown_result: number;
    rated_games: number;
    score_percentage: number | null;
  };
  move_quality: {
    analyzed_moves: number;
    classified_moves: number;
    classification_counts: Record<string, number>;
    classification_percentages: Record<string, number | null>;
    error_moves: number;
    error_rate_percent: number | null;
    best_or_good_rate_percent: number | null;
    accuracy_percent: number | null;
    accuracy_scored_moves: number;
    forced_loss_positions: number;
    average_centipawn_loss_pawns: number | null;
    centipawn_sample_size: number;
  };
  tactical_patterns: {
    total_findings: number;
    motif_counts: Record<string, number>;
    confidence_counts: Record<string, number>;
    examples: {
      game_id: number;
      player_move: string;
      motif: string;
      confidence: string;
      opponent_reply: string;
      description: string;
    }[];
  };
  phase_breakdown: {
    phase: "opening" | "middlegame" | "endgame";
    label: string;
    player_moves: number;
    games_count: number;
    classified_moves: number;
    quality_moves: number;
    error_moves: number;
    error_rate_percent: number | null;
    best_or_good_rate_percent: number | null;
    accuracy_percent: number | null;
    average_centipawn_loss_pawns: number | null;
  }[];
  opening_repertoire: {
    eco: string | null;
    eco_codes: string[];
    variants: number;
    opening: string;
    color: "white" | "black";
    games: number;
    wins: number;
    draws: number;
    losses: number;
    score_percentage: number | null;
    accuracy_percent: number | null;
    error_rate_percent: number | null;
  }[];
  opening_repertoire_summary: {
    games_total: number;
    games_named: number;
    games_from_reference: number;
    games_from_pgn: number;
    games_without_name: number;
    unique_openings: number;
    repeated_openings: number;
    single_use_openings: number;
  };
  opening_database: {
    entries: number;
    eco_codes: number;
    names: number;
  };
  clock_analysis: {
    available: boolean;
    annotated_games: number;
    moves_with_clock: number;
    average_thinking_seconds: number | null;
    median_thinking_seconds: number | null;
    longest_thinking_moves: {
      game_id: number;
      date: string | null;
      opponent: string;
      move_number: number;
      color: string;
      san: string;
      seconds: number;
      classification: string;
      phase: string;
    }[];
    note: string;
  };
  learning_examples: {
    game_id: number;
    date: string | null;
    opponent: string | null;
    move_number: number;
    ply: number;
    color: string;
    classification: string;
    played_move_san: string;
    best_move_san: string | null;
    explanation: string | null;
    best_line_san: string | null;
    opponent_line_san: string | null;
    phase: "opening" | "middlegame" | "endgame";
    evaluation_loss_cp: number;
  }[];
  game_trend: {
    game_id: number;
    date: string | null;
    event: string | null;
    opponent: string | null;
    color: string | null;
    result: string;
    analyzed_moves: number;
    classified_moves: number;
    quality_moves: number;
    error_moves: number;
    error_rate_percent: number | null;
    accuracy_percent: number | null;
    rolling_error_rate_percent: number | null;
    rolling_accuracy_percent: number | null;
    best_moves: number;
    good_moves: number;
    inaccuracies: number;
    mistakes: number;
    blunders: number;
    missed_mates: number;
    book_moves: number;
    brilliant_moves: number;
    great_moves: number;
    excellent_moves: number;
    miss_moves: number;
  }[];
  weakness_report: {
    data_quality: "belastbar" | "vorläufig" | "gering";
    data_quality_label: string;
    completed_games: number;
    quality_moves: number;
    summary: string;
    weaknesses: {
      key: string;
      title: string;
      level: "hoch" | "mittel" | "beobachten";
      evidence_count: number;
      error_rate_percent: number;
      summary: string;
      recommendation: string;
    }[];
  };
  training_plan: {
    period_days: number;
    weekly_puzzle_target: number;
    focus: string;
    focus_detail: string;
    tasks: {
      id: string;
      title: string;
      frequency: string;
      target: string;
      description: string;
      minutes: number;
    }[];
  };
  notes: string[];
};

type PlayerPuzzle = {
  id: number;
  game_id: number;
  ply: number;
  move_number: number;
  fen: string;
  color: "white" | "black";
  played_move_san: string;
  classification: string;
  phase: "opening" | "middlegame" | "endgame";
  date: string | null;
  opponent: string | null;
  attempts: number;
  failed_attempts: number;
  solved: boolean;
  review_due: boolean;
  review_interval_days: number;
};

type PuzzleAttemptResult = {
  correct: boolean;
  revealed?: boolean;
  message?: string;
  accepted_move_san?: string;
  best_move_san?: string;
  best_line_san?: string | null;
  explanation?: string | null;
  opponent_reply_line_san?: string | null;
  evaluation_gap_pawns?: number | null;
  attempts: number;
  failed_attempts: number;
  solved: boolean;
  review_interval_days?: number;
};

type PlayerPuzzleResponse = {
  player: string;
  total: number;
  solved: number;
  remaining: number;
  puzzles: PlayerPuzzle[];
};

type PuzzleBestReplyResult = {
  done: boolean;
  message: string;
  fen: string;
  move_uci: string | null;
  move_san: string | null;
};

type PlayerSuggestion = {
  name: string;
  games_count: number;
  completed_games: number;
  last_imported: string | null;
};

const QUALITY_LABELS: Record<string, string> = {
  book: "Eröffnungszug",
  brilliant: "Brillanter Zug",
  great: "Großartiger Zug",
  best: "Bester Zug",
  excellent: "Ausgezeichneter Zug",
  miss: "Gewinnchance verpasst",
  good: "Guter Zug",
  inaccuracy: "Ungenauigkeit",
  mistake: "Fehler",
  blunder: "Patzer",
  missed_mate: "Matt verpasst",
  forced_loss: "Bereits verlorene Stellung",
  unclassified: "Nicht bewertet",
};

const QUALITY_COLORS: Record<string, string> = {
  book: "bg-sky-500",
  brilliant: "bg-cyan-400",
  great: "bg-blue-400",
  best: "bg-emerald-500",
  excellent: "bg-emerald-400",
  miss: "bg-fuchsia-500",
  good: "bg-green-400",
  inaccuracy: "bg-yellow-400",
  mistake: "bg-orange-400",
  blunder: "bg-red-500",
  missed_mate: "bg-rose-600",
  forced_loss: "bg-slate-500",
  unclassified: "bg-slate-700",
};

const QUALITY_ICON_FILES: Record<string, string> = {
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

function qualityIconFile(classification: string): string | null {
  return QUALITY_ICON_FILES[classification] ?? null;
}

const MOTIF_LABELS: Record<string, string> = {
  fork_candidate: "Gabel-Kandidat",
  skewer_candidate: "Spieß-Kandidat",
  hanging_piece_candidate: "Ungedeckte Figur (Kandidat)",
  zwischenzug_candidate: "Zwischenzug-Kandidat",
  forced_mate: "Forcierte Mattfolge",
  check: "Schachgebot",
  absolute_pin: "Absolute Fesselung",
  material_capture_candidate: "Materialschlag-Kandidat",
};

function formatPercent(value: number | null) {
  return value === null ? "–" : `${value.toFixed(1)} %`;
}

function formatPawns(value: number | null) {
  return value === null ? "–" : `${value.toFixed(2)}`;
}

function formatDurationSeconds(value: number | null) {
  if (value === null) return "–";
  const seconds = Math.max(0, Math.round(value));
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.floor(seconds / 60);
  const remainder = seconds % 60;
  return remainder ? `${minutes} min ${remainder} s` : `${minutes} min`;
}

function resultLabel(result: string) {
  if (result === "1-0") return "Weiß gewinnt";
  if (result === "0-1") return "Schwarz gewinnt";
  if (result === "1/2-1/2") return "Remis";
  return "Ohne Ergebnis";
}

function colorLabel(color: string | null) {
  if (color === "white") return "Weiß";
  if (color === "black") return "Schwarz";
  return "–";
}

function phaseLabel(phase: string) {
  const labels: Record<string, string> = {
    opening: "Eröffnung",
    middlegame: "Mittelspiel",
    endgame: "Endspiel",
  };
  return labels[phase] ?? "Spielphase";
}

function classificationBadge(classification: string) {
  const classes: Record<string, string> = {
    blunder: "border-red-900 bg-red-950/40 text-red-300",
    missed_mate: "border-rose-900 bg-rose-950/40 text-rose-300",
    miss: "border-fuchsia-900 bg-fuchsia-950/40 text-fuchsia-300",
    mistake: "border-orange-900 bg-orange-950/40 text-orange-300",
    inaccuracy: "border-yellow-900 bg-yellow-950/40 text-yellow-300",
  };
  return classes[classification] ?? "border-slate-700 bg-slate-900 text-slate-300";
}

function movePrefix(moveNumber: number, color: string) {
  return color === "black" ? `${moveNumber}...` : `${moveNumber}.`;
}

function errorBarColor(value: number | null) {
  if (value === null) return "bg-slate-700";
  if (value >= 15) return "bg-red-500";
  if (value >= 7) return "bg-amber-400";
  return "bg-emerald-500";
}

function MetricCard({
  label,
  value,
  description,
}: {
  label: string;
  value: string | number;
  description?: string;
}) {
  return (
    <div className="min-w-0 rounded-2xl border border-slate-800 bg-[#111b2b] p-4">
      <div className="truncate text-xs text-slate-400">{label}</div>
      <div className="mt-1 text-2xl font-bold tracking-tight text-white">
        {value}
      </div>
      {description && (
        <div className="mt-1 line-clamp-2 text-xs leading-4 text-slate-500">
          {description}
        </div>
      )}
    </div>
  );
}

export default function PlayersPage() {
  const [name, setName] = useState("");
  const [report, setReport] = useState<PlayerIntelligence | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [suggestions, setSuggestions] = useState<PlayerSuggestion[]>([]);
  const [suggestionsLoading, setSuggestionsLoading] = useState(false);
  const [suggestionsOpen, setSuggestionsOpen] = useState(true);
  const [puzzles, setPuzzles] = useState<PlayerPuzzle[]>([]);
  const [puzzleIndex, setPuzzleIndex] = useState(0);
  const [puzzlePhaseFilter, setPuzzlePhaseFilter] = useState<
    "all" | "opening" | "middlegame" | "endgame"
  >("all");
  const [selectedPuzzleSquare, setSelectedPuzzleSquare] = useState<string | null>(null);
  const [legalPuzzleTargets, setLegalPuzzleTargets] = useState<string[]>([]);
  const [puzzleFen, setPuzzleFen] = useState("");
  const [puzzleLoading, setPuzzleLoading] = useState(false);
  const [puzzleBusy, setPuzzleBusy] = useState(false);
  const [puzzleError, setPuzzleError] = useState("");
  const [puzzleResult, setPuzzleResult] = useState<PuzzleAttemptResult | null>(null);
  const [puzzleContinuation, setPuzzleContinuation] = useState(false);
  const [puzzleTurnHistory, setPuzzleTurnHistory] = useState<string[]>([]);
  const [puzzleAwaitingEngine, setPuzzleAwaitingEngine] = useState(false);
  const [puzzleContinuationDone, setPuzzleContinuationDone] = useState(false);
  const [lastEngineMove, setLastEngineMove] = useState<string | null>(null);
  const [pendingPuzzlePromotion, setPendingPuzzlePromotion] = useState<{
    from: Square;
    to: Square;
  } | null>(null);
  const [puzzleStats, setPuzzleStats] = useState({
    total: 0,
    solved: 0,
    remaining: 0,
  });

  // Spielervorschläge passend zur aktuellen Eingabe laden.
  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    const timer = window.setTimeout(async () => {
      setSuggestionsLoading(true);

      try {
        const params = new URLSearchParams({ limit: "8" });

        if (name.trim()) {
          params.set("query", name.trim());
        }

        const response = await fetch(
          `${API}/api/players?${params.toString()}`,
          {
            cache: "no-store",
            signal: controller.signal,
          }
        );

        if (!response.ok) {
          throw new Error("Spielervorschläge konnten nicht geladen werden.");
        }

        const data = await response.json();

        if (active && Array.isArray(data.players)) {
          setSuggestions(data.players as PlayerSuggestion[]);
        }
      } catch {
        if (active && !controller.signal.aborted) {
          setSuggestions([]);
        }
      } finally {
        if (active) {
          setSuggestionsLoading(false);
        }
      }
    }, 250);

    return () => {
      active = false;
      window.clearTimeout(timer);
      controller.abort();
    };
  }, [name]);

  useEffect(() => {
    if (!report?.player) {
      setPuzzles([]);
      setPuzzleIndex(0);
      setPuzzleFen("");
      setSelectedPuzzleSquare(null);
      setLegalPuzzleTargets([]);
      setPuzzleResult(null);
      setPuzzleContinuation(false);
      setPuzzleTurnHistory([]);
      setPuzzleAwaitingEngine(false);
      setPuzzleContinuationDone(false);
      setLastEngineMove(null);
      setPendingPuzzlePromotion(null);
      setPuzzleStats({ total: 0, solved: 0, remaining: 0 });
      return;
    }

    // Der lokale String bleibt auch innerhalb der asynchronen Funktion sicher definiert.
    const playerName = report.player;
    const controller = new AbortController();
    let active = true;

    async function loadPuzzles() {
      setPuzzleLoading(true);
      setPuzzleError("");
      setPuzzleResult(null);
      try {
        const response = await fetch(
          `${API}/api/players/puzzles?name=${encodeURIComponent(playerName)}&limit=100${puzzlePhaseFilter === "all" ? "" : `&phase=${puzzlePhaseFilter}`}`,
          { cache: "no-store", signal: controller.signal }
        );
        const payload = await response.json().catch(() => null);
        if (!response.ok) {
          const detail = payload && typeof payload === "object" && "detail" in payload
            ? (payload as { detail: unknown }).detail
            : null;
          throw new Error(typeof detail === "string" ? detail : "Persönliche Rätsel konnten nicht geladen werden.");
        }

        const data = payload as PlayerPuzzleResponse;
        if (!active) return;

        const loadedPuzzles = Array.isArray(data.puzzles) ? data.puzzles : [];
        setPuzzles(loadedPuzzles);
        setSelectedPuzzleSquare(null);
        setLegalPuzzleTargets([]);
        setPuzzleContinuation(false);
        setPuzzleTurnHistory([]);
        setPuzzleAwaitingEngine(false);
        setPuzzleContinuationDone(false);
        setLastEngineMove(null);
        setPendingPuzzlePromotion(null);
        setPuzzleStats({
          total: data.total ?? loadedPuzzles.length,
          solved: data.solved ?? loadedPuzzles.filter((item) => item.solved).length,
          remaining: data.remaining ?? loadedPuzzles.filter((item) => !item.solved).length,
        });

        const firstDue = loadedPuzzles.findIndex((item) => !item.solved || item.review_due);
        const initialIndex = firstDue >= 0 ? firstDue : loadedPuzzles.length;
        setPuzzleIndex(initialIndex);
        setPuzzleFen(loadedPuzzles[initialIndex]?.fen ?? "");
      } catch (err) {
        if (active && !(err instanceof Error && err.name === "AbortError")) {
          setPuzzleError(
            err instanceof Error
              ? err.message
              : "Persönliche Rätsel konnten nicht geladen werden."
          );
        }
      } finally {
        if (active) setPuzzleLoading(false);
      }
    }

    void loadPuzzles();
    return () => {
      active = false;
      controller.abort();
    };
  }, [report?.player, puzzlePhaseFilter]);

  const currentPuzzle = puzzles[puzzleIndex] ?? null;

  async function submitPuzzleMove(moveUci: string, resultingFen: string) {
    if (!currentPuzzle || !report?.player || puzzleBusy || puzzleResult?.correct || puzzleResult?.revealed) {
      return;
    }

    setPuzzleBusy(true);
    setPuzzleError("");
    try {
      const response = await fetch(
        `${API}/api/players/puzzles/${currentPuzzle.id}/attempt`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            player_name: report.player,
            move_uci: moveUci,
          }),
        }
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = payload && typeof payload === "object" && "detail" in payload
          ? (payload as { detail: unknown }).detail
          : null;
        throw new Error(typeof detail === "string" ? detail : "Dein Zug konnte nicht geprüft werden.");
      }

      const result = payload as PuzzleAttemptResult;
      setPuzzleResult(result);
      setPuzzles((items) => items.map((item) =>
        item.id === currentPuzzle.id
          ? {
              ...item,
              attempts: result.attempts,
              failed_attempts: result.failed_attempts,
              solved: result.solved,
              review_due: !result.correct,
              review_interval_days: result.review_interval_days ?? item.review_interval_days,
            }
          : item
      ));
      if (result.correct) {
        setPuzzleFen(resultingFen);
        setPuzzleTurnHistory([currentPuzzle.fen]);
        setPuzzleContinuation(false);
        setPuzzleAwaitingEngine(false);
        setPuzzleContinuationDone(false);
        setLastEngineMove(null);
      }
      setPuzzleStats((stats) => ({
        ...stats,
        solved: Math.max(
          0,
          Math.min(
            stats.total,
            stats.solved + (Number(result.solved) - Number(currentPuzzle.solved))
          )
        ),
        remaining: result.correct
          ? Math.max(
              0,
              stats.remaining - (currentPuzzle.solved ? (currentPuzzle.review_due ? 1 : 0) : 1)
            )
          : stats.remaining,
      }));
    } catch (err) {
      setPuzzleError(
        err instanceof Error ? err.message : "Dein Zug konnte nicht geprüft werden."
      );
    } finally {
      setPuzzleBusy(false);
    }
  }

  async function requestPuzzleBestReply(positionFen: string) {
    if (!currentPuzzle || !report?.player || puzzleBusy) return;

    setPuzzleBusy(true);
    setPuzzleAwaitingEngine(true);
    setPuzzleError("");
    try {
      const response = await fetch(
        `${API}/api/players/puzzles/${currentPuzzle.id}/best-reply`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            player_name: report.player,
            fen: positionFen,
          }),
        }
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = payload && typeof payload === "object" && "detail" in payload
          ? (payload as { detail: unknown }).detail
          : null;
        throw new Error(typeof detail === "string" ? detail : "Der gegnerische Zug konnte nicht ermittelt werden.");
      }

      const result = payload as PuzzleBestReplyResult;
      setPuzzleFen(result.fen);
      setLastEngineMove(result.move_san);
      setPuzzleContinuationDone(result.done);
      setPuzzleAwaitingEngine(false);
      setSelectedPuzzleSquare(null);
      setLegalPuzzleTargets([]);
    } catch (err) {
      setPuzzleAwaitingEngine(true);
      setPuzzleError(
        err instanceof Error
          ? err.message
          : "Der gegnerische Zug konnte nicht ermittelt werden."
      );
    } finally {
      setPuzzleBusy(false);
    }
  }

  function startPuzzleContinuation() {
    if (!currentPuzzle || !puzzleResult?.correct || puzzleBusy) return;
    setPuzzleContinuation(true);
    setPuzzleTurnHistory([currentPuzzle.fen]);
    setPuzzleContinuationDone(false);
    setLastEngineMove(null);
    void requestPuzzleBestReply(puzzleFen || currentPuzzle.fen);
  }

  function undoPuzzleTurn() {
    if (!currentPuzzle || puzzleTurnHistory.length === 0 || puzzleBusy) return;
    setPendingPuzzlePromotion(null);
    const previousFen = puzzleTurnHistory[puzzleTurnHistory.length - 1];
    const remaining = puzzleTurnHistory.slice(0, -1);
    setPuzzleFen(previousFen);
    setPuzzleTurnHistory(remaining);
    setSelectedPuzzleSquare(null);
    setLegalPuzzleTargets([]);
    setPuzzleAwaitingEngine(false);
    setPuzzleContinuationDone(false);
    setLastEngineMove(null);
    if (remaining.length === 0) {
      setPuzzleContinuation(false);
      setPuzzleResult(null);
    } else {
      setPuzzleContinuation(true);
    }
    setPuzzleError("");
  }

  function restartPuzzle() {
    if (!currentPuzzle || puzzleBusy) return;
    setPendingPuzzlePromotion(null);
    setPuzzleFen(currentPuzzle.fen);
    setPuzzleResult(null);
    setPuzzleContinuation(false);
    setPuzzleTurnHistory([]);
    setPuzzleAwaitingEngine(false);
    setPuzzleContinuationDone(false);
    setLastEngineMove(null);
    setSelectedPuzzleSquare(null);
    setLegalPuzzleTargets([]);
    setPuzzleError("");
  }

  function playPuzzleMove(moveUci: string, resultingFen: string, previousFen: string) {
    setSelectedPuzzleSquare(null);
    setLegalPuzzleTargets([]);
    if (puzzleContinuation) {
      setPuzzleTurnHistory((history) => [...history, previousFen]);
      setPuzzleFen(resultingFen);
      setLastEngineMove(null);
      void requestPuzzleBestReply(resultingFen);
    } else {
      void submitPuzzleMove(moveUci, resultingFen);
    }
  }

  function completePuzzlePromotion(promotion: "q" | "r" | "b" | "n") {
    if (!currentPuzzle || !pendingPuzzlePromotion || puzzleBusy) return;

    try {
      const pending = pendingPuzzlePromotion;
      const position = new Chess(puzzleFen || currentPuzzle.fen);
      const previousFen = position.fen();
      const played = position.move({
        from: pending.from,
        to: pending.to,
        promotion,
      });
      if (!played) return;

      const moveUci = `${played.from}${played.to}${played.promotion ?? ""}`;
      setPendingPuzzlePromotion(null);
      playPuzzleMove(moveUci, position.fen(), previousFen);
    } catch {
      setPuzzleError("Die Umwandlung konnte nicht ausgeführt werden.");
    }
  }

  function handlePuzzlePieceDrop({
    sourceSquare,
    targetSquare,
  }: PieceDropHandlerArgs): boolean {
    if (
      !currentPuzzle
      || !targetSquare
      || pendingPuzzlePromotion
      || puzzleBusy
      || puzzleAwaitingEngine
      || puzzleContinuationDone
      || (!puzzleContinuation && (puzzleResult?.correct || puzzleResult?.revealed))
    ) {
      return false;
    }

    setSelectedPuzzleSquare(null);
    setLegalPuzzleTargets([]);

    try {
      const position = new Chess(puzzleFen || currentPuzzle.fen);
      const previousFen = position.fen();
      const movingPiece = position.get(sourceSquare as Square);
      const isPromotion =
        movingPiece?.type === "p"
        && (targetSquare[1] === "1" || targetSquare[1] === "8");
      if (isPromotion) {
        setPendingPuzzlePromotion({
          from: sourceSquare as Square,
          to: targetSquare as Square,
        });
        return false;
      }
      const played = position.move({
        from: sourceSquare as Square,
        to: targetSquare as Square,

      });
      if (!played) return false;

      const moveUci = `${played.from}${played.to}${played.promotion ?? ""}`;
      playPuzzleMove(moveUci, position.fen(), previousFen);
    } catch {
      return false;
    }

    // Das Brett bleibt kontrolliert. Erst eine bestätigte Lösung verändert die Stellung.
    return false;
  }

  function handlePuzzleSquareClick({ square }: SquareHandlerArgs) {
    if (pendingPuzzlePromotion) return;
    if (
      !currentPuzzle
      || puzzleBusy
      || puzzleAwaitingEngine
      || puzzleContinuationDone
      || (!puzzleContinuation && (puzzleResult?.correct || puzzleResult?.revealed))
    ) {
      setSelectedPuzzleSquare(null);
      setLegalPuzzleTargets([]);
      return;
    }

    const position = new Chess(puzzleFen || currentPuzzle.fen);
    const clickedSquare = square as Square;

    if (selectedPuzzleSquare === clickedSquare) {
      setSelectedPuzzleSquare(null);
      setLegalPuzzleTargets([]);
      return;
    }

    if (selectedPuzzleSquare !== null) {
      const selectedMoves = position.moves({
        square: selectedPuzzleSquare as Square,
        verbose: true,
      });
      const chosenMove = selectedMoves.find((move) => move.to === clickedSquare);

      if (chosenMove) {
        const previousFen = position.fen();
        const movingPiece = position.get(selectedPuzzleSquare as Square);
        const isPromotion =
          movingPiece?.type === "p"
          && (clickedSquare[1] === "1" || clickedSquare[1] === "8");
        if (isPromotion) {
          setPendingPuzzlePromotion({
            from: selectedPuzzleSquare as Square,
            to: clickedSquare,
          });
          setSelectedPuzzleSquare(null);
          setLegalPuzzleTargets([]);
          return;
        }
        const played = position.move({
          from: selectedPuzzleSquare as Square,
          to: clickedSquare,

        });

        if (played) {
          const moveUci = `${played.from}${played.to}${played.promotion ?? ""}`;
          playPuzzleMove(moveUci, position.fen(), previousFen);
          return;
        }
      }
    }

    const piece = position.get(clickedSquare);
    const puzzleColor = currentPuzzle.color === "white" ? "w" : "b";

    if (piece && piece.color === puzzleColor) {
      const possibleMoves = position.moves({
        square: clickedSquare,
        verbose: true,
      });
      setSelectedPuzzleSquare(clickedSquare);
      setLegalPuzzleTargets(possibleMoves.map((move) => move.to));
    } else {
      setSelectedPuzzleSquare(null);
      setLegalPuzzleTargets([]);
    }
  }

  async function revealPuzzleSolution() {
    if (!currentPuzzle || !report?.player || puzzleBusy || puzzleResult?.correct || puzzleResult?.revealed) {
      return;
    }

    setSelectedPuzzleSquare(null);
    setLegalPuzzleTargets([]);
    setPuzzleBusy(true);
    setPuzzleError("");
    try {
      const response = await fetch(
        `${API}/api/players/puzzles/${currentPuzzle.id}/attempt`,
        {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            player_name: report.player,
            reveal: true,
          }),
        }
      );
      const payload = await response.json().catch(() => null);
      if (!response.ok) {
        const detail = payload && typeof payload === "object" && "detail" in payload
          ? (payload as { detail: unknown }).detail
          : null;
        throw new Error(typeof detail === "string" ? detail : "Die Lösung konnte nicht geladen werden.");
      }
      setPuzzleResult(payload as PuzzleAttemptResult);
    } catch (err) {
      setPuzzleError(
        err instanceof Error ? err.message : "Die Lösung konnte nicht geladen werden."
      );
    } finally {
      setPuzzleBusy(false);
    }
  }

  function nextPuzzle() {
    if (!puzzles.length) return;
    setPendingPuzzlePromotion(null);

    const nextDue = puzzles.findIndex(
      (item, index) => index > puzzleIndex && (!item.solved || item.review_due)
    );

    if (nextDue >= 0) {
      setPuzzleIndex(nextDue);
      setPuzzleFen(puzzles[nextDue].fen);
    } else {
      setPuzzleIndex(puzzles.length);
      setPuzzleFen("");
    }

    setPuzzleResult(null);
    setPuzzleContinuation(false);
    setPuzzleTurnHistory([]);
    setPuzzleAwaitingEngine(false);
    setPuzzleContinuationDone(false);
    setLastEngineMove(null);
    setSelectedPuzzleSquare(null);
    setLegalPuzzleTargets([]);
    setPuzzleError("");
  }

  async function loadPlayer(playerName: string) {
    const cleanedName = playerName.trim();

    if (!cleanedName) {
      setError("Bitte einen Spielernamen eingeben.");
      return;
    }

    setName(cleanedName);
    setSuggestionsOpen(false);
    setLoading(true);
    setError("");
    setReport(null);

    try {
      const response = await fetch(
        `${API}/api/players/intelligence?name=${encodeURIComponent(cleanedName)}`,
        { cache: "no-store" }
      );

      const payload = await response.json().catch(() => null);

      if (!response.ok) {
        const detail =
          payload &&
          typeof payload === "object" &&
          "detail" in payload
            ? (payload as { detail: unknown }).detail
            : null;

        const message =
          typeof detail === "string"
            ? detail
            : detail
              ? JSON.stringify(detail)
              : `Serverfehler (${response.status})`;

        throw new Error(message);
      }

      if (!payload || typeof payload !== "object") {
        throw new Error("Die API hat keine gültigen Daten geliefert.");
      }

      setReport(payload as PlayerIntelligence);
    } catch (err) {
      setError(
        err instanceof Error
          ? err.message
          : "Spieleranalyse konnte nicht geladen werden."
      );
    } finally {
      setLoading(false);
    }
  }

  async function searchPlayer(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    await loadPlayer(name);
  }


  const qualityEntries = report
    ? Object.entries(report.move_quality.classification_counts)
        .filter(([, count]) => count > 0)
        .sort((a, b) => b[1] - a[1])
    : [];

  const motifEntries = report
    ? Object.entries(report.tactical_patterns.motif_counts)
        .sort((a, b) => b[1] - a[1])
    : [];

  return (
    <main className="min-h-screen bg-gradient-to-b from-[#0b1423] via-[#080d18] to-[#070b14] text-slate-100">
      <header className="border-b border-slate-800 bg-[#0c1422]">
        <div className="mx-auto flex max-w-[1320px] items-center justify-between gap-4 px-6 py-5">
          <Link
            href="/"
            aria-label="AuditChess – zur Startseite"
            className="rounded-md outline-none focus-visible:ring-2 focus-visible:ring-emerald-500 focus-visible:ring-offset-4 focus-visible:ring-offset-[#0c1422]"
          >
            <div className="text-xs font-bold tracking-[0.3em] text-emerald-400">
              CHESS INTELLIGENCE
            </div>
            <h1 className="mt-1 text-2xl font-bold tracking-tight">
              Spieleranalyse
            </h1>
          </Link>

          <div className="flex items-center gap-2">
            <Link
              href="/sandbox"
              className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:border-emerald-700 hover:text-emerald-300"
            >
              Sandbox
            </Link>
            <Link
              href="/"
              className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:border-emerald-700 hover:text-emerald-300"
            >
              Zurück zu AuditChess
            </Link>
          </div>
        </div>
      </header>

      <div className="mx-auto max-w-[1320px] space-y-4 px-4 py-6 sm:px-6 sm:py-8">
        <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-6">
          <h2 className="text-lg font-semibold">
            Spieler finden
          </h2>
          <p className="mt-2 text-sm text-slate-400">
            Gib einen Namen ein, der in den importierten PGN-Partien
            vorkommt. Die Analyse fasst sämtliche abgeschlossenen
            Partien dieses Spielers zusammen.
          </p>

          <form
            onSubmit={searchPlayer}
            className="mt-5 flex flex-col gap-3 sm:flex-row"
          >
            <input
              value={name}
              onChange={(event) => {
                setName(event.target.value);
                setSuggestionsOpen(true);
                setReport(null);
                setError("");
              }}
              onFocus={() => setSuggestionsOpen(true)}
              autoComplete="off"
              placeholder="Spielernamen eingeben oder auswählen"
              className="min-w-0 flex-1 rounded-xl border border-slate-700 bg-[#080d18] px-4 py-3 text-sm text-white outline-none transition placeholder:text-slate-600 focus:border-emerald-600"
            />

            <button
              type="submit"
              disabled={loading}
              className="rounded-xl bg-emerald-600 px-6 py-3 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? "Wird ausgewertet ..." : "Spieler analysieren"}
            </button>
          </form>

          {suggestionsOpen && (
            <div className="mt-4 rounded-xl border border-slate-800 bg-[#0c1422] p-4">
              <div className="flex items-center justify-between gap-3">
                <div>
                  <h3 className="text-sm font-semibold text-slate-200">
                    {name.trim()
                      ? "Passende Spieler"
                      : "Spieler aus Deinen Partien"}
                  </h3>
                  <p className="mt-1 text-xs text-slate-500">
                    Spieler aus den importierten PGN-Dateien
                  </p>
                </div>

                <button
                  type="button"
                  onClick={() => setSuggestionsOpen(false)}
                  className="rounded-lg px-3 py-2 text-xs text-slate-500 hover:bg-slate-800 hover:text-white"
                >
                  Ausblenden
                </button>
              </div>

              {suggestionsLoading && (
                <p className="mt-4 text-xs text-slate-500">
                  Spielerliste wird geladen ...
                </p>
              )}

              {!suggestionsLoading && suggestions.length > 0 && (
                <div className="mt-3 grid gap-2 sm:grid-cols-2">
                  {suggestions.map((suggestion) => (
                    <button
                      key={suggestion.name.toLowerCase()}
                      type="button"
                      onClick={() => loadPlayer(suggestion.name)}
                      disabled={loading}
                      className="flex items-center justify-between gap-3 rounded-xl border border-slate-800 bg-slate-900 p-3 text-left transition hover:border-emerald-700 hover:bg-slate-800 disabled:opacity-50"
                    >
                      <span className="min-w-0">
                        <span className="block truncate text-sm font-semibold text-slate-200">
                          {suggestion.name}
                        </span>
                        <span className="mt-1 block text-xs text-slate-500">
                          {suggestion.completed_games} abgeschlossen
                        </span>
                      </span>

                      <span className="shrink-0 rounded-full border border-emerald-900 bg-emerald-950/40 px-3 py-1 text-xs text-emerald-300">
                        {suggestion.games_count} Partien
                      </span>
                    </button>
                  ))}
                </div>
              )}

              {!suggestionsLoading &&
                suggestions.length === 0 &&
                name.trim() && (
                  <p className="mt-4 text-sm text-slate-500">
                    Kein passender Spieler gefunden.
                  </p>
                )}

              {!suggestionsLoading &&
                suggestions.length === 0 &&
                !name.trim() && (
                  <p className="mt-4 text-sm text-slate-500">
                    Noch keine Spielernamen vorhanden. Importiere zuerst eine PGN-Partie.
                  </p>
                )}
            </div>
          )}

          <div className="mt-3 flex justify-end">
            <button
              type="button"
              onClick={() => {
                setName("");
                setReport(null);
                setError("");
                setSuggestionsOpen(true);
              }}
              className="rounded-lg px-3 py-2 text-xs text-slate-500 transition hover:bg-slate-800 hover:text-slate-200"
            >
              Suche zurücksetzen
            </button>
          </div>

          {error && (
            <div className="mt-4 rounded-xl border border-red-900 bg-red-950/40 p-4 text-sm text-red-300">
              {error}
            </div>
          )}
        </section>

        {!report && !loading && !error && (
          <section className="rounded-2xl border border-dashed border-slate-700 p-12 text-center">
            <h2 className="text-lg font-semibold text-slate-300">
              Noch kein Spieler ausgewählt
            </h2>
            <p className="mt-2 text-sm text-slate-500">
              Suche nach einem Spielernamen, um die Mehrpartien-Analyse
              zu öffnen.
            </p>
          </section>
        )}

        {loading && (
          <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-12 text-center text-slate-400">
            Spielerstatistiken werden geladen ...
          </div>
        )}

        {report && (
          <>
            <section className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
              <div>
                <div className="text-xs font-bold tracking-[0.2em] text-emerald-400">
                  PLAYER INTELLIGENCE REPORT
                </div>
                <h2 className="mt-2 text-3xl font-bold">
                  {report.player}
                </h2>
                <p className="mt-2 text-sm text-slate-400">
                  {report.scope.games_found} gefundene Partien ·{" "}
                  {report.scope.completed_games} vollständig analysiert
                </p>
              </div>

              <div className="text-sm text-slate-500">
                {report.scope.queued_games} in Warteschlange ·{" "}
                {report.scope.running_games} in Analyse ·{" "}
                {report.scope.failed_games} fehlgeschlagen
              </div>
            </section>

            <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-5">
              <MetricCard
                label="Siegquote / Punkte"
                value={formatPercent(report.results.score_percentage)}
                description={`${report.results.wins} Siege · ${report.results.draws} Remis · ${report.results.losses} Niederlagen`}
              />
              <MetricCard
                label="Analysierte Spielerzüge"
                value={report.move_quality.analyzed_moves}
                description={`${report.move_quality.classified_moves} davon klassifiziert`}
              />
              <MetricCard
                label="Accuracy"
                value={formatPercent(report.move_quality.accuracy_percent)}
                description={`Gewichtete Bewertung aus ${report.move_quality.accuracy_scored_moves} Zügen; Best, Good, Ungenauigkeiten und Fehler zählen abgestuft.`}
              />
              <MetricCard
                label="Fehlerquote"
                value={formatPercent(report.move_quality.error_rate_percent)}
                description={`${report.move_quality.error_moves} Ungenauigkeiten, Fehler, Patzer, Misses und verpasste Mattchancen`}
              />
              <MetricCard
                label="Bester oder guter Zug"
                value={formatPercent(report.move_quality.best_or_good_rate_percent)}
                description={`${report.move_quality.classification_counts.best ?? 0} beste und ${report.move_quality.classification_counts.good ?? 0} gute Züge`}
              />
            </section>

            <section className="grid items-start gap-4 xl:grid-cols-2">
              <div className="rounded-3xl border border-slate-800/90 bg-[#111b2b] p-6 shadow-xl shadow-black/20">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="text-xs font-semibold tracking-[0.18em] text-amber-300">
                      PERSÖNLICHER SCHWÄCHENBERICHT
                    </div>
                    <h3 className="mt-2 text-xl font-semibold text-white">
                      Daran solltest Du arbeiten
                    </h3>
                  </div>
                  <span className="rounded-full border border-slate-700 bg-slate-900 px-3 py-1 text-[11px] text-slate-300">
                    {report.weakness_report.data_quality_label}
                  </span>
                </div>
                <p className="mt-3 text-xs leading-5 text-slate-500">
                  {report.weakness_report.summary}
                </p>
                {report.weakness_report.weaknesses.length > 0 ? (
                  <div className="mt-5 space-y-3">
                    {report.weakness_report.weaknesses.map((weakness, index) => (
                      <article
                        key={weakness.key}
                        className="rounded-2xl border border-slate-800 bg-[#0b1423] p-4"
                      >
                        <div className="flex flex-wrap items-center justify-between gap-2">
                          <div className="flex min-w-0 items-center gap-2">
                            <span className="flex h-6 w-6 shrink-0 items-center justify-center rounded-full bg-slate-800 text-xs font-semibold text-slate-300">
                              {index + 1}
                            </span>
                            <h4 className="truncate text-sm font-semibold text-slate-100">
                              {weakness.title}
                            </h4>
                          </div>
                          <span className={
                            weakness.level === "hoch"
                              ? "rounded-full border border-red-900 bg-red-950/30 px-2.5 py-1 text-[10px] font-semibold text-red-300"
                              : weakness.level === "mittel"
                                ? "rounded-full border border-amber-900 bg-amber-950/30 px-2.5 py-1 text-[10px] font-semibold text-amber-300"
                                : "rounded-full border border-slate-700 bg-slate-900 px-2.5 py-1 text-[10px] font-semibold text-slate-400"
                          }>
                            {weakness.level === "hoch"
                              ? "Starker Schwerpunkt"
                              : weakness.level === "mittel"
                                ? "Mittlerer Schwerpunkt"
                                : "Im Auge behalten"}
                          </span>
                        </div>
                        <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
                          <span>{weakness.evidence_count} belegte Fälle</span>
                          <span>{formatPercent(weakness.error_rate_percent)} der auswertbaren Züge</span>
                        </div>
                        <p className="mt-2 line-clamp-2 text-xs leading-5 text-slate-300">
                          {weakness.summary}
                        </p>
                        <details className="mt-2 rounded-lg border border-slate-800 bg-slate-950/30 px-3 py-2">
                          <summary className="cursor-pointer text-xs font-medium text-emerald-200/80 hover:text-emerald-200">
                            Empfehlung anzeigen
                          </summary>
                          <p className="mt-2 border-l-2 border-emerald-800 pl-3 text-xs leading-5 text-emerald-200/80">
                            {weakness.recommendation}
                          </p>
                        </details>
                      </article>
                    ))}
                  </div>
                ) : (
                  <div className="mt-5 rounded-xl border border-dashed border-slate-700 p-4 text-sm leading-6 text-slate-400">
                    Noch keine wiederkehrende Schwäche mit ausreichender Beleglage erkannt.
                    Spiele weitere Partien und lasse sie vollständig analysieren.
                  </div>
                )}
                {report.weakness_report.data_quality !== "belastbar" && (
                  <p className="mt-4 text-[11px] leading-5 text-slate-500">
                    Die Einordnung ist vorläufig. Mit mehr abgeschlossenen und klassifizierten
                    Partien kann sich die Rangfolge der Schwerpunkte ändern.
                  </p>
                )}
              </div>

              <div className="rounded-3xl border border-emerald-900/50 bg-gradient-to-br from-[#11243a] via-[#0d1a2c] to-[#0b1423] p-6 shadow-xl shadow-black/20">
                <div className="text-xs font-semibold tracking-[0.18em] text-emerald-300">
                  DEIN {report.training_plan.period_days}-TAGE-TRAININGSPLAN
                </div>
                <h3 className="mt-2 text-xl font-semibold text-white">
                  Ein klarer Weg zur Verbesserung
                </h3>
                <div className="mt-4 rounded-xl border border-emerald-900/60 bg-emerald-950/20 p-4">
                  <div className="text-[11px] font-semibold tracking-wide text-emerald-300">
                    SCHWERPUNKT DIESES ZEITRAUMS
                  </div>
                  <div className="mt-1 text-lg font-semibold text-white">
                    {report.training_plan.focus}
                  </div>
                  <p className="mt-2 line-clamp-2 text-xs leading-5 text-slate-300">
                    {report.training_plan.focus_detail}
                  </p>
                </div>
                <div className="mt-4 space-y-2">
                  {report.training_plan.tasks.map((task, index) => (
                    <div
                      key={task.id}
                      className="rounded-xl border border-slate-800 bg-[#0b1423]/80 p-3"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="flex h-6 w-6 items-center justify-center rounded-full bg-slate-800 text-xs font-semibold text-slate-300">
                            {index + 1}
                          </span>
                          <h4 className="min-w-0 truncate text-sm font-semibold text-slate-100">
                            {task.title}
                          </h4>
                        </div>
                        <span className="text-[10px] text-slate-500">
                          {task.frequency}
                        </span>
                      </div>
                      <div className="mt-2 pl-8 text-xs text-emerald-200">
                        {task.target} · etwa {task.minutes} Minuten
                      </div>
                      <details className="mt-2 pl-8">
                        <summary className="cursor-pointer text-[11px] text-slate-500 hover:text-slate-300">
                          Einzelheiten anzeigen
                        </summary>
                        <p className="mt-1 text-xs leading-5 text-slate-400">
                          {task.description}
                        </p>
                      </details>
                    </div>
                  ))}
                </div>
                <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-slate-800 pt-4">
                  <div>
                    <div className="text-2xl font-bold tabular-nums text-white">
                      {report.training_plan.weekly_puzzle_target}
                    </div>
                    <div className="text-[11px] text-slate-500">
                      eigene Rätsel als Wochenziel
                    </div>
                  </div>
                  <a
                    href="#personal-puzzles"
                    className="rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-500"
                  >
                    Zum Taktiktrainer
                  </a>
                </div>
              </div>
            </section>

            <section className="rounded-3xl border border-slate-800/90 bg-gradient-to-br from-[#142238] to-[#0d1728] p-6 shadow-xl shadow-black/20">
              <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-end">
                <div>
                  <div className="text-xs font-semibold tracking-[0.18em] text-emerald-400">
                    SPIELPHASEN
                  </div>
                  <h3 className="mt-2 text-xl font-semibold text-white">
                    Wo entstehen Deine Fehler?
                  </h3>
                  <p className="mt-1 text-sm text-slate-400">
                    Eigene Züge nach Eröffnung, Mittelspiel und Endspiel geordnet.
                  </p>
                </div>
                <p className="text-xs text-slate-500">
                  Buchzüge und nicht bewertete Züge zählen nicht zur Fehlerquote.
                </p>
              </div>

              <div className="mt-5 grid gap-3 md:grid-cols-3">
                {report.phase_breakdown.map((phase) => {
                  const phaseStyle = {
                    opening: {
                      accent: "text-sky-300",
                      border: "border-sky-900/60",
                      badge: "bg-sky-950/50",
                      bar: "bg-sky-400",
                    },
                    middlegame: {
                      accent: "text-violet-300",
                      border: "border-violet-900/60",
                      badge: "bg-violet-950/50",
                      bar: "bg-violet-400",
                    },
                    endgame: {
                      accent: "text-amber-300",
                      border: "border-amber-900/60",
                      badge: "bg-amber-950/50",
                      bar: "bg-amber-400",
                    },
                  }[phase.phase];
                  return (
                    <article
                      key={phase.phase}
                      className={`flex h-full min-w-0 flex-col rounded-2xl border ${phaseStyle.border} bg-[#0a1322]/90 p-4 shadow-lg shadow-black/10`}
                    >
                      <div className="flex items-center justify-between gap-2">
                        <div className={`text-xs font-bold tracking-[0.12em] ${phaseStyle.accent}`}>
                          {phase.label.toUpperCase()}
                        </div>
                        <span className={`rounded-lg px-2.5 py-1 text-[11px] font-medium text-slate-300 ${phaseStyle.badge}`}>
                          {phase.games_count} Partien
                        </span>
                      </div>

                      <div className="mt-4 grid grid-cols-2 gap-2">
                        <div className="min-w-0 rounded-xl bg-slate-900/80 p-3">
                          <div className="text-[11px] text-slate-500">Accuracy</div>
                          <div className="mt-1 truncate text-2xl font-bold tabular-nums text-emerald-300">
                            {formatPercent(phase.accuracy_percent)}
                          </div>
                        </div>
                        <div className="min-w-0 rounded-xl bg-slate-900/80 p-3">
                          <div className="text-[11px] text-slate-500">Fehlerquote</div>
                          <div className="mt-1 truncate text-2xl font-bold tabular-nums text-white">
                            {formatPercent(phase.error_rate_percent)}
                          </div>
                        </div>
                      </div>

                      <div className="mt-4">
                        <div className="mb-2 flex items-center justify-between gap-2 text-xs">
                          <span className="text-slate-400">Kritische Züge</span>
                          <span className="font-semibold tabular-nums text-slate-200">
                            {phase.error_moves}
                          </span>
                        </div>
                        <div
                          className="h-2 overflow-hidden rounded-full bg-slate-800"
                          role="progressbar"
                          aria-label={`Fehlerquote in der Phase ${phase.label}`}
                          aria-valuemin={0}
                          aria-valuemax={100}
                          aria-valuenow={Math.min(100, Math.max(0, phase.error_rate_percent ?? 0))}
                        >
                          <div
                            className={`h-full rounded-full transition-all ${phaseStyle.bar}`}
                            style={{
                              width: `${Math.min(100, Math.max(0, phase.error_rate_percent ?? 0))}%`,
                            }}
                          />
                        </div>
                      </div>

                      <div className="mt-auto grid grid-cols-3 gap-2 border-t border-slate-800 pt-4">
                        <div className="min-w-0">
                          <div className="text-[10px] leading-4 text-slate-500">Spielerzüge</div>
                          <div className="mt-1 text-sm font-semibold tabular-nums text-slate-200">
                            {phase.player_moves}
                          </div>
                        </div>
                        <div className="min-w-0">
                          <div className="text-[10px] leading-4 text-slate-500">Beste / gute</div>
                          <div className="mt-1 text-sm font-semibold tabular-nums text-emerald-300">
                            {formatPercent(phase.best_or_good_rate_percent)}
                          </div>
                        </div>
                        <div className="min-w-0">
                          <div className="text-[10px] leading-4 text-slate-500">Ø Verlust</div>
                          <div className="mt-1 text-sm font-semibold tabular-nums text-slate-200">
                            {formatPawns(phase.average_centipawn_loss_pawns)}
                          </div>
                        </div>
                      </div>
                      {phase.quality_moves === 0 && (
                        <p className="mt-3 text-xs text-slate-500">
                          Noch keine auswertbaren Züge.
                        </p>
                      )}
                    </article>
                  );
                })}
              </div>
              <p className="mt-3 text-[11px] text-slate-600">
                Spielphasen werden anhand von Zugnummer und Material eingeordnet.
              </p>
            </section>

            <section className="grid items-start gap-4 xl:grid-cols-2">
              <div className="rounded-3xl border border-slate-800/90 bg-[#111b2b] p-6">
                <div className="text-xs font-semibold tracking-[0.18em] text-sky-300">
                  ERÖFFNUNGS-REPERTOIRE
                </div>
                <h3 className="mt-2 text-xl font-semibold text-white">
                  Deine Eröffnungen mit Weiß und Schwarz
                </h3>
                <p className="mt-1 text-xs leading-5 text-slate-400">
                  Nur Eröffnungen, die Du mindestens zweimal mit derselben Farbe gespielt hast.
                </p>
                <div className="mt-4 flex flex-wrap gap-x-3 gap-y-1 rounded-xl bg-slate-900/70 px-3 py-2 text-[11px] text-slate-400">
                  <span>
                    Referenz: <strong className="text-slate-200">{report.opening_database.entries.toLocaleString("de-DE")}</strong> Varianten
                  </span>
                  <span>
                    <strong className="text-slate-200">{report.opening_database.eco_codes.toLocaleString("de-DE")}</strong> ECO-Codes
                  </span>
                  <span>
                    <strong className="text-slate-200">{report.opening_database.names.toLocaleString("de-DE")}</strong> Namen
                  </span>
                </div>
                <p className="mt-2 text-[11px] leading-5 text-slate-500">
                  In {report.opening_repertoire_summary.games_total} Partien:
                  {" "}{report.opening_repertoire_summary.games_named} mit Namen
                  ({report.opening_repertoire_summary.games_from_reference} aus der Zugfolge,
                  {" "}{report.opening_repertoire_summary.games_from_pgn} aus PGN-Angaben),
                  {" "}{report.opening_repertoire_summary.games_without_name} ohne Zuordnung.
                  {" "}{report.opening_repertoire_summary.single_use_openings} einmalige Familien ausgeblendet.
                </p>
                {report.opening_repertoire.length === 0 ? (
                  <p className="mt-5 rounded-xl border border-dashed border-slate-700 p-4 text-sm text-slate-500">
                    {report.opening_repertoire_summary.games_named === 0
                      ? "Für diese Partien ließ sich noch kein Eröffnungsname zuordnen. Die PGN-Zugfolgen und ECO-Angaben werden beim Import geprüft."
                      : "Noch keine Eröffnung mindestens zweimal mit derselben Farbe gespielt. Einmalige Eröffnungen werden absichtlich nicht in das Repertoire aufgenommen."}
                  </p>
                ) : (
                  <div className="mt-4 max-h-[28rem] space-y-2 overflow-y-auto pr-1">
                    {report.opening_repertoire.map((opening) => (
                      <div
                        key={[opening.eco ?? "ohne-eco", opening.opening, opening.color].join("-")}
                        className="grid grid-cols-[minmax(0,1fr)_auto] gap-3 rounded-xl border border-slate-800 bg-[#0a1322]/80 p-3"
                      >
                        <div className="min-w-0">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-[10px] font-semibold text-slate-500">
                              {opening.eco_codes.length > 0
                                ? `${opening.eco_codes.slice(0, 3).join(" · ")}${opening.eco_codes.length > 3 ? ` +${opening.eco_codes.length - 3}` : ""}`
                                : "ECO –"}
                            </span>
                            <span className="rounded-full border border-slate-700 px-2 py-0.5 text-[10px] text-slate-400">
                              {opening.color === "white" ? "Weiß" : "Schwarz"}
                            </span>
                          </div>
                          <div className="mt-1 truncate text-sm font-semibold text-slate-100">
                            {opening.opening}
                          </div>
                          <div className="mt-1 text-[11px] text-slate-500">
                            {opening.games} Partien · {opening.variants} Varianten · {opening.wins} S · {opening.draws} R · {opening.losses} N
                          </div>
                        </div>
                        <div className="text-right">
                          <div className="text-sm font-bold tabular-nums text-emerald-300">
                            {formatPercent(opening.score_percentage)}
                          </div>
                          <div className="mt-1 text-[10px] text-slate-500">
                            Ergebnisquote
                          </div>
                          <div className="mt-2 text-xs tabular-nums text-slate-300">
                            {formatPercent(opening.accuracy_percent)} Accuracy
                          </div>
                          <div className="mt-1 text-[10px] tabular-nums text-slate-500">
                            {formatPercent(opening.error_rate_percent)} Fehler
                          </div>
                        </div>
                      </div>
                    ))}
                  </div>
                )}
              </div>

              <div className="rounded-3xl border border-slate-800/90 bg-[#111b2b] p-6">
                <div className="text-xs font-semibold tracking-[0.18em] text-amber-300">
                  ZEITMANAGEMENT
                </div>
                <h3 className="mt-2 text-xl font-semibold text-white">
                  Deine Bedenkzeiten
                </h3>
                <p className="mt-1 text-sm leading-6 text-slate-400">
                  Nur aus echten Uhrkommentaren der PGN-Dateien berechnet.
                </p>
                {report.clock_analysis.available ? (
                  <>
                    <div className="mt-4 grid grid-cols-2 gap-3">
                      <div className="rounded-xl border border-slate-800 bg-[#0a1322] p-3">
                        <div className="text-[11px] text-slate-500">Durchschnitt</div>
                        <div className="mt-1 text-2xl font-bold tabular-nums text-white">
                          {formatDurationSeconds(report.clock_analysis.average_thinking_seconds)}
                        </div>
                      </div>
                      <div className="rounded-xl border border-slate-800 bg-[#0a1322] p-3">
                        <div className="text-[11px] text-slate-500">Median</div>
                        <div className="mt-1 text-2xl font-bold tabular-nums text-white">
                          {formatDurationSeconds(report.clock_analysis.median_thinking_seconds)}
                        </div>
                      </div>
                    </div>
                    <div className="mt-3 text-xs text-slate-500">
                      {report.clock_analysis.moves_with_clock} eigene Züge mit Uhrzeit aus {report.clock_analysis.annotated_games} Partien.
                    </div>
                    {report.clock_analysis.longest_thinking_moves.length > 0 && (
                      <div className="mt-4 space-y-2">
                        <div className="text-xs font-semibold text-slate-300">
                          Längste Bedenkzeiten
                        </div>
                        {report.clock_analysis.longest_thinking_moves.slice(0, 4).map((move, index) => (
                          <div key={[move.game_id, move.move_number, index].join("-")} className="flex items-center justify-between gap-3 rounded-lg bg-[#0a1322] px-3 py-2 text-xs">
                            <span className="min-w-0 truncate text-slate-300">
                              {move.move_number}{move.color === "white" ? "." : "..."} {move.san} · {phaseLabel(move.phase)}{move.opponent ? ` gegen ${move.opponent}` : ""}
                            </span>
                            <span className="shrink-0 font-semibold tabular-nums text-amber-200">
                              {formatDurationSeconds(move.seconds)}
                            </span>
                          </div>
                        ))}
                      </div>
                    )}
                  </>
                ) : (
                  <p className="mt-5 rounded-xl border border-dashed border-slate-700 p-4 text-sm leading-6 text-slate-500">
                    {report.clock_analysis.note}
                  </p>
                )}
                <p className="mt-3 text-[11px] text-slate-600">
                  Fehlende Uhrdaten werden nicht geschätzt.
                </p>
              </div>
            </section>

            <section className="grid items-start gap-4 xl:grid-cols-2">
              <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-6">
                <h3 className="text-lg font-semibold">
                  Zugqualität
                </h3>
                <p className="mt-1 text-sm text-slate-500">
                  Verteilung der klassifizierten Spielerzüge
                </p>

                {qualityEntries.length === 0 ? (
                  <p className="mt-6 text-sm text-slate-500">
                    Noch keine klassifizierten Züge vorhanden.
                  </p>
                ) : (
                  <div className="mt-6 space-y-5">
                    {qualityEntries.map(([category, count]) => {
                      const percentage =
                        report.move_quality.classification_percentages[
                          category
                        ] ?? 0;

                      return (
                        <div key={category}>
                          <div className="mb-2 flex items-center justify-between gap-3 text-sm">
                            <span className="inline-flex items-center gap-2 text-slate-300">
                              {qualityIconFile(category) && (
                                <Image
                                  src={`/move-icons/${qualityIconFile(category)}.png`}
                                  alt=""
                                  aria-hidden="true"
                                  width={20}
                                  height={20}
                                  sizes="20px"
                                  className="h-5 w-5 shrink-0 object-contain"
                                />
                              )}
                              {QUALITY_LABELS[category] ?? category}
                            </span>
                            <span className="font-mono text-slate-400">
                              {count} · {formatPercent(percentage)}
                            </span>
                          </div>
                          <div className="h-2 overflow-hidden rounded-full bg-slate-800">
                            <div
                              className={`h-full rounded-full ${
                                QUALITY_COLORS[category] ?? "bg-slate-500"
                              }`}
                              style={{
                                width: `${Math.min(100, Math.max(0, percentage))}%`,
                              }}
                            />
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}

                <div className="mt-8 grid grid-cols-2 gap-3 border-t border-slate-800 pt-5">
                  <div>
                    <div className="text-xs text-slate-500">
                      Ø Bewertungsverlust
                    </div>
                    <div className="mt-1 text-xl font-semibold">
                      {formatPawns(
                        report.move_quality.average_centipawn_loss_pawns
                      )}{" "}
                      <span className="text-sm font-normal text-slate-500">
                        Bauern
                      </span>
                    </div>
                    <div className="mt-1 text-xs text-slate-600">
                      {report.move_quality.centipawn_sample_size} CP-Messungen
                    </div>
                  </div>
                  <div>
                    <div className="text-xs text-slate-500">
                      Bereits verlorene Stellungen
                    </div>
                    <div className="mt-1 text-xl font-semibold">
                      {report.move_quality.forced_loss_positions}
                    </div>
                    <div className="mt-1 text-xs text-slate-600">
                      Nicht als neu verursachte Fehler gezählt
                    </div>
                  </div>
                </div>
              </div>

              <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-6">
                <h3 className="text-lg font-semibold">
                  Partienbilanz
                </h3>
                <p className="mt-1 text-sm text-slate-500">
                  Ergebnisse aus Sicht des gesuchten Spielers
                </p>

                <div className="mt-6 grid grid-cols-2 gap-3">
                  {[
                    {
                      label: "Siege",
                      value: report.results.wins,
                      color: "text-emerald-400",
                    },
                    {
                      label: "Remis",
                      value: report.results.draws,
                      color: "text-yellow-400",
                    },
                    {
                      label: "Niederlagen",
                      value: report.results.losses,
                      color: "text-red-400",
                    },
                    {
                      label: "Ohne Ergebnis",
                      value: report.results.unknown_result,
                      color: "text-slate-300",
                    },
                  ].map((item) => (
                    <div
                      key={item.label}
                      className="rounded-xl bg-slate-900 p-4"
                    >
                      <div className="text-sm text-slate-500">
                        {item.label}
                      </div>
                      <div className={`mt-2 text-2xl font-bold ${item.color}`}>
                        {item.value}
                      </div>
                    </div>
                  ))}
                </div>

                <div className="mt-5 rounded-xl border border-slate-800 p-4 text-sm text-slate-400">
                  Gewertete Partien:{" "}
                  <span className="font-semibold text-white">
                    {report.results.rated_games}
                  </span>
                  <p className="mt-2 text-xs text-slate-500">
                    Partien mit dem Ergebnis „*“ können noch nicht
                    für die Spielbilanz gewertet werden.
                  </p>
                </div>
              </div>
            </section>

            <section id="personal-puzzles" className="rounded-3xl border border-emerald-900/50 bg-gradient-to-br from-[#11243a] via-[#0d1a2c] to-[#0b1423] p-6 shadow-xl shadow-black/20">
              <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-end">
                <div>
                  <div className="text-xs font-semibold tracking-[0.18em] text-emerald-300">
                    PERSÖNLICHER TAKTIKTRAINER
                  </div>
                  <h3 className="mt-2 text-xl font-semibold text-white">
                    Löse Deine eigenen Fehlerstellungen
                  </h3>
                  <p className="mt-1 max-w-2xl text-sm leading-6 text-slate-400">
                    Jede Aufgabe stammt aus einer Deiner analysierten Partien. Der damalige Zug bleibt verborgen;
                    Stockfish prüft Deinen Versuch und lässt auch gleichwertige Fortsetzungen gelten.
                  </p>
                </div>
                <div className="grid grid-cols-3 gap-2 text-center">
                  <div className="rounded-xl border border-slate-700 bg-slate-900/70 px-3 py-2">
                    <div className="text-lg font-bold tabular-nums text-white">{puzzleStats.total}</div>
                    <div className="text-[10px] text-slate-500">Aufgaben</div>
                  </div>
                  <div className="rounded-xl border border-emerald-900/60 bg-emerald-950/30 px-3 py-2">
                    <div className="text-lg font-bold tabular-nums text-emerald-300">{puzzleStats.solved}</div>
                    <div className="text-[10px] text-slate-500">Gelöst</div>
                  </div>
                  <div className="rounded-xl border border-slate-700 bg-slate-900/70 px-3 py-2">
                    <div className="text-lg font-bold tabular-nums text-white">{puzzleStats.remaining}</div>
                    <div className="text-[10px] text-slate-500">Fällig</div>
                  </div>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-2">
                <label className="flex items-center gap-2 text-xs text-slate-400">
                  Spielphase
                  <select
                    value={puzzlePhaseFilter}
                    onChange={(event) => setPuzzlePhaseFilter(event.target.value as "all" | "opening" | "middlegame" | "endgame")}
                    className="rounded-lg border border-slate-700 bg-slate-900 px-3 py-2 text-sm text-slate-200 outline-none transition focus:border-emerald-500"
                  >
                    <option value="all">Alle Phasen</option>
                    <option value="opening">Eröffnung</option>
                    <option value="middlegame">Mittelspiel</option>
                    <option value="endgame">Endspiel</option>
                  </select>
                </label>
                <span className="text-[11px] text-slate-500">
                  Die Aufgaben werden passend zur gewählten Phase neu zusammengestellt.
                </span>
              </div>

              {puzzleLoading ? (
                <div className="mt-6 rounded-2xl border border-slate-800 bg-slate-950/40 p-8 text-center text-sm text-slate-400">
                  Deine Rätsel werden aus den analysierten Partien zusammengestellt ...
                </div>
              ) : puzzleError && !currentPuzzle ? (
                <div className="mt-6 rounded-xl border border-red-900/70 bg-red-950/30 p-4 text-sm text-red-300">
                  {puzzleError}
                </div>
              ) : !currentPuzzle ? (
                <div className="mt-6 rounded-2xl border border-dashed border-slate-700 bg-slate-950/30 p-8 text-center">
                  <h4 className="font-semibold text-slate-200">
                    {puzzleStats.total === 0
                      ? "Noch keine passenden Rätsel"
                      : puzzleStats.remaining === 0
                        ? "Alle derzeit fälligen Aufgaben erledigt"
                        : "Alle derzeit geladenen Aufgaben bearbeitet"}
                  </h4>
                  <p className="mx-auto mt-2 max-w-xl text-sm leading-6 text-slate-500">
                    {puzzleStats.total === 0
                      ? "Nach der vollständigen Analyse Deiner Partien werden hier Patzer, Fehler, verpasste Gewinnchancen und Mattmöglichkeiten als Aufgaben angeboten."
                      : puzzleStats.remaining === 0
                        ? "Du hast alle fälligen Stellungen gelöst. Bereits gelöste Aufgaben kehren nach 1, 2, 4, 8, 16 und höchstens 30 Tagen zurück; neue Fehleraufgaben erscheinen nach weiteren analysierten Partien."
                        : `Noch ${puzzleStats.remaining} Aufgaben sind zur Lösung oder Wiederholung fällig. Lade die Spieleranalyse erneut, sobald neue Partien ausgewertet sind.`}
                  </p>
                </div>
              ) : (
                <div>
                  {puzzleError && (
                    <div className="mb-4 rounded-xl border border-red-900/70 bg-red-950/30 p-3 text-sm text-red-300">
                      {puzzleError}
                    </div>
                  )}
                  <div className="mt-5 grid gap-5 lg:grid-cols-[minmax(0,1.05fr)_minmax(300px,0.95fr)]">
                  <div className="mx-auto w-full max-w-[500px]">
                    <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
                      <div>
                        <span className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${classificationBadge(currentPuzzle.classification)}`}>
                          {QUALITY_LABELS[currentPuzzle.classification] ?? currentPuzzle.classification}
                        </span>
                        <span className="ml-2 text-xs text-slate-500">
                          {phaseLabel(currentPuzzle.phase)}
                        </span>
                        {currentPuzzle.review_due && currentPuzzle.solved && (
                          <span className="ml-2 rounded-full border border-amber-900/70 bg-amber-950/30 px-2 py-1 text-[10px] font-semibold text-amber-300">
                            Wiederholung fällig
                          </span>
                        )}
                      </div>
                      <span className="text-xs text-slate-500">
                        Aufgabe {puzzleIndex + 1} von {puzzles.length}
                        {currentPuzzle.solved && !currentPuzzle.review_due
                          ? ` · Nächste Wiederholung in ${currentPuzzle.review_interval_days} Tagen`
                          : ""}
                      </span>
                    </div>
                    <div className="overflow-hidden rounded-2xl border border-slate-700 bg-slate-950 p-2">
                      <Chessboard
                        options={{
                          position: puzzleFen || currentPuzzle.fen,
                          boardOrientation: currentPuzzle.color,
                          allowDragging: !puzzleBusy
                            && !pendingPuzzlePromotion
                            && !puzzleAwaitingEngine
                            && !puzzleContinuationDone
                            && (puzzleContinuation || (!puzzleResult?.correct && !puzzleResult?.revealed)),
                          showNotation: true,
                          onPieceDrop: handlePuzzlePieceDrop,
                          onSquareClick: handlePuzzleSquareClick,
                          squareRenderer: ({ square, piece, children }) => (
                            <div className="relative h-full w-full">
                              {children}

                              {square === selectedPuzzleSquare && (
                                <span className="pointer-events-none absolute inset-1 z-10 rounded-md ring-4 ring-amber-400/90" />
                              )}

                              {legalPuzzleTargets.includes(square) && (
                                <span
                                  className={`pointer-events-none absolute z-10 rounded-full ${
                                    piece
                                      ? "inset-1 border-4 border-emerald-400/80"
                                      : "left-1/2 top-1/2 h-3 w-3 -translate-x-1/2 -translate-y-1/2 bg-emerald-500/70 shadow"
                                  }`}
                                />
                              )}
                            </div>
                          ),
                        }}
                      />
                    </div>
                    {pendingPuzzlePromotion && (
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
                              onClick={() => completePuzzlePromotion(promotion)}
                              className="rounded-lg border border-slate-700 bg-slate-900 px-2 py-2 text-sm text-slate-200 transition hover:border-emerald-500 hover:text-emerald-200"
                            >
                              {label}
                            </button>
                          ))}
                        </div>
                        <button
                          type="button"
                          onClick={() => setPendingPuzzlePromotion(null)}
                          className="mt-2 text-xs text-slate-500 transition hover:text-slate-300"
                        >
                          Abbrechen
                        </button>
                      </div>
                    )}
                    <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                      <span>Figur anklicken: legale Zielfelder werden markiert; Ziehen geht ebenso.</span>
                      <span>{currentPuzzle.attempts} Versuche · {currentPuzzle.failed_attempts} Fehlversuche</span>
                    </div>
                  </div>

                  <div className="flex flex-col">
                    <div className="rounded-2xl border border-slate-800 bg-[#0a1322]/80 p-4">
                      <div className="text-xs font-semibold tracking-wide text-slate-400">
                        DEINE AUFGABE
                      </div>
                      <h4 className="mt-2 text-lg font-semibold text-white">
                        Finde den stärksten Zug
                      </h4>
                      <p className="mt-2 text-sm leading-6 text-slate-400">
                        In Deiner Partie gegen {currentPuzzle.opponent ?? "Deinen Gegner"} hast Du in Zug {currentPuzzle.move_number}
                        eine kritische Entscheidung getroffen. Finde jetzt selbst die beste Fortsetzung.
                      </p>
                      <div className="mt-4 rounded-xl bg-slate-900 p-3">
                        <div className="text-[11px] text-slate-500">Damals gespielt</div>
                        <div className="mt-1 font-mono text-lg text-slate-300">
                          {movePrefix(currentPuzzle.move_number, currentPuzzle.color)} {currentPuzzle.played_move_san}
                        </div>
                        <div className="mt-1 text-[11px] text-slate-600">
                          Dieser Zug wird nach Deiner Lösung erklärt.
                        </div>
                      </div>
                    </div>

                    {puzzleBusy && (
                      <div className="mt-3 rounded-xl border border-slate-700 bg-slate-900/70 p-3 text-sm text-slate-400">
                        {puzzleContinuation ? "Stockfish ermittelt den besten gegnerischen Zug ..." : "Stockfish prüft Deinen Zug ..."}
                      </div>
                    )}

                    {puzzleContinuation && (
                      <div className="mt-3 rounded-xl border border-sky-900/70 bg-sky-950/20 p-4">
                        <div className="text-xs font-semibold tracking-wide text-sky-300">
                          PARTIE-FORTSETZUNG
                        </div>
                        {lastEngineMove && (
                          <p className="mt-2 text-sm text-slate-200">
                            Bester gegnerischer Zug: <span className="font-mono font-semibold text-sky-200">{lastEngineMove}</span>
                          </p>
                        )}
                        {puzzleContinuationDone ? (
                          <p className="mt-2 text-sm text-slate-300">Die Stellung ist beendet.</p>
                        ) : puzzleAwaitingEngine && !puzzleBusy ? (
                          <div className="mt-2">
                            <p className="text-xs text-amber-200">Die Engine-Antwort steht noch aus.</p>
                            <button
                              type="button"
                              onClick={() => void requestPuzzleBestReply(puzzleFen)}
                              className="mt-2 rounded-lg border border-slate-600 px-3 py-2 text-xs text-slate-200 hover:border-sky-600"
                            >
                              Enginezug wiederholen
                            </button>
                          </div>
                        ) : (
                          <p className="mt-2 text-xs text-slate-400">
                            Du bist wieder am Zug. Nach Deinem Zug antwortet Stockfish automatisch.
                          </p>
                        )}
                      </div>
                    )}

                    {puzzleResult?.message && (
                      <div className={`mt-3 rounded-xl border p-3 text-sm ${puzzleResult.correct ? "border-emerald-800 bg-emerald-950/30 text-emerald-200" : "border-amber-900 bg-amber-950/20 text-amber-200"}`}>
                        {puzzleResult.message}
                        {!puzzleResult.correct && !puzzleResult.revealed && (
                          <span className="mt-1 block text-xs text-amber-200/70">
                            Du kannst einen weiteren Zug versuchen oder Dir die Lösung zeigen lassen.
                          </span>
                        )}
                      </div>
                    )}

                    {!puzzleResult?.correct && !puzzleResult?.revealed && puzzleResult?.explanation && (
                      <div className="mt-3 rounded-xl border border-amber-900/60 bg-[#171525] p-4">
                        <div className="text-[11px] font-bold tracking-[0.12em] text-amber-300">
                          WARUM DIESER ZUG NICHT AUSREICHT
                        </div>
                        <p className="mt-2 text-sm leading-6 text-slate-200">
                          {puzzleResult.explanation}
                        </p>
                        {puzzleResult.opponent_reply_line_san && (
                          <div className="mt-3 rounded-lg bg-slate-950/70 px-3 py-2">
                            <div className="text-[10px] font-semibold tracking-wide text-slate-500">
                              ENGINE-GEGENFORTSETZUNG
                            </div>
                            <div className="mt-1 break-words font-mono text-sm leading-6 text-amber-100">
                              {puzzleResult.opponent_reply_line_san}
                            </div>
                          </div>
                        )}
                      </div>
                    )}

                    {(puzzleResult?.correct || puzzleResult?.revealed) && (
                      <div className="mt-3 rounded-xl border border-emerald-900/70 bg-emerald-950/20 p-4">
                        <div className="text-xs font-semibold tracking-wide text-emerald-300">
                          {puzzleResult.correct ? "AUFGABE GELÖST" : "LÖSUNG"}
                        </div>
                        <div className="mt-2 font-mono text-xl font-bold text-emerald-200">
                          {movePrefix(currentPuzzle.move_number, currentPuzzle.color)} {puzzleResult.accepted_move_san ?? puzzleResult.best_move_san}
                        </div>
                        {puzzleResult.accepted_move_san
                          && puzzleResult.best_move_san
                          && puzzleResult.accepted_move_san !== puzzleResult.best_move_san && (
                            <p className="mt-2 text-xs text-slate-400">
                              Stärkster Engine-Kandidat: <span className="font-mono text-slate-300">{puzzleResult.best_move_san}</span>
                            </p>
                          )}
                        {puzzleResult.explanation && (
                          <p className="mt-2 text-sm leading-6 text-slate-300">
                            {puzzleResult.explanation}
                          </p>
                        )}
                        {puzzleResult.best_line_san && (
                          <p className="mt-3 text-xs leading-5 text-slate-400">
                            Engine-Hauptvariante: <span className="font-mono text-slate-300">{puzzleResult.best_line_san}</span>
                          </p>
                        )}
                      </div>
                    )}

                    <div className="mt-auto flex flex-wrap gap-2 pt-4">
                      {puzzleResult?.correct && !puzzleContinuation && (
                        <button
                          type="button"
                          onClick={startPuzzleContinuation}
                          disabled={puzzleBusy}
                          className="rounded-xl bg-sky-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-sky-500 disabled:opacity-50"
                        >
                          Partie fortsetzen
                        </button>
                      )}
                      {(puzzleResult?.correct || puzzleResult?.revealed || puzzleContinuation) && (
                        <>
                          <button
                            type="button"
                            onClick={undoPuzzleTurn}
                            disabled={puzzleBusy || puzzleTurnHistory.length === 0}
                            className="rounded-xl border border-slate-700 px-4 py-2.5 text-sm text-slate-300 transition hover:border-slate-500 hover:text-white disabled:opacity-40"
                          >
                            Zug zurück
                          </button>
                          <button
                            type="button"
                            onClick={restartPuzzle}
                            disabled={puzzleBusy}
                            className="rounded-xl border border-slate-700 px-4 py-2.5 text-sm text-slate-300 transition hover:border-slate-500 hover:text-white disabled:opacity-40"
                          >
                            Neu starten
                          </button>
                        </>
                      )}
                      {!puzzleResult?.correct && !puzzleResult?.revealed && (
                        <button
                          type="button"
                          onClick={revealPuzzleSolution}
                          disabled={puzzleBusy}
                          className="rounded-xl border border-slate-700 px-4 py-2.5 text-sm text-slate-300 transition hover:border-slate-500 hover:text-white disabled:opacity-50"
                        >
                          Lösung anzeigen
                        </button>
                      )}
                      {(puzzleResult?.correct || puzzleResult?.revealed) && (
                        <button
                          type="button"
                          onClick={nextPuzzle}
                          disabled={puzzleBusy}
                          className="rounded-xl bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
                        >
                          Nächstes Rätsel
                        </button>
                      )}
                      <Link
                        href={`/?game_id=${currentPuzzle.game_id}&ply=${currentPuzzle.ply}&color=${currentPuzzle.color}`}
                        className="rounded-xl border border-slate-700 px-4 py-2.5 text-sm text-slate-300 transition hover:border-emerald-700 hover:text-emerald-300"
                      >
                        Originalpartie öffnen
                      </Link>
                    </div>
                  </div>
                  </div>
                </div>
              )}
            </section>

            <section className="rounded-3xl border border-slate-800/90 bg-[#111b2b] p-6 shadow-xl shadow-black/20">
              <div className="flex flex-col justify-between gap-2 sm:flex-row sm:items-end">
                <div>
                  <div className="text-xs font-semibold tracking-[0.18em] text-amber-300">
                    DEIN LERNSTOFF
                  </div>
                  <h3 className="mt-2 text-xl font-semibold text-white">
                    Die wichtigsten Fehler aus Deinen Partien
                  </h3>
                  <p className="mt-1 text-sm text-slate-400">
                    Kritische eigene Züge, nach Schwere und Bewertungsverlust geordnet.
                  </p>
                </div>
                <span className="text-xs text-slate-500">
                  Höchstens 6 Beispiele statt einer langen Fundliste
                </span>
              </div>

              {report.learning_examples.length === 0 ? (
                <p className="mt-6 rounded-xl border border-dashed border-slate-700 p-5 text-sm text-slate-500">
                  Noch keine kritischen Spielerzüge mit verwertbarer Engine-Empfehlung vorhanden.
                </p>
              ) : (
                <div className="mt-5 grid gap-3 lg:grid-cols-2">
                  {report.learning_examples.map((example, index) => (
                    <article
                      key={`${example.game_id}-${example.move_number}-${example.color}-${index}`}
                      className="rounded-2xl border border-slate-800 bg-[#0b1423] p-4 transition hover:border-slate-700"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className={`rounded-full border px-2.5 py-1 text-[11px] font-semibold ${classificationBadge(example.classification)}`}>
                          {QUALITY_LABELS[example.classification] ?? example.classification}
                        </span>
                        <span className="rounded-full border border-slate-700 px-2.5 py-1 text-[11px] text-slate-400">
                          {phaseLabel(example.phase)}
                        </span>
                      </div>
                      <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                        <span>
                          Partie #{example.game_id} · {example.date ?? "Datum unbekannt"}
                        </span>
                        <span>gegen {example.opponent ?? "Unbekannt"}</span>
                      </div>
                      <Link
                        href={`/?game_id=${example.game_id}&ply=${example.ply}&color=${example.color}`}
                        className="mt-3 inline-flex items-center gap-2 text-xs font-semibold text-sky-300 transition hover:text-sky-200"
                      >
                        Partie an dieser Stelle öffnen
                        <span aria-hidden="true">→</span>
                      </Link>
                      <div className="mt-3 rounded-xl bg-slate-900/80 p-3">
                        <div className="text-[11px] text-slate-500">Gespielt</div>
                        <div className="mt-1 font-mono text-lg font-semibold text-slate-100">
                          {movePrefix(example.move_number, example.color)} {example.played_move_san}
                        </div>
                      </div>
                      <details className="mt-3 rounded-xl border border-slate-800 bg-slate-900/60 p-3">
                        <summary className="cursor-pointer text-xs font-semibold text-slate-300 hover:text-white">
                          Bessere Fortsetzung und Erklärung aufdecken
                        </summary>
                        <div className="mt-3 rounded-xl border border-emerald-900/60 bg-emerald-950/20 p-3">
                          <div className="text-[11px] text-emerald-300/70">Bessere Möglichkeit</div>
                          <div className="mt-1 font-mono text-lg font-semibold text-emerald-200">
                            {example.best_move_san
                              ? `${movePrefix(example.move_number, example.color)} ${example.best_move_san}`
                              : "Nicht hinterlegt"}
                          </div>
                        </div>
                        {example.explanation ? (
                          <p className="mt-3 text-sm leading-6 text-slate-300">
                            {example.explanation}
                          </p>
                        ) : (
                          <p className="mt-3 text-sm text-slate-500">
                            Der Zug wich deutlich von der stärksten Engine-Empfehlung ab.
                          </p>
                        )}
                        {(example.best_line_san || example.opponent_line_san) && (
                          <details className="mt-3 rounded-xl border border-slate-800 bg-slate-900/60 px-3 py-2">
                            <summary className="cursor-pointer text-xs font-medium text-slate-400 hover:text-slate-200">
                              Engine-Fortsetzung anzeigen
                            </summary>
                            {example.best_line_san && (
                              <p className="mt-2 text-xs leading-5 text-slate-300">
                                Beste Variante: <span className="font-mono">{example.best_line_san}</span>
                              </p>
                            )}
                            {example.opponent_line_san && (
                              <p className="mt-2 text-xs leading-5 text-slate-400">
                                Nach dem gespielten Zug: <span className="font-mono">{example.opponent_line_san}</span>
                              </p>
                            )}
                          </details>
                        )}
                      </details>
                    </article>
                  ))}
                </div>
              )}

              <details className="mt-5 rounded-2xl border border-slate-800 bg-[#0b1423] p-4">
                <summary className="cursor-pointer text-sm font-semibold text-slate-300 hover:text-white">
                  Erkannte taktische Muster ({report.tactical_patterns.total_findings})
                </summary>
                <p className="mt-2 text-xs leading-5 text-slate-500">
                  Diese Motive ergänzen die Fehlerbeispiele. Ein Kandidat ist noch kein Beweis
                  für einen tatsächlichen Materialgewinn.
                </p>
                {motifEntries.length > 0 ? (
                  <div className="mt-3 grid gap-2 sm:grid-cols-2 xl:grid-cols-3">
                    {motifEntries.slice(0, 6).map(([motif, count]) => (
                      <div
                        key={motif}
                        className="flex items-center justify-between rounded-xl bg-slate-900 px-3 py-2"
                      >
                        <span className="text-xs text-slate-300">
                          {MOTIF_LABELS[motif] ?? motif}
                        </span>
                        <span className="text-sm font-semibold tabular-nums text-white">{count}</span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="mt-3 text-xs text-slate-500">Noch keine Motive erfasst.</p>
                )}
              </details>
            </section>

            <section className="rounded-3xl border border-slate-800/90 bg-[#111b2b] p-6 shadow-xl shadow-black/20">
              <div className="flex flex-col justify-between gap-3 lg:flex-row lg:items-end">
                <div>
                  <div className="text-xs font-semibold tracking-[0.18em] text-sky-300">
                    FORTSCHRITT
                  </div>
                  <h3 className="mt-2 text-xl font-semibold text-white">
                    Entwicklung über Deine Partien
                  </h3>
                  <p className="mt-1 text-sm text-slate-400">
                    Kritische Zugquote je Partie, zeitlich geordnet – links älter, rechts neuer.
                  </p>
                </div>
                <div className="grid grid-cols-2 gap-2 md:grid-cols-4">
                  <div className="rounded-xl border border-slate-700 bg-slate-900/70 px-4 py-3">
                    <div className="text-[11px] text-slate-500">Letzte Partie · Fehlerquote</div>
                    <div className="mt-1 text-xl font-bold tabular-nums text-white">
                      {report.game_trend.length > 0
                        ? formatPercent(report.game_trend[report.game_trend.length - 1].error_rate_percent)
                        : "–"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-700 bg-slate-900/70 px-4 py-3">
                    <div className="text-[11px] text-slate-500">Schnitt · Fehlerquote · letzte 5</div>
                    <div className="mt-1 text-xl font-bold tabular-nums text-white">
                      {report.game_trend.length > 0
                        ? formatPercent(report.game_trend[report.game_trend.length - 1].rolling_error_rate_percent)
                        : "–"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-700 bg-slate-900/70 px-4 py-3">
                    <div className="text-[11px] text-slate-500">Letzte Partie · Accuracy</div>
                    <div className="mt-1 text-xl font-bold tabular-nums text-white">
                      {report.game_trend.length > 0
                        ? formatPercent(report.game_trend[report.game_trend.length - 1].accuracy_percent)
                        : "–"}
                    </div>
                  </div>
                  <div className="rounded-xl border border-slate-700 bg-slate-900/70 px-4 py-3">
                    <div className="text-[11px] text-slate-500">Schnitt · Accuracy · letzte 5</div>
                    <div className="mt-1 text-xl font-bold tabular-nums text-white">
                      {report.game_trend.length > 0
                        ? formatPercent(report.game_trend[report.game_trend.length - 1].rolling_accuracy_percent)
                        : "–"}
                    </div>
                  </div>
                </div>
              </div>

              {report.game_trend.length === 0 ? (
                <p className="mt-5 rounded-xl border border-dashed border-slate-700 p-5 text-sm text-slate-500">
                  Noch keine abgeschlossenen Partien vorhanden.
                </p>
              ) : (
                <>
                  <div className="mt-6 rounded-2xl border border-slate-800 bg-[#0a1322] p-4">
                    <div className="mb-3 flex items-center justify-between gap-3 text-xs text-slate-500">
                      <span>Fehlerquote je Partie</span>
                      <span>Skala: 0–100 %</span>
                    </div>
                    <div className="flex h-44 min-w-0 items-end gap-1 overflow-x-auto pb-2">
                      {report.game_trend.map((game, index) => (
                        <Link
                          key={game.game_id}
                          href={`/?game_id=${game.game_id}`}
                          aria-label={`Partie #${game.game_id} gegen ${game.opponent ?? "Unbekannt"} öffnen`}
                          className="group flex h-full min-w-[22px] flex-1 flex-col items-center justify-end gap-2 rounded-t-md outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
                          title={`Partie #${game.game_id} · ${game.date ?? "Datum unbekannt"} · gegen ${game.opponent ?? "Unbekannt"} · Fehlerquote ${formatPercent(game.error_rate_percent)} · ${game.error_moves} Fehler bei ${game.quality_moves} auswertbaren Zügen · Partie öffnen`}
                        >
                          <div className="flex h-36 w-full items-end rounded-t-md bg-slate-900/80 p-0.5 transition group-hover:bg-slate-800">
                            <div
                              className={`w-full rounded-t-sm ${errorBarColor(game.error_rate_percent)} transition-opacity group-hover:opacity-80`}
                              style={{
                                height: game.error_rate_percent === null
                                  ? "0%"
                                  : `${Math.max(2, Math.min(100, game.error_rate_percent))}%`,
                              }}
                            />
                          </div>
                          <span className="text-[9px] tabular-nums text-slate-600 transition group-hover:text-emerald-300">
                            {index + 1}
                          </span>
                        </Link>
                      ))}
                    </div>
                    <div className="mt-1 flex items-center justify-between text-[10px] text-slate-600">
                      <span>Älteste Partie</span>
                      <span>Neueste Partie</span>
                    </div>
                  </div>

                  <div className="mt-5">
                    <div className="mb-3 flex items-center justify-between gap-3">
                      <h4 className="text-sm font-semibold text-slate-200">
                        Die letzten fünf Partien
                      </h4>
                      <span className="text-xs text-slate-500">
                        Kritische Züge / auswertbare Züge
                      </span>
                    </div>
                    <div className="overflow-hidden rounded-2xl border border-slate-800">
                      <div className="hidden grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_80px_110px_80px] gap-3 bg-slate-900/80 px-4 py-2 text-[11px] uppercase tracking-wide text-slate-500 sm:grid">
                        <span>Partie / Gegner</span>
                        <span>Datum · Farbe · Ergebnis</span>
                        <span className="text-right">Kritische Züge</span>
                        <span className="text-right">Fehlerquote</span>
                        <span className="text-right">Accuracy</span>
                      </div>
                      {[...report.game_trend].slice(-5).reverse().map((game) => (
                        <div
                          key={game.game_id}
                          className="grid gap-2 border-t border-slate-800 bg-[#0b1423] px-4 py-3 sm:grid-cols-[minmax(0,1.3fr)_minmax(0,1fr)_80px_110px_80px] sm:items-center sm:gap-3"
                        >
                          <div className="min-w-0">
                            <Link
                              href={`/?game_id=${game.game_id}`}
                              aria-label={`Partie #${game.game_id} gegen ${game.opponent ?? "Unbekannt"} öffnen`}
                              className="group inline-flex max-w-full flex-col rounded-sm outline-none focus-visible:ring-2 focus-visible:ring-emerald-500"
                            >
                              <span className="truncate text-sm font-medium text-slate-200 transition group-hover:text-emerald-300">
                                Partie #{game.game_id} · {game.opponent ?? "Unbekannt"}
                              </span>
                              <span className="mt-0.5 text-[10px] text-slate-600 transition group-hover:text-emerald-400">
                                Partie öffnen
                              </span>
                            </Link>
                          </div>
                          <div className="text-xs text-slate-500">
                            {game.date ?? "Datum unbekannt"} · {colorLabel(game.color)} · {resultLabel(game.result)}
                          </div>
                          <div className="text-xs text-slate-400 sm:text-right">
                            {game.error_moves} / {game.quality_moves}
                          </div>
                          <div className="flex items-center justify-between gap-3 sm:justify-end">
                            <div className="h-1.5 w-16 overflow-hidden rounded-full bg-slate-800 sm:w-20">
                              <div
                                className={`h-full ${errorBarColor(game.error_rate_percent)}`}
                                style={{ width: `${Math.min(100, Math.max(0, game.error_rate_percent ?? 0))}%` }}
                              />
                            </div>
                            <span className="w-14 text-right font-mono text-sm text-white">
                              {formatPercent(game.error_rate_percent)}
                            </span>
                          </div>
                          <div className="text-right font-mono text-sm text-emerald-300 sm:text-right">
                            {formatPercent(game.accuracy_percent)}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              )}

              <p className="mt-3 text-[11px] text-slate-600">
                Der Fünf-Partien-Schnitt ist nach auswertbaren Spielerzügen gewichtet.
              </p>
            </section>

          </>
        )}
      </div>
    </main>
  );
}
