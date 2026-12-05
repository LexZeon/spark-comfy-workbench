#!/usr/bin/env python3
"""Staged public entrypoint; promote only after current539-bound actors finish.

Existing CLI/help and callable core helpers are preserved. --phase/--phase2 route
to the reviewed workspace phase2 coordinator. This is workspace-bound and requires
the SHA-pinned local resource tree; it is not a standalone portable bundle.
"""
from pathlib import Path as _EntryPath
import hashlib as _entry_hashlib
import runpy as _entry_runpy
import sys as _entry_sys

_ENTRY_HERE = _EntryPath(__file__).resolve().parent
_ENTRY_WORKSPACE = _ENTRY_HERE if _EntryPath(__file__).name == 'purge_and_align_encoders.py' else _ENTRY_HERE.parents[2]
_ENTRY_RESOURCE = _ENTRY_WORKSPACE / 'work/deployment-20261105/later-system-orchestration'
_ENTRY_CORE_SHA = '12e6e461c9f36751f9e0e05252621325659cef212faa9ed68316a7d3c35234fd'
_ENTRY_PHASE2_SHA = 'e4a342cdd09082375a97709ea273fe4702efbd8887ba2bb98bd6b9291df3fb43'
_ENTRY_CORE = _ENTRY_RESOURCE / ('resources/purge_core_' + _ENTRY_CORE_SHA + '.py')
_ENTRY_PHASE2 = _ENTRY_RESOURCE / 'creative_phase2_v4.py'

def _entry_verify(path, expected):
    if _entry_hashlib.sha256(path.read_bytes()).hexdigest() != expected:
        raise RuntimeError('Reviewed entrypoint resource changed: ' + str(path))

if __name__ == '__main__' and any(a == '--phase2' or a == '--phase' or a.startswith('--phase=') for a in _entry_sys.argv[1:]):
    _entry_verify(_ENTRY_PHASE2, _ENTRY_PHASE2_SHA)
    _entry_sys.argv = [str(_ENTRY_PHASE2)] + [a for a in _entry_sys.argv[1:] if a != '--phase2']
    _entry_runpy.run_path(str(_ENTRY_PHASE2), run_name='__main__')
else:
    _entry_verify(_ENTRY_CORE, _ENTRY_CORE_SHA)
    # Canonical __file__ retains legacy default workspace paths and handle-probe
    # re-entry. Code bytes remain separately pinned to the immutable archive.
    _entry_namespace = {'__name__': __name__, '__file__': str(_ENTRY_WORKSPACE / 'purge_and_align_encoders.py')}
    exec(compile(_ENTRY_CORE.read_text(encoding='utf-8'), str(_ENTRY_CORE), 'exec'), _entry_namespace)
    globals().update({k: v for k, v in _entry_namespace.items() if not k.startswith('__')})
