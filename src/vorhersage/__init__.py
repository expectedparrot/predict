"""Historical import paths used by hash-verified forecasting studies."""

import sys

from predict import __version__, common, evidence, experiments, market_data, schemas, store, workbench, workflow

# Keep exception and class identity across the two names. The registered studies
# also hash two modules by their historical paths, which are retained here.
for module in (common, evidence, experiments, market_data, schemas, store, workbench, workflow):
    sys.modules[f"{__name__}.{module.__name__.split('.')[-1]}"] = module
