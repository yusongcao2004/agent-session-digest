# Agent session digest

[English](README.md) · [简体中文](README.zh-CN.md) · Deutsch

Ich nutze dieses Skript, um lokale Codex- und Claude-Code-Sessions in private Markdown-Digests umzuwandeln. Jeder Eintrag enthält ausgewählte Prompts, Auszüge aus Antworten, die Anzahl der Tool-Aufrufe und Pfade, die in Bearbeitungsanfragen genannt werden. Ein aufgeführter Pfad kann auch von einer fehlgeschlagenen Bearbeitung stammen.

## Mit Beispieldaten ausprobieren

Ich führe diese Befehle im Wurzelverzeichnis des Repositorys aus. Sie legen zwei synthetische Sessions an und schreiben die Digests nach `private-digests`. Ich habe das Skript mit Python 3.9 und 3.14 getestet. Für reines JSONL reicht die Standardbibliothek von Python.

```sh
mkdir -p "private-digests/sample input"
printf '%s\n' '{"type":"response_item","payload":{"type":"message","role":"user","content":"Sample prompt"}}' > "private-digests/sample input/rollout-2000-01-02T00-00-00-demo.jsonl"
printf '%s\n' '{"type":"user","message":{"content":"Sample prompt"}}' > "private-digests/sample input/demo.jsonl"

python3 agent_session_digest.py --tool codex \
  --src "private-digests/sample input/rollout-2000-01-02T00-00-00-demo.jsonl" \
  --out private-digests/codex
python3 agent_session_digest.py --tool claude \
  --src "private-digests/sample input/demo.jsonl" \
  --out private-digests/claude --part-size 100000 --lang de
```

Die erzeugten Dateien finde ich unter `private-digests/codex/2000-01_part01.md` und `private-digests/claude/claude_part01.md`.

## Lokale Sessions einlesen

Mit `--src` wähle ich eine Datei, ein Session-Verzeichnis oder eine Kopie des Konfigurationsverzeichnisses des Tools. Ohne diese Option werden die üblichen Verzeichnisse des Tools verwendet.

- Für Codex sind die Standardverzeichnisse `~/.codex/sessions` und `~/.codex/archived_sessions`. Das Skript liest beide rekursiv. Ich lasse `--src` auf ihr übergeordnetes Verzeichnis zeigen, um die Titel aus `session_index.jsonl` mitzunehmen. Eine einzelne Session-Datei oder ein kopiertes Session-Verzeichnis funktioniert auch für sich allein. Für komprimierte `.jsonl.zst`-Eingaben brauche ich `zstdcat` im `PATH` mit Unterstützung für `--no-pass-through`. Getestet habe ich Zstandard 1.5.7.
- Für Claude Code ist das Standardverzeichnis `~/.claude/projects`. Das Skript liest JSONL-Dateien direkt im gewählten Verzeichnis und in dessen unmittelbaren Projekt-Unterverzeichnissen.
- Die Standard-Konfigurationsverzeichnisse kann ich mit `CODEX_HOME` und `CLAUDE_CONFIG_DIR` ändern.

Für jeden Lauf gebe ich mit `--out` ein frisches Verzeichnis an. Wird ein Verzeichnis wiederverwendet, werden gleichnamige Teile ersetzt und ältere zusätzliche Teile bleiben liegen. Codex gruppiert Sessions nach Monat. Claude Code sortiert sie nach Tag. Der Standardwert für `--part-size` ist 230000 UTF-8-Bytes einschließlich Header. Jede Session bleibt zusammen, daher kann ein einzelner großer Eintrag die Zielgröße überschreiten. Mit `--lang en` oder `--lang de` lege ich die Sprache des Teil-Headers fest. Die Auszüge behalten ihre Originalsprache.

## Was ich prüfe, bevor ich einen Digest teile

Ich halte die Ausgabe privat und sehe sie vor dem Teilen durch. Das Skript maskiert erkannte Keys, Felder mit Zugangsdaten, gängige E-Mail-Adressen und Home-Pfade. Digests behalten Session-Bezeichnungen, Auszüge und einige Dateinamen. Persönliche Angaben und unbekannte Zugangsdaten können dort trotzdem auftauchen.

Das Skript zieht Stichproben von Prompts aus langen Sessions und überspringt System-Wrapper, Tool-Ergebnisse, Codex-Subagent-Sessions und Claude-Sidechain-Einträge. Für die ersten und letzten zwei Prompts fügt es, sofern vorhanden, einen Auszug aus der letzten Assistant-Nachricht mit Text hinzu. Fehlerhaftes JSON und einzelne Zeilen über 3,000,000 Bytes bei Codex bzw. 4,000,000 Bytes bei Claude werden übersprungen. Ein nicht lesbares Verzeichnis, ein nicht lesbarer Titelindex, ein fehlgeschlagenes Einlesen einer Session oder ein Fehler beim Dekomprimieren führt zu einem Exit-Status ungleich null. Ein Digest kann trotzdem die erfolgreich gelesenen Sessions enthalten. Ein leeres Eingabeverzeichnis erzeugt keine Teile.

## Tests ausführen

```sh
python3 -B -m unittest discover -s tests -v
```

Die Tests verwenden synthetische Sessions in temporären Verzeichnissen. Der Kompressions-Roundtrip nutzt `zstd` und `zstdcat`, wenn beide verfügbar sind.
