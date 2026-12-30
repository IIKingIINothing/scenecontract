"""SceneContract: check that agreed edits to a 3D scene still behave as agreed."""
from .v1 import score, validate  # the version 1 functions, unchanged

__version__ = "2.5.0.dev0"
__all__ = ["score", "validate", "__version__"]
