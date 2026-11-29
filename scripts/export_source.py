#!/usr/bin/env python3
"""Export a revision without Git history and archive excluded originals unchanged.

The destination and archive must not exist. No ref, commit, or source file is
modified. The source inventory records hashes, including excluded evidence.
This prepares a reviewable source package; it never publishes or pushes it.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path
import subprocess
import tarfile

ROOT = Path(__file__).resolve().parents[1]


def export(revision, destination, archive):
    destination, archive = Path(destination).resolve(), Path(archive).resolve()
    if destination.exists() or archive.exists():
        raise ValueError('Destination and archive must be new paths')
    if destination in archive.parents or archive in destination.parents or destination == archive:
        raise ValueError('Archive must be separate from publication source')
    commit = subprocess.check_output(['git', 'rev-parse', '--verify', revision+'^{commit}'], cwd=ROOT, text=True).strip()
    raw = subprocess.check_output(['git', 'archive', '--format=tar', commit], cwd=ROOT)
    with tarfile.open(fileobj=io.BytesIO(raw)) as bundle:
        members = bundle.getmembers()
        if any(m.issym() or m.islnk() or Path(m.name).is_absolute() or '..' in Path(m.name).parts for m in members):
            raise ValueError('Archive contains unsupported links or paths')
        policy = bundle.extractfile('packaging/publication-excludes.txt').read().decode()
        excluded = {line.strip() for line in policy.splitlines() if line.strip() and not line.startswith('#')}
        available = {m.name for m in members if m.isfile()}
        if excluded - available:
            raise ValueError('Exclusion policy references missing source files')
        destination.mkdir(parents=True)
        archive.mkdir(parents=True)
        inventory = dict(schema='safeflight.source-export/1', source_commit=commit,
                         history_included=False, files=[])
        for member in members:
            if not member.isfile():
                continue
            data = bundle.extractfile(member).read()
            private = member.name in excluded
            target = (archive if private else destination)/member.name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
            target.chmod(member.mode)
            inventory['files'].append(dict(path=member.name, sha256=hashlib.sha256(data).hexdigest(),
                                          bytes=len(data), archived_original=private))
        content = json.dumps(inventory, indent=2, ensure_ascii=False)+'\n'
        (destination/'source-inventory.json').write_text(content, encoding='utf-8')
        (archive/'source-inventory.json').write_text(content, encoding='utf-8')
        (destination/'ARCHIVED-EVIDENCE.md').write_text(
            '# Diagnostic originals\n\n'
            'The files marked `archived_original` in `source-inventory.json` are '
            'unchanged diagnostic originals held in the separate local evidence archive '
            'and source revision. They contain environment-specific metadata and are '
            'excluded from this portable source package. Their exact SHA-256 hashes '
            'and source commit remain available for verification.\n\n'
            'Published reports and images describe the original campaigns; this export '
            'does not represent a new flight or test execution. Some links to archived '
            'raw diagnostics resolve only in the source revision.\n', encoding='utf-8')
    return dict(source_commit=commit, files=len(inventory['files']), archived_originals=len(excluded))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--revision', default='HEAD')
    parser.add_argument('--destination', type=Path, required=True)
    parser.add_argument('--archive', type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(export(args.revision, args.destination, args.archive), indent=2))
