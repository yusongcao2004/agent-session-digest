# Agent session digest

English · [简体中文](README.zh-CN.md) · [Deutsch](README.de.md)

I use this script to turn local Codex and Claude Code sessions into private Markdown digests. Each entry contains selected prompts, reply excerpts, a tool call count and paths mentioned in edit requests. A listed path can come from an edit that failed.

## Try it on sample data

I run these commands from the repository root. They create two synthetic sessions and write the digests under `private-digests`. I tested the script with Python 3.9 and 3.14. Plain JSONL needs only the Python standard library.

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

I find the resulting files at `private-digests/codex/2000-01_part01.md` and `private-digests/claude/claude_part01.md`.

## Read local sessions

I use `--src` to select a file, a session directory or a copy of the tool's configuration directory. Omitting it selects the tool's usual directories.

- For Codex, the defaults are `~/.codex/sessions` and `~/.codex/archived_sessions`. The script reads both recursively. I point `--src` at their parent to include titles from `session_index.jsonl`. A single session file or a copied session directory also works on its own. For compressed `.jsonl.zst` inputs I need `zstdcat` on my `PATH` with support for `--no-pass-through`. I tested Zstandard 1.5.7.
- For Claude Code, the default is `~/.claude/projects`. The script reads JSONL files directly under the selected directory and in its immediate project subdirectories.
- I can change the default configuration directories with `CODEX_HOME` and `CLAUDE_CONFIG_DIR`.

I give each run a fresh directory with `--out`. Reusing a directory replaces matching parts and leaves older extra parts in place. Codex groups sessions by month. Claude Code sorts them by day. The default `--part-size` is 230000 UTF-8 bytes including the header. Each session stays together, so one large entry can exceed the target. I use `--lang en` or `--lang de` for the part header. The excerpts keep their original language.

## What I check before sharing a digest

I keep the output private and review it before sharing. The script masks recognized keys, credential fields, common email addresses and home paths. Digests retain session labels, excerpts and some file names. Personal details and unfamiliar credentials can still appear there.

The script samples prompts from long sessions and skips system wrappers, tool results, Codex subagent sessions and Claude sidechain records. For the first and last two prompts, it includes an excerpt from the last assistant message containing text, when available. Malformed JSON and individual lines over 3,000,000 bytes for Codex or 4,000,000 bytes for Claude are skipped. An unreadable directory, an unreadable title index, a failed session read or a decompression error gives a nonzero exit status. A digest can still contain the sessions read successfully. An empty input directory produces no parts.

## Run the tests

```sh
python3 -B -m unittest discover -s tests -v
```

The tests use synthetic sessions in temporary directories. The compression round trip uses `zstd` and `zstdcat` when both are available.
