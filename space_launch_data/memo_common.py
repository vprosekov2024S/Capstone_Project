"""Shared validation and provenance for the technical-memo analysis pipeline."""
from datetime import datetime, timezone
import hashlib
from importlib.metadata import version
import json
from pathlib import Path

import numpy as np
import pandas as pd

VERSION = "0.1.0"
PACIFIC = "America/Los_Angeles"


def is_true(value):
    """Return True when `value` normalizes case-insensitively to `'true'`."""
    return str(value).strip().lower() == "true"


def require_columns(frame, columns, label):
    """Raise a ValueError if `frame` is missing any column listed in `columns`."""
    missing = set(columns) - set(frame.columns)
    if missing:
        raise ValueError(f"{label}: missing columns {sorted(missing)}")


def read_table(path):
    """Read a Parquet table or load a CSV as raw strings without automatic NA conversion."""
    path = Path(path)
    if path.suffix == ".parquet":
        return pd.read_parquet(path)
    # Keep string tokens (e.g. 'NA', empty cells) literal rather than coercing to NaN.
    return pd.read_csv(path, keep_default_na=False, dtype=str)


def utc(value):
    """Parse a timezone-aware timestamp and convert it to UTC, rejecting naive values."""
    stamp = pd.Timestamp(value)
    if pd.isna(stamp) or stamp.tzinfo is None:
        raise ValueError(f"Explicit timezone required: {value!r}")
    return stamp.tz_convert("UTC")


def finite_number(value, label, minimum=None, integer=False):
    """Validate and return `value` as a finite float or integer satisfying an optional minimum."""
    try:
        result = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{label}: a finite number is required") from None
    if not np.isfinite(result) or (minimum is not None and result < minimum):
        raise ValueError(f"{label}: finite value >= {minimum} required")
    if integer and result != int(result):
        raise ValueError(f"{label}: integer required")
    return int(result) if integer else result


def fresh_output(path, inputs=()):
    """Create and return a new or empty output directory that does not overlap any input path."""
    path = Path(path).resolve()
    for item in inputs:
        source = Path(item).resolve()
        # Prevent writing into or above an existing input artifact directory.
        if source == path or path in source.parents:
            raise ValueError("Output must be separate from inputs")
    if path.exists() and any(path.iterdir()):
        raise ValueError(f"Use a new empty output directory: {path}")
    path.mkdir(parents=True, exist_ok=True)
    return path


def identity(path, content_hash=True):
    """Return file metadata (path, size, mtime_ns) and optionally its SHA-256 digest."""
    path = Path(path).resolve()
    stat = path.stat()
    result = dict(path=str(path), bytes=stat.st_size, modified_ns=stat.st_mtime_ns)
    if content_hash:
        digest = hashlib.sha256()
        with path.open("rb") as stream:
            # Stream in 8 MiB chunks so large Parquet/raw files hash with bounded memory.
            while chunk := stream.read(8 * 1024 * 1024):
                digest.update(chunk)
        result["sha256"] = digest.hexdigest()
    else:
        result["identity_note"] = "Metadata only; file content has not been hashed"
    return result


def json_value(value):
    """Recursively convert NumPy scalars, timestamps, paths, and non-finite floats for JSON output."""
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    if isinstance(value, (Path, pd.Timestamp)):
        return str(value)
    if isinstance(value, np.generic):
        return json_value(value.item())
    if isinstance(value, float) and not np.isfinite(value):
        return None
    return value


def write_json(path, value):
    """Serialize `value` with `json_value` and write formatted strict JSON to `path`."""
    Path(path).write_text(json.dumps(json_value(value), indent=2, allow_nan=False) + "\n")


def manifest(out, stage, inputs, configuration, **details):
    """Write a stage `manifest.json` recording provenance, inputs, module identities, and dependency versions."""
    folder = Path(__file__).resolve().parent
    value = dict(version=VERSION, stage=stage,
                 created_utc=datetime.now(timezone.utc).isoformat(),
                 configuration=configuration, inputs=[identity(p) for p in inputs],
                 implementation=[identity(folder / name) for name in ["memo_common.py", "memo_tracks.py",
                     "launch_periods.py", "scenario_prediction.py", "memo_pipeline.py"]],
                 dependencies={name: version(name) for name in ["numpy", "pandas", "pyarrow", "duckdb", "pyproj"]},
                 **details)
    write_json(Path(out) / "manifest.json", value)
    return value
