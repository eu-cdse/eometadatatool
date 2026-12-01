from typing import TYPE_CHECKING

from eometadatatool.geometry.antimeridian import densify_pole_bridges
from eometadatatool.geometry.normalize import (
    DEFAULT_NORMALIZE_CONFIG,
    NormalizeConfig,
    normalize_geometry,
)
from eometadatatool.geometry.simplify import (
    DEFAULT_SIMPLIFY_CONFIG,
    SimplifyConfig,
    simplify_geometry,
)

if TYPE_CHECKING:
    from shapely import MultiPolygon, Polygon

type BBox = tuple[float, float, float, float]


def process_footprint(
    geom: Polygon | MultiPolygon,
    *,
    simplify: bool = True,
    normalize_config: NormalizeConfig = DEFAULT_NORMALIZE_CONFIG,
    simplify_config: SimplifyConfig = DEFAULT_SIMPLIFY_CONFIG,
) -> tuple[BBox, Polygon | MultiPolygon]:
    """Run the STAC item footprint pipeline: normalize, simplify, densify.

    Args:
        geom: Input footprint in WGS84 lon/lat.
        simplify: Whether to apply adaptive simplification.
        normalize_config: Normalization thresholds.
        simplify_config: Simplification thresholds.

    Returns:
        The item bbox (bounds of the normalized, unsimplified footprint)
        and the final item geometry.
    """
    normalized = normalize_geometry(geom, config=normalize_config)
    bbox: BBox = normalized.bounds
    if not simplify:
        return bbox, normalized
    # simplify strips collinear bridge vertices, so re-densify to keep
    # every ring segment at |dlon| <= 180 (sfeos antimeridian rule)
    return bbox, densify_pole_bridges(
        simplify_geometry(normalized, config=simplify_config)
    )


__all__ = ['BBox', 'process_footprint']
