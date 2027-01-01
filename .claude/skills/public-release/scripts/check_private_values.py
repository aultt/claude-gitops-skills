#!/usr/bin/env python3
"""Find values from private Terraform state/tfvars inside a public copy.

Usage: check_private_values.py <private-dir> <public-copy>

Prints one line per private value found: its first file:line in the copy and the
state attribute it came from, never the value.
Exit 0: no match. Exit 1: matches to review. Exit 2: nothing to compare or bad input.
Many matches are harmless constants ("Standard", role names): open each line.
"""
import json
import re
import sys
from pathlib import Path

MIN_LEN = 6
SKIP_DIRS = {'.terraform', '.git'}
SKIP_FILES = {'.terraform.lock.hcl'}


def walk(node, path):
    if isinstance(node, dict):
        for key, value in node.items():
            yield from walk(value, f'{path}.{key}' if path else key)
    elif isinstance(node, list):
        for value in node:
            yield from walk(value, path)
    elif isinstance(node, str) and len(node) >= MIN_LEN:
        yield node, path


def private_values(root):
    values = {}
    for file in sorted(root.rglob('*')):
        if SKIP_DIRS & set(file.parts) or not file.is_file() or not file.stat().st_size:
            continue
        if '.tfstate' in file.name:
            state = json.loads(file.read_text())
            for resource in state.get('resources', []):
                for instance in resource.get('instances', []):
                    for value, path in walk(instance.get('attributes', {}), resource['type']):
                        values.setdefault(value, path)
            for value, path in walk(state.get('outputs', {}), 'output'):
                values.setdefault(value, path)
        elif file.name.endswith('.tfvars'):
            for value in re.findall(r'"([^"\n]+)"', file.read_text()):
                if len(value) >= MIN_LEN:
                    values.setdefault(value, file.name)
                    values.setdefault(value.split('/')[0], file.name)
    return {v: p for v, p in values.items() if len(v) >= MIN_LEN}


def main(argv):
    if len(argv) != 3 or not all(Path(a).is_dir() for a in argv[1:]):
        print(__doc__, file=sys.stderr)
        return 2
    values = private_values(Path(argv[1]))
    if not values:
        print('no state or tfvars values found: nothing was compared', file=sys.stderr)
        return 2
    public, hits = Path(argv[2]), {}
    for file in sorted(public.rglob('*')):
        if SKIP_DIRS & set(file.parts) or file.name in SKIP_FILES or not file.is_file():
            continue
        for number, line in enumerate(file.read_text(errors='ignore').splitlines(), 1):
            for value in values:
                if value in line:
                    hits.setdefault(value, []).append(f'{file.relative_to(public)}:{number}')
    for value, places in sorted(hits.items(), key=lambda item: item[1]):
        more = f' (+{len(places) - 1} more)' if len(places) > 1 else ''
        print(f'{places[0]}{more}  matches {values[value]}')
    print(f'{len(values)} private values compared, {len(hits)} found in the copy')
    return 1 if hits else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv))
