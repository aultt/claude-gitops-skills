#!/usr/bin/env python3
"""Check a public copy against the private identifier blocklist.

Usage: check_identifiers.py <public-copy> [<blocklist>]

Prints one line per hit, "LEVEL KIND file:line", never the matched text. File names are checked too.
Binary files and symlinks cannot be checked by a text scan and are listed for a look by eye.
Exit 0: clean. Exit 1: at least one "block" hit. Exit 3: only hits to review by hand.
Exit 2: bad input, or nothing was scanned.
The default blocklist is private-identifiers.txt in the skill's folder: copy the .example.txt and fill
it in. It is private itself, so never publish it.
It knows only the kinds in the blocklist: it does not replace reading the files or a secret scan.
"""
import re
import sys
from collections import Counter
from pathlib import Path

DEFAULT_RULES = Path(__file__).resolve().parent.parent / 'private-identifiers.txt'
SKIP_DIRS = {'.git', '.terraform', 'node_modules'}


def load_rules(path):
    rules = []
    for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
        if not line.strip() or line.startswith('#'):
            continue
        parts = line.split(None, 2)
        if len(parts) != 3 or parts[0] not in ('block', 'review'):
            raise ValueError(f'{path.name}:{number}: want "block|review KIND REGEX"')
        try:
            pattern = re.compile(parts[2].rstrip(), re.IGNORECASE)
        except re.error as error:
            raise ValueError(f'{path.name}:{number}: bad regex: {error}') from None
        if pattern.search(''):
            raise ValueError(f'{path.name}:{number}: the regex matches everything')
        rules.append((parts[0], parts[1], pattern))
    if not rules:
        raise ValueError(f'{path.name}: no rules')
    return rules


def scan(root, rules):
    """Return (hits, files scanned as text). A hit is (level, kind, place)."""
    hits, scanned = [], 0
    for file in sorted(root.rglob('*')):
        relative = file.relative_to(root)
        if SKIP_DIRS & set(relative.parts):
            continue
        # A folder or file name can hold the identifier itself: withhold those parts of the path.
        shown = '/'.join('<withheld>' if any(level == 'block' and pattern.search(part)
                                             for level, _, pattern in rules) else part
                         for part in relative.parts)
        hits += [(level, kind, f'{shown} (name)')
                 for level, kind, pattern in rules if pattern.search(file.name)]
        if file.is_symlink():
            hits.append(('review', 'symlink', shown))
            continue
        if not file.is_file():
            continue
        data = file.read_bytes()
        try:
            if b'\0' in data:
                raise UnicodeError
            text = data.decode('utf-8')
        except UnicodeError:
            hits.append(('review', 'not-text', shown))
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), 1):
            hits += [(level, kind, f'{shown}:{number}')
                     for level, kind, pattern in rules if pattern.search(line)]
    return hits, scanned


def main(argv):
    if len(argv) not in (2, 3) or not Path(argv[1]).is_dir():
        print(__doc__, file=sys.stderr)
        return 2
    try:
        rules = load_rules(Path(argv[2]) if len(argv) == 3 else DEFAULT_RULES)
        hits, scanned = scan(Path(argv[1]), rules)
    except (OSError, ValueError) as error:
        print(f'error: {error}', file=sys.stderr)
        return 2
    if not scanned:
        print('no text files found: nothing was checked', file=sys.stderr)
        return 2
    for level, kind, place in sorted(hits, key=lambda hit: hit[0]):
        print(f'{level:6} {kind:16} {place}')
    count = Counter(level for level, _, _ in hits)
    print(f'{scanned} text files, {len(rules)} rules: {count["block"]} to fix, {count["review"]} to review')
    return 1 if count['block'] else 3 if count['review'] else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
