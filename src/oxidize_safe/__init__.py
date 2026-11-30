"""oxidize-safe: move a slow Python function to Rust, and prove it still behaves the same."""

__version__ = "0.3.1"

from .swap import swap  # noqa: E402

__all__ = ["swap", "__version__"]
