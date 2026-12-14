"""Deprecated old name of `assetkit`, kept for one release and removed the release after (docs/assetkit.md).

`import hdkit`, `import hdkit.x.y` and `from hdkit.x import y` give the very module objects of `assetkit` (not copies),
and `python -m hdkit.<package>` runs that package's `assetkit` __main__. Each first import warns (DeprecationWarning).
"""
import importlib
import importlib.abc
import importlib.util
import sys
import warnings

import assetkit

OLD, NEW = "hdkit", "assetkit"


class _Alias(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """hdkit.x.y -> the module assetkit.x.y itself; hdkit.x.__main__ -> assetkit's file, so `python -m` runs it."""

    def find_spec(self, name, path=None, target=None):
        if not name.startswith(OLD + "."):
            return None
        real = importlib.util.find_spec(NEW + name[len(OLD):])
        if real is None:
            return None
        if name.endswith(".__main__"):
            return importlib.util.spec_from_file_location(name, real.origin)
        spec = importlib.util.spec_from_loader(name, self, origin=real.origin,
                                               is_package=real.submodule_search_locations is not None)
        if spec.submodule_search_locations is not None:
            spec.submodule_search_locations = list(real.submodule_search_locations)
        spec.loader_state = {"name": real.name}
        return spec

    def create_module(self, spec):
        mod = importlib.import_module(spec.loader_state["name"])
        spec.loader_state["spec"] = mod.__spec__      # the import machinery sets __spec__ to the alias spec next
        return mod

    def exec_module(self, module):
        module.__spec__ = module.__spec__.loader_state["spec"]     # keep assetkit's own spec (origin, reload, resources)

    def get_code(self, name):
        """`python -m hdkit.<plain module>`: runpy runs assetkit's code as __main__."""
        real = importlib.util.find_spec(NEW + name[len(OLD):])
        return real.loader.get_code(real.name)


warnings.warn("the package hdkit is deprecated, use assetkit (hdkit is removed the release after the rename)",
              DeprecationWarning, stacklevel=2)
if not any(isinstance(f, _Alias) for f in sys.meta_path):
    sys.meta_path.insert(0, _Alias())
sys.modules[OLD] = assetkit
