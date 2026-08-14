"""Read and write the native .txt elevation format."""

import sys
import numpy as np


def read_terrain(source) -> np.ndarray:
    """
    Parse a native .txt elevation file.

    source may be a file path (str) or any file-like object.
    Returns a 2-D float64 numpy array shaped (rows, cols).
    """
    if isinstance(source, str):
        with open(source) as f:
            return _parse(f)
    return _parse(source)


def _parse(f) -> np.ndarray:
    rows = cols = None
    values: list[float] = []

    for raw in f:
        line = raw.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('rows='):
            for token in line.split():
                if token.startswith('rows='):
                    rows = int(token[5:])
                elif token.startswith('cols='):
                    cols = int(token[5:])
        else:
            values.extend(float(x) for x in line.split())

    if rows is None or cols is None:
        raise ValueError("Elevation file missing 'rows=R cols=C' header line")
    if len(values) != rows * cols:
        raise ValueError(
            f"Expected {rows * cols} elevation values, got {len(values)}"
        )
    return np.array(values, dtype=np.float64).reshape(rows, cols)


def write_terrain(elevation: np.ndarray, dest=None) -> None:
    """
    Write elevation array in native .txt format.

    dest may be a file path (str), a file-like object, or None (→ stdout).
    """
    if dest is None:
        _write(elevation, sys.stdout)
    elif isinstance(dest, str):
        with open(dest, 'w') as f:
            _write(elevation, f)
    else:
        _write(elevation, dest)


def _write(elevation: np.ndarray, f) -> None:
    R, C = elevation.shape
    f.write(f'rows={R} cols={C}\n')
    for row in elevation:
        f.write(' '.join(f'{v:.6f}' for v in row))
        f.write('\n')
