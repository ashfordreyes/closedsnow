from __future__ import annotations

import numpy as np
import xarray as xr

#: Brightness-temperature stretch for Band 13 (Clean IR, 10.3 micron), in kelvin.
#: Chosen so tropopause-height cloud tops render near-white and the warm surface
#: renders near-black, matching the conventional inverted-IR display meteorologists
#: expect. Not a physical calibration constant, so no per-file lookup is needed.
IR_MIN_K = 180.0
IR_MAX_K = 330.0


def ir_grayscale(dataset: xr.Dataset) -> np.ndarray:
    """Band 13 Clean IR, straight brightness-temperature to grayscale.

    0 is reserved for no-data (space, or a scan gap), matching the 1..255 convention
    `radar._quantize` uses elsewhere in this codebase, so the tile renderer can treat
    a zero sample as "nothing here" without a separate mask array.
    """
    # Multi-band MCMIP files name the variable CMI_C13; single-band CMIP files just CMI.
    variable = "CMI_C13" if "CMI_C13" in dataset else "CMI"
    band = np.asarray(dataset[variable].values, dtype=np.float32)
    clipped = np.clip(band, IR_MIN_K, IR_MAX_K)
    gray = (IR_MAX_K - clipped) / (IR_MAX_K - IR_MIN_K) * 254 + 1
    return np.where(np.isnan(band), 0, gray).astype(np.uint8)
