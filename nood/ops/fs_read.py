"""Encoding-aware file reading for nood-code-agent.

Detects text encoding (UTF-8, UTF-16, …) and refuses binary files, so the agent never feeds raw
bytes to the model. Failures surface as typed :class:`FileReadError` / :class:`BinaryFileError`.
"""

from __future__ import annotations

from codecs import BOM_UTF8, BOM_UTF16_BE, BOM_UTF16_LE, BOM_UTF32_BE, BOM_UTF32_LE
from pathlib import Path

from charset_normalizer import from_bytes

DEFAULT_MAX_BYTES = 2_000_000
_TEXT_BOMS = (BOM_UTF8, BOM_UTF32_LE, BOM_UTF32_BE, BOM_UTF16_LE, BOM_UTF16_BE)


class FileReadError(Exception):
    """Raised when a file cannot be read or decoded."""


class BinaryFileError(FileReadError):
    """Raised when a file looks binary and is skipped."""


def read_file(path: Path | str, *, max_bytes: int = DEFAULT_MAX_BYTES) -> str:
    """Read *path* as text, detecting its encoding.

    Args:
        path: File to read.
        max_bytes: Truncate to at most this many bytes before decoding.

    Raises:
        FileReadError: Missing path or undecodable content.
        BinaryFileError: Content looks binary (NUL bytes without a text BOM).
    """
    file_path = Path(path)
    if not file_path.is_file():
        raise FileReadError(f"not a file: {file_path}")

    data = file_path.read_bytes()
    if len(data) > max_bytes:
        data = data[:max_bytes]

    has_text_bom = any(data.startswith(bom) for bom in _TEXT_BOMS)
    if not has_text_bom and b"\x00" in data:
        raise BinaryFileError(f"binary file skipped: {file_path}")

    match = from_bytes(data).best()
    if match is None:
        raise FileReadError(f"could not decode: {file_path}")
    return str(match)
