"""Local AWS Strands Agents adapter for the framework-independent Mutiny port."""

from mutiny_strands.adapter import StrandsAdapter
from mutiny_strands.deps import STRANDS_INSTALL_HINT, require_strands, strands_available

__all__ = [
    "STRANDS_INSTALL_HINT",
    "StrandsAdapter",
    "require_strands",
    "strands_available",
]
