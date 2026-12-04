#!/usr/bin/env python3
"""Make private, compact text digests of local agent sessions."""

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import date
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile


SECRET_FIELD = re.compile(
    r'''(?:(?<![a-z0-9])(?:password|passwort|passwd|(?:access|refresh|auth|id)?[_-]?token|'''
    r'''(?:client[_-]?)?secret|(?:api|private|secret(?:[_-]?access)?)[_-]?key)|密码|口令)'''
    r'''(["']?)\s*[:=：是为]\s*''', re.I)
JSON_VALUE = json.JSONDecoder()
JSON_STRING = re.compile(r'(?<!\\)"[^"\\\r\n]*(?:\\.[^"\\\r\n]*)*"')
JSON_FIELD = re.compile(JSON_STRING.pattern + r'(?=\s*:)')
ESCAPED_QUOTE = re.compile(r'\\+"')
PLAIN_VALUE = re.compile(r"""'(?:\\.|[^'\\\n])*(?:'|$)|[^\s,;}"'\]]+""", re.M)

# A quoted path can contain spaces. For unquoted prose, stop at the next
# whitespace or punctuation delimiter. Accept shell-escaped spaces as well.
HOME_ROOT = r'(?:/(?:Users|home|root)/|~/|[A-Za-z]:[\\/]+Users[\\/]+)'
HOME_PREFIX = re.compile(HOME_ROOT, re.I)
HOME_PATH = re.compile(
    r'(?P<quote>["\'])' + HOME_ROOT + r'[^\r\n]*?(?P=quote)|'
    + HOME_ROOT + r"""(?:\\ |[^\s"'<>|,;()\[\]{}])+""", re.I)
EMAIL = re.compile(
    r"(?<![\w.!#$%&'*+/=?^_`{|}~-])[\w.!#$%&'*+/=?^_`{|}~-]{1,64}@"
    r"(?:[\w-]{1,63}\.)+[^\W\d_][\w-]{0,62}", re.I)

REDACTIONS = [
    (re.compile(r'(?<![A-Za-z0-9_])(?:sk-[A-Za-z0-9_-]{8,}|gh[pousr]_[A-Za-z0-9]{20,}|'
                r'github_pat_[A-Za-z0-9_]{20,}|AIza[0-9A-Za-z_-]{20,}|'
                r'(?:AKIA|ASIA)[A-Z0-9]{16}\b|xox[baprs]-[A-Za-z0-9-]{10,})'), '[KEY]'),
    (re.compile(r'(?<![A-Za-z0-9_])eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+'), '[JWT]'),
    (re.compile(r'''(?i)(\bauthorization["']?[ \t]*[:=][ \t]*["']?(?:bearer|basic)[ \t]+)'''
                r'[A-Za-z0-9._~+/=-]+'), r'\1[REDACTED]'),
    (re.compile(r'(?i)(验证码|verification[ \t]+code)([ \t]*(?:[:：=]|是|为|is)?[ \t]*)'
                r'\d{4,8}(?!\d)'), r'\1\2[CODE]'),
    (re.compile(r'(?i)\b\d{6}\b(?=.{0,12}(?:验证码|(?a:\bcode\b)))'), '[CODE]'),
    (re.compile(r'[A-Za-z0-9+/]{200,}={0,2}'), '[BLOB]'),
]
CODEX_SKIP = (
    '<environment_context', '<user_instructions', '<turn_aborted', '<system', '# AGENTS.md',
    '<permissions', '<skill', '<collaboration_mode', '<user_shell_command', '<subagent_notification',
)
CLAUDE_SKIP = (
    '<system-reminder', '<command-name', '<local-command', 'This session is being continued',
    '<task-notification', 'Caveat:', '[Request interrupted', '<user-prompt-submit-hook',
    '<bash-', '<side-sessions-event', '<ci-monitor-event',
)


def redact_assignments(text):
    pieces = []
    end = 0
    for match in SECRET_FIELD.finditer(text):
        start = match.end()
        if start < end or start == len(text):
            continue
        if text.startswith('[REDACTED]', start):
            continue
        quoted = match[1] == '"' or text[start] == '"'
        replacement = '"[REDACTED]"' if quoted else '[REDACTED]'
        if text.startswith(r'\"', start):
            # One escape layer uses one backslash for a delimiter and three
            # for a quote inside the value. Each literal backslash adds four.
            value_end = next((token.end() for token in ESCAPED_QUOTE.finditer(text, start + 2)
                              if (len(token[0]) - 1) % 4 == 1), len(text))
            replacement = r'\"[REDACTED]\"'
        elif text[start] in '"[{':
            try:
                _, value_end = JSON_VALUE.raw_decode(text, start)
            except (ValueError, RecursionError):
                # An incomplete quoted or structured value can still contain a secret.
                value_end = text.find('\n', start)
                if value_end == -1:
                    value_end = len(text)
        else:
            value = PLAIN_VALUE.match(text, start)
            if not value:
                continue
            value_end = value.end()
        pieces.append(text[end:start])
        pieces.append(replacement)
        end = value_end
    if not pieces:
        return text
    pieces.append(text[end:])
    return ''.join(pieces)


def decode_sensitive_field(match):
    raw = match[0]
    if r'\u' in raw:
        try:
            name = JSON_VALUE.decode(raw)
        except ValueError:
            return raw
        if SECRET_FIELD.search(name + ':') or name.lower() == 'authorization':
            return json.dumps(name, ensure_ascii=False)
    return raw


def redact_plain(text):
    if r'\u' in text:
        text = JSON_FIELD.sub(decode_sensitive_field, text)
    text = redact_assignments(text)
    text = HOME_PATH.sub(lambda m: (m['quote'] or '') + '[HOME]' + (m['quote'] or ''), text)
    if '@' in text:
        text = EMAIL.sub('[EMAIL]', text)
    for pattern, replacement in REDACTIONS:
        text = pattern.sub(replacement, text)
    return text


def redact(text):
    # Tool arguments can themselves be serialized JSON inside a JSON string.
    # Decode one string layer so escaped field delimiters can be recognized.
    if '\\' in text:
        def mask_string(match):
            raw = match[0]
            if '\\' not in raw:
                return raw
            try:
                decoded = JSON_VALUE.decode(raw)
            except ValueError:
                return raw
            masked = '[HOME]' if HOME_PREFIX.match(decoded) else redact_plain(decoded)
            return json.dumps(masked, ensure_ascii=False) if masked != decoded else raw

        text = JSON_STRING.sub(mask_string, text)
    return redact_plain(text)


def redact_path(path):
    return '[HOME]' if HOME_PREFIX.match(path) else redact(path)


def excerpt(text, limit):
    text = re.sub(r'\n{3,}', '\n\n', redact(text).strip())
    if len(text) <= limit:
        return text
    return text[:int(limit * 0.7)] + '\n…[omitted]…\n' + text[-int(limit * 0.25):]


@contextmanager
def open_session(path):
    if path.suffix != '.zst':
        with path.open('rb') as stream:
            yield stream
        return
    decoder = shutil.which('zstdcat')
    if not decoder:
        raise OSError('zstdcat is needed for .jsonl.zst input. Put it on PATH.')
    with subprocess.Popen([decoder, '--no-pass-through', str(path)],
                          stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as process:
        with process.stdout as stream:
            yield stream
        if process.wait():
            raise OSError('zstdcat could not decode this file')


def records(path, limit):
    with open_session(path) as stream:
        while raw := stream.readline(limit + 1):
            if len(raw) > limit:
                while raw and not raw.endswith(b'\n'):
                    raw = stream.readline(limit + 1)
                continue
            try:
                item = json.loads(raw)
            except (ValueError, RecursionError):
                continue
            if isinstance(item, dict):
                yield item


def as_text(value):
    return value if isinstance(value, str) else ''


def blocks(content):
    if isinstance(content, list):
        return [block for block in content if isinstance(block, dict)]
    return []


def session_day(timestamp):
    match = re.match(r'([0-9]{4}-[0-9]{2}-[0-9]{2})(?=$|T| )', as_text(timestamp))
    if match:
        try:
            return date.fromisoformat(match[1]).isoformat()
        except ValueError:
            pass
    return 'unknown'


@dataclass
class Session:
    day: str = 'unknown'
    title: str = ''
    session_id: str = ''
    cwd: str = ''
    source_file: str = ''
    subagent: bool = False
    prompts: list = field(default_factory=list)
    replies: dict = field(default_factory=dict)
    files: Counter = field(default_factory=Counter)
    calls: int = 0

    def reply(self, text):
        if self.prompts and text.strip():
            self.replies[len(self.prompts) - 1] = text

    def written(self, path):
        if isinstance(path, str) and path.strip():
            self.files[redact_path(path.strip())[:160]] += 1


def codex_session(path, names):
    result = Session()
    stamp = re.search(r'rollout-(\d{4}-\d{2}-\d{2})T', path.name)
    if stamp:
        result.day = session_day(stamp[1])
    meta = {}
    for item in records(path, 3_000_000):
        payload = item.get('payload')
        if not isinstance(payload, dict):
            continue
        if item.get('type') == 'session_meta' and not meta:
            meta = payload
            if result.day == 'unknown':
                result.day = session_day(meta.get('timestamp') or item.get('timestamp'))
        if item.get('type') != 'response_item':
            continue
        kind = payload.get('type')
        if kind == 'message':
            content = payload.get('content')
            texts = [content] if isinstance(content, str) else [
                as_text(b.get('text') or b.get('input_text') or b.get('output_text')) for b in blocks(content)
            ]
            if payload.get('role') == 'user':
                prompt = '\n'.join(s for s in texts if s.strip() and not s.lstrip().startswith(CODEX_SKIP))
                if prompt:
                    result.prompts.append(prompt)
            elif payload.get('role') == 'assistant':
                result.reply('\n'.join(texts))
        elif kind in ('function_call', 'custom_tool_call'):
            result.calls += 1
            name = as_text(payload.get('name')).rsplit('.', 1)[-1]
            if name and name != 'apply_patch':
                continue
            patch = payload.get('arguments') or payload.get('input')
            if isinstance(patch, str) and patch.lstrip().startswith(('{', '"')):
                try:
                    patch = json.loads(patch)
                except (ValueError, RecursionError):
                    continue
            if isinstance(patch, dict):
                patch = patch.get('patch') or patch.get('input')
            for match in re.finditer(r'^\*\*\* (?:Add|Update) File: ([^\r\n]+)', as_text(patch), re.M):
                result.written(match[1])
    source = meta.get('source')
    result.subagent = isinstance(source, dict) and 'subagent' in source
    result.cwd = as_text(meta.get('cwd'))
    uuid = re.search(r'([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})\.jsonl', path.name)
    result.session_id = uuid[1] if uuid else as_text(meta.get('id') or meta.get('session_id'))
    result.title = names.get(result.session_id, '')
    return result


def claude_session(path, root):
    relative = path.relative_to(root)
    if len(relative.parts) > 1 and re.match(r'^(?:-|[a-z]--?)(?:Users|home)-', relative.parts[0], re.I):
        relative = Path('[PROJECT]', *relative.parts[1:])
    result = Session(session_id=path.name, source_file=str(relative))
    for item in records(path, 4_000_000):
        if item.get('isSidechain'):
            continue
        kind = item.get('type')
        if kind == 'summary' and not result.title:
            result.title = as_text(item.get('summary'))
        elif kind in ('ai-title', 'custom-title'):
            title = item.get('title') or item.get('aiTitle') or item.get('customTitle')
            result.title = as_text(title) or result.title
        result.cwd = result.cwd or as_text(item.get('cwd'))
        if result.day == 'unknown':
            result.day = session_day(item.get('timestamp'))
        message = item.get('message')
        if not isinstance(message, dict):
            continue
        content = message.get('content')
        parts = blocks(content)
        texts = [content] if isinstance(content, str) else [
            as_text(b.get('text')) for b in parts if b.get('type') == 'text'
        ]
        if kind == 'user' and not item.get('isMeta'):
            cleaned = (re.sub(r'<system-reminder>.*?(?:</system-reminder>|\Z)', '', s, flags=re.S).strip()
                       for s in texts)
            prompt = '\n'.join(s for s in cleaned if s and not s.startswith(CLAUDE_SKIP))
            if prompt:
                result.prompts.append(prompt)
        elif kind == 'assistant':
            result.reply('\n'.join(texts))
            for block in parts:
                if block.get('type') == 'tool_use':
                    result.calls += 1
                    data = block.get('input')
                    if block.get('name') in ('Write', 'Edit', 'NotebookEdit') and isinstance(data, dict):
                        file_path = data.get('file_path')
                        if block['name'] == 'NotebookEdit':
                            file_path = data.get('notebook_path') or file_path
                        result.written(file_path)
    return result


def selected(count, codex):
    if codex:
        return range(count) if count <= 8 else [*range(5), *range(count - 3, count)]
    if count <= 14:
        return range(count)
    middle = range(6, count - 4, max(1, (count - 10) // 6))[:6]
    return [*range(6), *middle, *range(count - 4, count)]


def render(session, tool, size):
    codex = tool == 'codex'
    count = len(session.prompts)
    title = redact(session.title) or '(untitled)'
    lines = [f'\n\n######## THREAD {redact(session.day)} | {title} | id={redact(session.session_id)[:8]}',
             f'cwd: {redact_path(session.cwd) or "(unknown)"}']
    if session.source_file:
        lines.append('file: ' + redact_path(session.source_file))
    lines.append(f'tool_calls: {session.calls} | user_msgs: {count} | size_kb: {size // 1024}')
    if session.files:
        names = [name for name, _ in session.files.most_common(25 if codex else 40)]
        lines.append('files_written: ' + '; '.join(names))
    first, other, reply = (1400, 700, 900) if codex else (1200, 500, 800)
    for i in selected(count, codex):
        lines.append(f'--- USER[{i + 1}/{count}]:\n' + excerpt(session.prompts[i], first if i == 0 else other))
        if i in session.replies and (i == 0 or i >= count - 2):
            lines.append(f'--- {tool.upper()} final[{i + 1}]:\n' + excerpt(session.replies[i], reply))
    return '\n'.join(lines)


def discover(tool, src):
    codex = tool == 'codex'
    standard = src is None
    if standard:
        config, default = ('CODEX_HOME', '.codex') if codex else ('CLAUDE_CONFIG_DIR', '.claude')
        src = Path(os.environ.get(config) or Path.home() / default)
    src = src.expanduser().resolve()
    mode = src.stat().st_mode
    if stat.S_ISREG(mode):
        if not (src.name.endswith('.jsonl') or (codex and src.name.endswith('.jsonl.zst'))):
            raise ValueError(f'Unsupported input file: {src.name}')
        return [src], src.parent, {}, []
    if not stat.S_ISDIR(mode):
        raise ValueError(f'Source must be a regular file or directory: {src}')

    names = {}
    errors = []

    def file_mode(path, optional=False):
        try:
            return path.stat().st_mode
        except FileNotFoundError as err:
            if not optional:
                errors.append(err)
        except OSError as err:
            errors.append(err)
        return 0

    if codex:
        roots = [p for p in (src / 'sessions', src / 'archived_sessions')
                 if stat.S_ISDIR(file_mode(p, optional=True))]
        index = src / 'session_index.jsonl'
        if roots and stat.S_ISREG(file_mode(index, optional=True)):
            try:
                for row in records(index, 3_000_000):
                    if isinstance(row.get('id'), str):
                        names[row['id']] = as_text(row.get('thread_name'))
            except OSError as err:
                errors.append(err)
        if not roots and not standard:
            roots = [src]
    else:
        if stat.S_ISDIR(file_mode(src / 'projects', optional=True)):
            src = src / 'projects'
            roots = [src]
        else:
            roots = [] if standard else [src]

    paths = []
    suffixes = ('.jsonl', '.jsonl.zst') if codex else ('.jsonl',)
    for root in roots:
        for folder, subdirs, files in os.walk(root, onerror=errors.append, followlinks=not codex):
            folder = Path(folder)
            if not codex:
                if folder.name == 'subagents':
                    subdirs.clear()
                    continue
                subdirs[:] = [name for name in subdirs if name != 'subagents'] if folder == root else []
            for name in files:
                if name.endswith(suffixes) and not (codex and name == 'session_index.jsonl'):
                    path = folder / name
                    if stat.S_ISREG(file_mode(path)):
                        paths.append(path)
    return sorted(paths, key=lambda p: (p.name, p)), src, names, errors


def header(options, group, first_day, last_day, number):
    label = 'Codex' if options.tool == 'codex' else 'Claude Code'
    if options.tool == 'codex':
        period = group
    else:
        separator = ' bis ' if options.lang == 'de' else ' to '
        period = first_day + separator + last_day
    if options.lang == 'de':
        return f'# {label} Sitzungsübersicht | {period} | Teil {number} (privat, nicht hochladen)\n'
    return f'# {label} session digest | {period} | Part {number} (private, do not upload)\n'


def save_part(path, heading, bodies):
    # Replace complete parts atomically. Temporary files are owner-readable only.
    stream = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    temp = Path(stream.name)
    try:
        with stream:
            stream.write(heading.encode('utf-8'))
            stream.writelines(bodies)
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    print(f'{path.name}: {len(bodies)} session(s)')


def write_parts(options, group, items):
    bodies = []
    size = 0
    number = 1
    for day, text in items:
        body = text.encode('utf-8', errors='replace')
        if not bodies:
            first = day
        heading = header(options, group, first, day, number)
        if bodies and len(heading.encode('utf-8')) + size + len(body) > options.part_size:
            save_part(options.out / f'{group}_part{number:02d}.md', previous_heading, bodies)
            number += 1
            bodies = []
            size = 0
            first = day
            heading = header(options, group, first, day, number)
        bodies.append(body)
        size += len(body)
        previous_heading = heading
    if bodies:
        save_part(options.out / f'{group}_part{number:02d}.md', previous_heading, bodies)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tool', choices=['codex', 'claude'], required=True)
    parser.add_argument('--src', type=Path, help='session file or directory (default: standard tool folders)')
    parser.add_argument('--out', type=Path, required=True, help='directory for private Markdown parts')
    parser.add_argument('--part-size', type=int, default=230_000, help='target size in UTF-8 bytes (default: 230000)')
    parser.add_argument('--lang', choices=['en', 'de'], default='en', help='part header language (default: en)')
    options = parser.parse_args(argv)
    if options.part_size <= 0:
        parser.error('--part-size must be a positive number of bytes')
    try:
        options.out = options.out.expanduser()
        paths, root, names, discovery_errors = discover(options.tool, options.src)
        for err in discovery_errors:
            print(f'Error: {redact(str(err))}', file=sys.stderr)
        groups = defaultdict(list)
        skipped = 0
        errors = len(discovery_errors)
        for path in paths:
            try:
                if options.tool == 'codex':
                    session = codex_session(path, names)
                    group = session.day[:7]
                else:
                    session = claude_session(path, root)
                    group = 'claude'
                if session.subagent and session.prompts:
                    skipped += 1
                elif session.prompts:
                    groups[group].append((session.day, render(session, options.tool, path.stat().st_size)))
            except OSError as err:
                print(f'{redact(path.name)}: {redact(str(err))}', file=sys.stderr)
                errors += 1
        options.out.mkdir(mode=0o700, parents=True, exist_ok=True)
        for group, items in sorted(groups.items()):
            if options.tool == 'claude':
                items.sort()
            write_parts(options, group, items)
        total = sum(len(items) for items in groups.values())
        print(f'Files scanned: {len(paths)} | sessions included: {total} | subagents skipped: {skipped} | errors: {errors}')
        return int(bool(errors))
    except (OSError, RuntimeError, ValueError) as err:
        print(f'Error: {redact(str(err))}', file=sys.stderr)
        return 1


if __name__ == '__main__':
    sys.exit(main())
