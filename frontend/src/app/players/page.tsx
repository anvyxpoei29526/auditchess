"use client";

import Link from "next/link";

import { useEffect, useState, type FormEvent } from "react";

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
  game_trend: {
    game_id: number;
    date: string | null;
    event: string | null;
    opponent: string | null;
    color: string | null;
    result: string;
    analyzed_moves: number;
    classified_moves: number;
    error_moves: number;
    error_rate_percent: number | null;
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
  notes: string[];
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

function confidenceLabel(value: string) {
  const labels: Record<string, string> = {
    confirmed: "Motiv festgestellt",
    verified: "Durch Engine-Variante bestätigt",
    refuted: "Durch Engine-Variante widerlegt",
    superseded: "Durch forcierte Mattfolge überlagert",
    uncertain: "Nicht sicher entscheidbar",
    candidate: "Noch ungeprüfter Kandidat",
  };

  return labels[value] ?? "Nicht bewertet";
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
    <div className="rounded-2xl border border-slate-800 bg-[#111b2b] p-5">
      <div className="text-sm text-slate-400">{label}</div>
      <div className="mt-2 text-3xl font-bold tracking-tight text-white">
        {value}
      </div>
      {description && (
        <div className="mt-2 text-xs text-slate-500">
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
    <main className="min-h-screen bg-[#080d18] text-slate-100">
      <header className="border-b border-slate-800 bg-[#0c1422]">
        <div className="mx-auto flex max-w-[1500px] items-center justify-between gap-4 px-6 py-5">
          <div>
            <div className="text-xs font-bold tracking-[0.3em] text-emerald-400">
              CHESS INTELLIGENCE
            </div>
            <h1 className="mt-1 text-2xl font-bold tracking-tight">
              Spieleranalyse
            </h1>
          </div>

          <Link
            href="/"
            className="rounded-lg border border-slate-700 px-4 py-2 text-sm text-slate-300 transition hover:border-emerald-700 hover:text-emerald-300"
          >
            Zurück zu AuditChess
          </Link>
        </div>
      </header>

      <div className="mx-auto max-w-[1500px] space-y-6 px-6 py-8">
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

            <section className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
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
                label="Fehlerquote"
                value={formatPercent(report.move_quality.error_rate_percent)}
                description={`${report.move_quality.error_moves} Ungenauigkeiten, Fehler, Patzer oder verpasste Matts`}
              />
              <MetricCard
                label="Bester oder guter Zug"
                value={formatPercent(report.move_quality.best_or_good_rate_percent)}
                description={`${report.move_quality.classification_counts.best ?? 0} beste und ${report.move_quality.classification_counts.good ?? 0} gute Züge`}
              />
            </section>

            <section className="grid gap-6 xl:grid-cols-2">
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
                            <span className="text-slate-300">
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

            <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-6">
              <h3 className="text-lg font-semibold">
                Taktische Hinweise
              </h3>
              <p className="mt-1 text-sm text-slate-500">
                Erkannte Motive und deren Prüfung anhand der
                vorhandenen Stockfish-Hauptvarianten
              </p>

              <div className="mt-5 grid gap-3 sm:grid-cols-2 xl:grid-cols-4">
                <MetricCard
                  label="Alle Hinweise"
                  value={report.tactical_patterns.total_findings}
                />
                <MetricCard
                  label="Bestätigt"
                  value={
                    (report.tactical_patterns.confidence_counts.confirmed ?? 0) +
                    (report.tactical_patterns.confidence_counts.verified ?? 0)
                  }
                />
                <MetricCard
                  label="Kandidaten"
                  value={
                    report.tactical_patterns.confidence_counts.candidate ?? 0
                  }
                />
                <MetricCard
                  label="Widerlegt / überlagert / unsicher"
                  value={
                    (report.tactical_patterns.confidence_counts.refuted ?? 0) +
                    (report.tactical_patterns.confidence_counts.superseded ?? 0) +
                    (report.tactical_patterns.confidence_counts.uncertain ?? 0)
                  }
                />
              </div>

              {motifEntries.length > 0 ? (
                <div className="mt-6 grid gap-3 sm:grid-cols-2">
                  {motifEntries.map(([motif, count]) => (
                    <div
                      key={motif}
                      className="flex items-center justify-between rounded-xl bg-slate-900 p-4"
                    >
                      <span className="text-sm text-slate-300">
                        {MOTIF_LABELS[motif] ?? motif}
                      </span>
                      <span className="text-lg font-semibold text-white">
                        {count}
                      </span>
                    </div>
                  ))}
                </div>
              ) : (
                <p className="mt-5 text-sm text-slate-500">
                  Keine taktischen Hinweise vorhanden.
                </p>
              )}

              {report.tactical_patterns.examples.length > 0 && (
                <div className="mt-6 space-y-3">
                  <h4 className="text-sm font-semibold text-slate-300">
                    Beispiele aus den Partien
                  </h4>

                  {report.tactical_patterns.examples.map((example, index) => (
                    <div
                      key={`${example.game_id}-${index}`}
                      className="rounded-xl border border-slate-800 bg-slate-900 p-4"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="text-sm font-semibold text-white">
                          Partie #{example.game_id} · {example.player_move}
                        </span>
                        <span className="text-xs text-emerald-400">
                          {MOTIF_LABELS[example.motif] ?? example.motif}
                        </span>
                      </div>
                      <p className="mt-2 text-sm text-slate-400">
                        Beste gegnerische Antwort:{" "}
                        <span className="font-semibold text-slate-200">
                          {example.opponent_reply}
                        </span>
                      </p>
                      <p className="mt-2 text-sm leading-6 text-slate-500">
                        {example.description}
                      </p>
                      <div className="mt-2 text-xs text-slate-600">
                        Einstufung:{" "}
                        {confidenceLabel(example.confidence)}
                      </div>
                    </div>
                  ))}
                </div>
              )}

              <p className="mt-5 text-xs leading-5 text-slate-500">
                Ein taktischer Kandidat ist noch kein Beweis für einen
                tatsächlichen Materialgewinn. Die Gewinnbarkeit muss
                gesondert geprüft werden.
              </p>
            </section>

            <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-6">
              <h3 className="text-lg font-semibold">
                Entwicklung über die Partien
              </h3>
              <p className="mt-1 text-sm text-slate-500">
                Fehlerquote und Zugqualität der letzten analysierten Partien
              </p>

              {report.game_trend.length === 0 ? (
                <p className="mt-5 text-sm text-slate-500">
                  Noch keine abgeschlossenen Partien vorhanden.
                </p>
              ) : (
                <div className="mt-5 space-y-3">
                  {[...report.game_trend].reverse().map((game) => (
                    <div
                      key={game.game_id}
                      className="rounded-xl border border-slate-800 bg-slate-900 p-4"
                    >
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <div className="font-semibold text-white">
                            Partie #{game.game_id}
                            <span className="ml-2 text-sm font-normal text-slate-400">
                              gegen {game.opponent ?? "Unbekannt"}
                            </span>
                          </div>
                          <div className="mt-1 text-xs text-slate-500">
                            {game.date ?? "Datum unbekannt"} ·{" "}
                            {colorLabel(game.color)} · {resultLabel(game.result)}
                          </div>
                        </div>

                        <div className="text-right">
                          <div className="font-mono text-lg font-semibold text-white">
                            {formatPercent(game.error_rate_percent)}
                          </div>
                          <div className="text-xs text-slate-500">
                            Fehlerquote
                          </div>
                        </div>
                      </div>

                      <div className="mt-4 flex flex-wrap gap-x-5 gap-y-2 text-xs text-slate-400">
                        <span>{game.analyzed_moves} Züge</span>
                        <span>{game.best_moves} beste</span>
                        <span>{game.good_moves} gute</span>
                        <span>{game.inaccuracies} ungenaue</span>
                        <span>{game.mistakes} Fehler</span>
                        <span>{game.blunders} Patzer</span>
                        <span>{game.missed_mates} verpasste Matts</span>
                        <span>{game.book_moves} Buchzüge</span>
                        <span>{game.brilliant_moves} brillante</span>
                        <span>{game.great_moves} großartige</span>
                        <span>{game.excellent_moves} ausgezeichnete</span>
                        <span>{game.miss_moves} Misses</span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </section>

            <section className="rounded-2xl border border-slate-800 bg-[#111b2b] p-6">
              <h3 className="text-sm font-semibold text-slate-300">
                Hinweise zur Auswertung
              </h3>
              <ul className="mt-3 space-y-2 text-xs leading-5 text-slate-500">
                {report.notes.map((note, index) => (
                  <li key={index}>– {note}</li>
                ))}
              </ul>
            </section>
          </>
        )}
      </div>
    </main>
  );
}
