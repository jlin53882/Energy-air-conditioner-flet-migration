"""轉出口：濕盤管模型的唯一實作在 ``domain.engineering.dynamic.wet_coil``（第二階段共用核心）。"""

from domain.engineering.dynamic.wet_coil import (  # noqa: F401
    INTERFACE_TOLERANCE_K,
    MAX_ITERATIONS,
    WATER_TOLERANCE_K,
    CoilParameters,
    CoilResult,
    coil_performance,
    counterflow_effectiveness,
    invariant_violations,
    water_side_ua,
)
