# Chess Fact Engine – Regressionstests

Die Tests verwenden `unittest` aus der Python-Standardbibliothek.

Aus dem Projektverzeichnis ausführen:

    docker compose exec -T backend python -m unittest discover -s tests -v

Aktuell geprüfte Fälle:

- Fehlende Engine-Antwort
- Ungültige FEN- und UCI-Eingaben
- Illegaler Zug
- Direktes Schach
- Aufgedecktes Schach
- Materialschlag-Kandidat
- Gabel-Kandidat mit zwei wertvollen Zielen
- Einzelnes angegriffenes Ziel ohne falsche Gabel
- Neu entstandene absolute Fesselung
- Ruhiger Zug ohne falschen taktischen Hinweis

Diese Tests prüfen einzelne Stellungen. Sie ersetzen noch nicht
den geplanten Referenzdatensatz mit mindestens 30–50 vollständigen
Partien und manuell überprüften kritischen Stellungen.
