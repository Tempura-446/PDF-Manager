# Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
"""Zero-dependency exception types shared across ZPDF modules."""


class PdfManagerError(Exception):
    """Base error raised for user-facing PDF processing and tool failures."""


class PdfPasswordError(PdfManagerError):
    """Raised when an encrypted PDF requires a password or the given password is wrong."""


class PdfCorruptError(PdfManagerError):
    """Raised when a PDF is truncated, lacks a valid xref/trailer, or cannot be parsed."""


class PdfEngineError(PdfManagerError):
    """Raised when an underlying PDF engine (qpdf, pdfium, pypdf) fails to process a document."""


class PdfResourceLimitError(PdfManagerError):
    """Raised when a safety cap (pixels, entities, pages, or nesting depth) is exceeded."""
