"""Bounded, read-only search of a serving tree without browser dependencies."""

import base64
import codecs
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timezone
import fnmatch
from functools import lru_cache
import heapq
from itertools import islice
import json
import os
from pathlib import Path, PurePosixPath
import re
import selectors
import shutil
import stat
import subprocess
import tempfile
import time
from urllib.parse import quote


RESULT_LIMIT = 200
SCAN_SECONDS = 3
UPDATED_SECONDS = 30
UPDATED_FILENAME = r'\.(html|md)$'
ROOT_IGNORE = Path(__file__).with_name('docserve.ignore')
PREVIEW_BYTES = 65536
FILE_BYTES = 2 * 1024 * 1024


class FinderError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class ScanTimeout(Exception):
    pass


@dataclass(frozen=True)
class TreeEntry:
    """A relative path with metadata from scandir or an absolute filename."""

    path: str
    directory: bool
    source: os.DirEntry | str

    def stat(self):
        if isinstance(self.source, str):
            return os.stat(self.source, follow_symlinks=False)
        return self.source.stat(follow_symlinks=False)


@lru_cache(maxsize=8192)
def segment_matcher(pattern):
    # Git uses backslashes to quote literal characters within a pattern.
    translated, index = [], 0
    while index < len(pattern):
        char = pattern[index]
        if char == '\\' and index + 1 < len(pattern):
            index += 1
            literal = pattern[index]
            translated.append({'*': '[*]', '?': '[?]', '[': '[[]'}.get(literal, literal))
        else:
            translated.append(char)
        index += 1
    return re.compile(fnmatch.translate(''.join(translated))).match


def path_url(path, directory=False):
    return '/' + quote(path, safe='/', errors='surrogatepass') + ('/' if directory and path else '')


@lru_cache(maxsize=8192)
def path_matcher(pattern):
    """Compile segments once and match ** with bounded directory-position sets."""
    matchers = tuple(None if segment == '**' else segment_matcher(segment)
                     for segment in pattern.split('/'))

    def matches(value):
        parts = value.split('/')
        positions = {0}
        for number, matcher in enumerate(matchers):
            if not positions:
                return False
            if matcher is None:
                minimum = min(positions) + (1 if number == len(matchers) - 1 and number else 0)
                positions = set(range(minimum, len(parts) + 1))
            else:
                positions = {index + 1 for index in positions if index < len(parts) and matcher(parts[index])}
        return len(parts) in positions

    return matches


class IgnoreRules:
    sources = ('.gitignore', '.ignore', '.rgignore')
    read_limit = PREVIEW_BYTES

    def __init__(self, rules=()):
        self.rules = list(rules)

    def beneath(self, directory, relative):
        rules = list(self.rules)
        # Later sources take precedence, as in ripgrep.
        for priority, name in enumerate(self.sources):
            try:
                with open(os.path.join(directory, name), encoding='utf-8', errors='surrogateescape') as stream:
                    lines = stream.read(self.read_limit).splitlines()
            except OSError:
                continue
            for line in lines:
                # Preserve a final space when an odd number of backslashes quotes it.
                while line.endswith(' '):
                    preceding = len(line[:-1]) - len(line[:-1].rstrip('\\'))
                    if preceding % 2:
                        break
                    line = line[:-1]
                if not line or line.startswith('#'):
                    continue
                negate = line.startswith('!')
                if negate:
                    line = line[1:]
                directory_only = line.endswith('/')
                line = line.removesuffix('/')
                anchored = line.startswith('/') or '/' in line
                line = line.removeprefix('/')
                if line:
                    matcher = self.matcher(line, anchored)
                    rules.append((priority, relative, matcher, anchored, directory_only, negate))
        rules.sort(key=lambda rule: rule[0])
        return type(self)(rules)

    def matcher(self, pattern, anchored):
        return path_matcher(pattern) if anchored else segment_matcher(pattern)

    def excludes(self, relative, directory):
        basename = relative.rsplit('/', 1)[-1]
        for _, base, matcher, anchored, directory_only, negate in reversed(self.rules):
            if directory_only and not directory:
                continue
            local = relative[len(base) + 1:] if base and anchored else relative
            if matcher(local if anchored else basename):
                return not negate
        return False


class FindIgnoreRules(IgnoreRules):
    """The recent-docs.sh find fallback's ignore sources and supported globs."""

    sources = ('.gitignore', '.ignore', '.fdignore')
    read_limit = -1

    def matcher(self, pattern, anchored):
        if re.search(r'(?<!\\)(?:\[\[:[a-z]+:\]\]|[{}])', pattern):
            raise FinderError('Extended ignore patterns require fd. Install fd on the server.', 503)
        # Git/fd also accept ^ for a negated bracket class.
        pattern = re.sub(r'(?<!\\)\[\^', '[!', pattern)
        return super().matcher(pattern, anchored)


class FindIgnores:
    def __init__(self, start, deadline):
        self.start = os.fspath(start)
        self.deadline = deadline
        self.contexts = {}

    def allows(self, path):
        directory = os.path.dirname(path)
        pending = []
        while directory not in self.contexts:
            pending.append(directory)
            parent = os.path.dirname(directory)
            if parent == directory:
                self.contexts[directory] = (FindIgnoreRules(), False)
                break
            directory = parent
        for directory in reversed(pending):
            if time.monotonic() >= self.deadline:
                raise ScanTimeout()
            rules, blocked = self.contexts[os.path.dirname(directory)]
            base = directory.lstrip('/')
            blocked = False if directory == self.start else blocked or rules.excludes(base, True)
            self.contexts[directory] = (rules.beneath(directory, base), blocked)
        rules, blocked = self.contexts[os.path.dirname(path)]
        return not blocked and not rules.excludes(path.lstrip('/'), False)


def fuzzy_rank(query, path):
    folded = path.casefold()
    score = len(path) / 100
    for token in query.casefold().split():
        positions = []
        start = 0
        for char in token:
            found = folded.find(char, start)
            if found < 0:
                return None
            positions.append(found)
            start = found + 1
        score += positions[0] + (positions[-1] - positions[0] + 1 - len(token)) * 2
        if token in folded.rsplit('/', 1)[-1]:
            score -= 30
        if folded.rsplit('/', 1)[-1].startswith(token):
            score -= 20
    return score


def fuzzy_pattern(query):
    """Reduce fd output without losing Python's Unicode casefold matches."""
    token = max(query.casefold().split(), key=len, default='')
    if not token:
        return '.'
    pattern = '.*'.join(re.escape(char).replace('\x00', r'\x00') for char in token)
    # fd's case-insensitive regex does not expand characters such as ß to ss.
    # Keep non-ASCII paths as candidates and verify all tokens with fuzzy_rank.
    return '(?s)(?:' + pattern + r'|[^\x00-\x7f])'


def text_window(text, column=0, limit=4000):
    """Keep a selected UTF-8 byte column visible when shortening a long line."""
    position = len(text.encode('utf-8')[:max(0, column)].decode('utf-8', errors='ignore'))
    start = max(0, position - limit // 4) if len(text) > limit else 0
    return text[start:start + limit], len(text[:start].encode('utf-8'))


def _root_ignore_paths():
    """Return top-level ./dir paths from docserve.ignore for find pruning."""
    try:
        lines = ROOT_IGNORE.read_text(encoding='utf-8').splitlines()
    except OSError:
        return ()
    paths = []
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        name = line.strip('/')
        if name and '/' not in name:
            paths.append('./' + name)
    return tuple(paths)


def _only_benign_find_errors(detail):
    """Return True when find exited 1 only from vanished or unreadable paths."""
    lines = [line.strip() for line in detail.splitlines() if line.strip()]
    if not lines:
        return False
    benign = ('Permission denied', 'No such file or directory', 'Not a directory')
    return all(any(reason in line for reason in benign) for line in lines)


class Finder:
    def __init__(self, root):
        self.root = Path(root).resolve()

    def target(self, path):
        resolved = path.resolve()
        if not resolved.is_relative_to(self.root) or '.git' in resolved.relative_to(self.root).parts:
            raise FinderError('Path must stay inside the serving root and outside Git internals.')
        return resolved

    def resolve(self, value, directory=False):
        relative = PurePosixPath(value.lstrip('/'))
        if '..' in relative.parts or '.git' in relative.parts or '\x00' in value:
            raise FinderError('Path must stay inside the serving root.')
        path = self.root.joinpath(*relative.parts)
        try:
            self.target(path)
            parents = relative.parts if directory else relative.parts[:-1]
            ancestor = self.root
            for part in parents:
                ancestor /= part
                if ancestor.is_symlink():
                    raise FinderError('Search does not follow symlinked directories.')
            if not (path.is_dir() if directory else path.is_file()):
                raise FinderError('Search path was not found.', 404)
        except (OSError, RuntimeError) as error:
            raise FinderError('Search path is unavailable.', 404) from error
        return path

    def entries(self, scope, include, mode, deadline, query=''):
        """Stream candidates from fd without limiting the number of scanned entries."""
        start = self.resolve(scope, directory=True)
        executable = shutil.which('fd') or shutil.which('fdfind')
        if not executable:
            raise FinderError('File and directory search requires fd (or fdfind). Install fd on the server.', 503)
        if not os.access(start, os.R_OK | os.X_OK):
            raise FinderError('Search directory is unreadable.', 403)
        relative = start.relative_to(self.root).as_posix()
        directory = mode == 'directories'
        command = [executable, '--no-require-git', '--type', 'd' if directory else 'f',
                   '--exclude', '.git', '--exclude', '/__serve_html__', '--print0', '--color', 'never']
        if not directory:
            command.extend(['--type', 'l'])
        if include:
            command.extend(['--hidden', '--no-ignore'])
        if start == Path('/'):
            command.extend(['--ignore-file', os.fspath(ROOT_IGNORE)])
        pattern = fuzzy_pattern(query) if mode != 'contents' else '.'
        command.extend(['--full-path', '--ignore-case', '--', pattern,
                        './' + relative if relative != '.' else '.'])
        with closing(self.scan_paths(command, deadline, 'File scanner')) as paths:
            for path in paths:
                source = self.root / path
                try:
                    if source.is_symlink():
                        target = self.target(source)
                        if not target.is_file():
                            continue
                except (OSError, RuntimeError, FinderError):
                    continue
                yield TreeEntry(path, directory, os.fspath(source))

    def search(self, mode='files', q='', scope='/', include=False, regex=False,
               filename=None, exclude_filename='', limit=RESULT_LIMIT, timeout=UPDATED_SECONDS):
        if mode not in ('files', 'directories', 'contents', 'updated'):
            raise FinderError('Unknown search mode.')
        if filename is None:
            filename = UPDATED_FILENAME if mode == 'updated' else ''
        if len(q) > 500:
            raise FinderError('Search queries must contain at most 500 characters.')
        if len(filename) > 500 or len(exclude_filename) > 500:
            raise FinderError('Filename filters must contain at most 500 characters.')
        if mode == 'updated':
            return self.updated(q, scope, include, filename, exclude_filename, limit, timeout)
        if mode == 'contents' and not q:
            return self.contents([], q, regex, False, filename, exclude_filename)
        deadline = time.monotonic() + timeout
        count = 0

        def matching(entries):
            nonlocal count
            for entry in entries:
                rank = fuzzy_rank(q, entry.path)
                if rank is not None:
                    count += 1
                    yield rank, entry.path, entry.directory

        try:
            with closing(self.entries(scope, include, mode, deadline, q)) as entries:
                if mode == 'contents':
                    candidates = list(entries)
                else:
                    matches = heapq.nsmallest(RESULT_LIMIT, matching(entries))
        except ScanTimeout:
            return {'results': [], 'truncated': True, 'scan_complete': False,
                    'message': f'Scan exceeded the {timeout:g}-second limit. Search a narrower directory.'}
        if mode == 'contents':
            return self.contents(candidates, q, regex, False, filename, exclude_filename)
        return {'results': [{'path': path, 'kind': 'directory' if directory else 'file',
                             'url': path_url(path, directory)}
                            for _, path, directory in matches],
                'truncated': count > RESULT_LIMIT, 'scan_complete': True}

    def updated_entries(self, scope, include, filename, deadline):
        """Let fd scan with recent-docs.sh rules; use find when fd is unavailable."""
        start = self.resolve(scope, directory=True)
        try:
            with os.scandir(start):
                pass
        except OSError as error:
            raise FinderError('Search directory is unreadable.', 403) from error
        relative = start.relative_to(self.root).as_posix()
        search_path = './' + relative if relative != '.' else '.'
        executable = shutil.which('fd') or shutil.which('fdfind')
        ignores = None
        if executable:
            command = [executable, '--no-require-git', '--type', 'f',
                       '--exclude', 'node_modules', '--exclude', '.git',
                       '--print0', '--color', 'never']
            if include:
                command.extend(['--hidden', '--no-ignore'])
            if start == Path('/'):
                command.extend(['--ignore-file', os.fspath(ROOT_IGNORE)])
            if filename == UPDATED_FILENAME:
                command.extend(['--ignore-case', '--extension', 'html', '--extension', 'md'])
            command.extend(['--', '.', search_path])
        else:
            executable = shutil.which('find')
            if not executable:
                raise FinderError('Recently updated requires fd or find. Install fd for faster scans.', 503)
            command = [executable, '-H', search_path, '-mindepth', '1',
                       '(', '-type', 'd', '(', '-name', 'node_modules', '-o', '-name', '.git']
            if not include:
                command.extend(['-o', '-name', '.*'])
            if start == Path('/'):
                for ignored in _root_ignore_paths():
                    command.extend(['-o', '-path', ignored])
            command.extend([')', '-prune', ')', '-o', '(', '-type', 'f'])
            if not include:
                command.extend(['!', '-name', '.*'])
                ignores = FindIgnores(start, deadline)
            if filename == UPDATED_FILENAME:
                command.extend(['(', '-iname', '*.html', '-o', '-iname', '*.md', ')'])
            command.extend(['-print0', ')'])
        with closing(self.scan_paths(command, deadline, 'Recent-file scanner',
                                     ignore_find_errors=(executable.endswith('/find') or os.path.basename(executable) == 'find'))) as paths:
            for path in paths:
                source = os.path.join(self.root, path)
                if ignores is None or ignores.allows(source):
                    yield TreeEntry(path, False, source)

    def scan_paths(self, command, deadline, label, *, ignore_find_errors=False):
        """Read NUL-delimited native scanner output and always reap the child process."""
        if time.monotonic() >= deadline:
            raise ScanTimeout()
        with tempfile.TemporaryFile() as errors:
            try:
                process = subprocess.Popen(command, cwd=self.root, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.PIPE, stderr=errors)
            except OSError as error:
                raise FinderError(f'Could not start the {label.lower()}.', 503) from error
            try:
                pending = b''
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while selector.get_map():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0 or not selector.select(remaining):
                            raise ScanTimeout()
                        chunk = os.read(process.stdout.fileno(), 65536)
                        if not chunk:
                            selector.unregister(process.stdout)
                            continue
                        records = (pending + chunk).split(b'\0')
                        pending = records.pop()
                        for record in records:
                            if time.monotonic() >= deadline:
                                raise ScanTimeout()
                            yield os.fsdecode(record).removeprefix('./').removesuffix('/')
                if pending:
                    raise FinderError(f'{label} returned an incomplete filename.', 503)
                try:
                    code = process.wait(timeout=max(0.001, deadline - time.monotonic()))
                except subprocess.TimeoutExpired as error:
                    raise ScanTimeout() from error
                if code:
                    errors.seek(0)
                    limit = 65536 if ignore_find_errors else 4096
                    detail = errors.read(limit).decode('utf-8', errors='replace').strip()
                    if ignore_find_errors and code == 1 and _only_benign_find_errors(detail):
                        return
                    raise FinderError(f'{label} failed: {detail[:4096] or code}', 503)
            finally:
                if process.poll() is None:
                    process.kill()
                process.wait()
                process.stdout.close()

    def updated(self, query, scope, include, filename, exclude_filename, limit, timeout):
        """Select globally newest files after a complete scan, using bounded result memory."""
        deadline = time.monotonic() + timeout
        custom_filename = '' if filename == UPDATED_FILENAME else filename
        executable = shutil.which('rg') if custom_filename or exclude_filename else None
        if (custom_filename or exclude_filename) and not executable:
            raise FinderError('Filename filtering requires ripgrep (rg). Install rg on the server '
                              'or clear the filename filters.', 503)
        count = 0

        def matching(entries):
            nonlocal count
            while batch := list(islice(entries, 4096)):
                if executable:
                    batch, limited = self.filter_filenames(executable, batch, custom_filename,
                                                           exclude_filename, deadline)
                    if limited:
                        raise ScanTimeout()
                for entry in batch:
                    if time.monotonic() >= deadline:
                        raise ScanTimeout()
                    if query and fuzzy_rank(query, entry.path) is None:
                        continue
                    try:
                        metadata = entry.stat()
                        if not stat.S_ISREG(metadata.st_mode):
                            continue
                    except (OSError, FinderError, RuntimeError):
                        continue
                    count += 1
                    yield metadata.st_mtime_ns, os.fsencode(entry.path), entry.path

        try:
            if executable:
                _, limited = self.filter_filenames(executable, [], custom_filename, exclude_filename, deadline)
                if limited:
                    raise ScanTimeout()
            with closing(self.updated_entries(scope, include, filename, deadline)) as entries:
                matches = heapq.nlargest(limit, matching(entries)) if limit else sorted(matching(entries), reverse=True)
        except ScanTimeout:
            return {'results': [], 'truncated': True, 'scan_complete': False,
                    'message': f'Scan exceeded the {timeout:g}-second limit. Search a narrower directory.'}
        results = []
        for modified_ns, _, path in matches:
            try:
                modified_at = datetime.fromtimestamp(modified_ns / 1_000_000_000, timezone.utc).isoformat()
            except (OverflowError, OSError, ValueError):
                modified_at = None
            results.append({'path': path, 'kind': 'file', 'url': path_url(path), 'modified_at': modified_at})
        return {'results': results, 'truncated': bool(limit and count > limit), 'scan_complete': True}

    def filter_filenames(self, executable, entries, filename, exclude_filename, deadline):
        """Use rg's bounded regex engine on NUL-delimited basenames, including newlines."""
        entries = [entry for entry in entries if not entry.directory]
        for pattern, exclude, label in ((filename, False, 'Include filenames'),
                                        (exclude_filename, True, 'Exclude filenames')):
            if not pattern:
                continue
            command = [executable, '--no-config', '--null-data', '--smart-case',
                       '--encoding', 'none', '--color', 'never', '--no-filename', '--no-line-number']
            if exclude:
                command.append('--invert-match')
            command.extend(['-e', pattern, '--', '-'])
            names = {os.fsencode(entry.path.rsplit('/', 1)[-1]) for entry in entries}
            data = b''.join(name + b'\x00' for name in sorted(names))
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return [], True
            try:
                result = subprocess.run(command, input=data, capture_output=True, timeout=remaining)
            except subprocess.TimeoutExpired:
                return [], True
            except OSError as error:
                raise FinderError('Could not start ripgrep on the server.', 503) from error
            if result.returncode not in (0, 1):
                detail = result.stderr[:4096].decode('utf-8', errors='replace').strip()
                raise FinderError(f'{label}: {detail or "Invalid filename pattern."}')
            matching = set(result.stdout.split(b'\x00'))
            entries = [entry for entry in entries
                       if os.fsencode(entry.path.rsplit('/', 1)[-1]) in matching]
        return entries, False

    def contents(self, entries, query, regex, truncated, filename='', exclude_filename=''):
        executable = shutil.which('rg')
        if not executable:
            raise FinderError('Content search requires ripgrep (rg). Install rg on the server to enable it.', 503)
        deadline = time.monotonic() + SCAN_SECONDS
        entries, limited = self.filter_filenames(executable, entries, filename, exclude_filename, deadline)
        if limited:
            return {'results': [], 'truncated': True}
        if not query:
            return {'results': [], 'truncated': False, 'message': 'Type text to search file contents.'}
        command = [executable, '--no-config', '--json', '--smart-case', '--max-count', '40',
                   '--max-filesize', '2M', '--color', 'never']
        if not regex:
            command.append('--fixed-strings')
        command.extend(['-e', query, '--'])
        paths, oversized = [], False
        for entry in entries:
            path = entry.path
            if not entry.directory:
                try:
                    if (self.root / path).stat().st_size > FILE_BYTES:
                        oversized = True
                        continue
                except OSError:
                    continue
                paths.append('./' + path)
        paths.sort()
        batches, batch, size = [], [], 0
        for path in paths:
            length = len(os.fsencode(path)) + 1
            if batch and (len(batch) >= 128 or size + length > 32768):
                batches.append(batch)
                batch, size = [], 0
            batch.append(path)
            size += length
        if batch:
            batches.append(batch)
        # Validate a regex even when the tree contains no searchable files.
        if not batches:
            batches = [[os.devnull]]
        results, counts = [], {}
        for batch in batches:
            remaining = RESULT_LIMIT - len(results)
            matches, limited = self.rg_batch(command + batch, deadline, remaining)
            results.extend(matches)
            truncated = truncated or limited
            for result in matches:
                counts[result['path']] = counts.get(result['path'], 0) + 1
                if counts[result['path']] >= 40:
                    truncated = True
            if len(results) >= RESULT_LIMIT or time.monotonic() >= deadline:
                truncated = True
                break
        return {'results': results, 'truncated': truncated,
                'message': 'Files larger than 2 MiB were skipped.' if oversized else ''}

    def rg_batch(self, command, deadline, limit):
        """Read rg incrementally so output, execution time, and results remain bounded."""
        results, pending, received, limited = [], b'', 0, False
        with tempfile.TemporaryFile() as errors:
            try:
                process = subprocess.Popen(command, cwd=self.root, stdin=subprocess.DEVNULL,
                                           stdout=subprocess.PIPE, stderr=errors)
            except OSError as error:
                raise FinderError('Could not start ripgrep on the server.', 503) from error
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    while selector.get_map():
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            limited = True
                            break
                        events = selector.select(remaining)
                        if not events:
                            limited = True
                            break
                        chunk = os.read(process.stdout.fileno(), 65536)
                        if not chunk:
                            selector.unregister(process.stdout)
                            continue
                        received += len(chunk)
                        if received > 4 * FILE_BYTES:
                            limited = True
                            break
                        pending += chunk
                        while b'\n' in pending:
                            record, pending = pending.split(b'\n', 1)
                            event = json.loads(record)
                            if event.get('type') != 'match':
                                continue
                            data = event['data']
                            path = data['path'].get('text')
                            if path is None and 'bytes' in data['path']:
                                path = os.fsdecode(base64.b64decode(data['path']['bytes']))
                            text = data['lines'].get('text')
                            if path is None or text is None:
                                limited = True
                                continue
                            path = path.removeprefix('./')
                            try:
                                self.resolve(path)
                            except FinderError:
                                limited = True
                                continue
                            snippet, offset = text_window(text.rstrip('\r\n'), data['submatches'][0]['start'], 500)
                            results.append({'path': path, 'kind': 'file', 'url': path_url(path),
                                            'line': data['line_number'], 'text': ('…' if offset else '') + snippet,
                                            'matches': [{'start': m['start'], 'end': m['end']}
                                                        for m in data['submatches'][:100]]})
                            if len(results) >= limit:
                                limited = True
                                break
                        if len(results) >= limit:
                            break
                if limited:
                    process.kill()
                try:
                    code = process.wait(timeout=max(0.01, deadline - time.monotonic()))
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    limited, code = True, 0
                if code not in (0, 1) and not limited:
                    errors.seek(0)
                    detail = errors.read(4096).decode('utf-8', errors='replace').strip()
                    raise FinderError(detail or 'ripgrep could not complete the search.')
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
                process.stdout.close()
        return results, limited

    def preview(self, path, line=1, column=0):
        selected = self.resolve(path)
        try:
            with selected.open('rb') as stream:
                data = stream.read(FILE_BYTES + 1)
        except OSError as error:
            raise FinderError('This file cannot be previewed.', 404) from error
        if b'\x00' in data:
            return {'lines': [], 'message': 'Binary file. Open the file to view or download it.'}
        try:
            text = codecs.getincrementaldecoder('utf-8')().decode(
                data[:FILE_BYTES], final=len(data) <= FILE_BYTES)
        except UnicodeDecodeError:
            return {'lines': [], 'message': 'Preview is available for UTF-8 text files.'}
        render_kind = {'.md': 'markdown', '.markdown': 'markdown',
                       '.html': 'html', '.htm': 'html'}.get(selected.suffix.lower())
        source = text.split('\n') if text else []
        if text.endswith('\n'):
            source.pop()
        source = [value.removesuffix('\r') for value in source]
        first = max(0, min(line - 20, len(source) - 60)) if line > 1 else 0
        lines, size = [], 0
        for number, value in enumerate(source[first:first + 200], first + 1):
            value, offset = text_window(value, column if number == line else 0)
            size += len(value.encode('utf-8'))
            if size > PREVIEW_BYTES:
                break
            lines.append({'number': number, 'text': value, **({'offset': offset} if offset else {})})
        return {'lines': lines, 'render_kind': render_kind if len(data) <= FILE_BYTES else None,
                'truncated': len(data) > FILE_BYTES or first > 0
                or first + len(lines) < len(source) or any(len(s) > 4000 for s in source),
                'message': 'Empty file.' if not source else ''}
