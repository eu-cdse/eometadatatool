import datetime
import math
import re
from pathlib import Path
from typing import Any

import orjson
from shapely import from_geojson

from eometadatatool.dlc import get_odata_id
from eometadatatool.flags import is_extended_private_data, is_hidden, is_no_private
from eometadatatool.metafile_loader import extract_from_netcdf
from eometadatatool.stac.framework.stac_asset import NetCDFAsset
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.stac_link import TraceabilityLink
from eometadatatool.stac.framework.utils import ensure_iso_datetime

_GSD = 11132.0  # metres per 0.1 degree of latitude (WGS84 meridian degree length), ERA5-Land native grid step
_PROJ_CODE = 'EPSG:4326'  # ERA5-Land is always a geographic WGS84 lon/lat grid


def _sanitize_nodata(value: Any) -> Any:
    if value is None:
        return None
    try:
        if math.isnan(value):
            return 'nan'
    except TypeError:
        return value
    return float(value)


async def render(attr: dict[str, Any]) -> dict[str, Any]:
    item_path: str = attr['filepath']
    identifier: str = attr['identifier']

    extended_private_data = is_extended_private_data()
    odata = await get_odata_id(item_path, zipper=extended_private_data)
    od_attr = odata.attributes or {}
    variable: str = od_attr['variable']

    nc_data = extract_from_netcdf(Path(item_path))
    nc_vars: dict[str, Any] = nc_data['variables']
    nc_dims: dict[str, Any] = nc_data['dimensions']
    nc_attrs: dict[str, Any] = nc_data['attributes']

    asset_name = next(
        (
            name
            for name, info in nc_vars.items()
            if {'latitude', 'longitude'} <= set(info['dimensions'])
        ),
        None,
    )
    if asset_name is None:
        raise ValueError(f'Could not find a gridded data variable in {item_path}')
    data_var = nc_vars[asset_name]

    long_name = data_var.get('long_name') or variable
    data_type = data_var['dtype'].name
    nodata = _sanitize_nodata(data_var.get('nodata'))

    lat_dim = nc_dims.get('latitude')
    lon_dim = nc_dims.get('longitude')
    if (
        lat_dim is None
        or lon_dim is None
        or lat_dim.get('values') is None
        or lon_dim.get('values') is None
    ):
        raise ValueError(f'Could not determine the lat/lon grid extent from {item_path}')

    lat_min, lat_max = (float(v) for v in lat_dim['values'])
    lon_min, lon_max = (float(v) for v in lon_dim['values'])
    lat_size = lat_dim['size']
    lon_size = lon_dim['size']

    pixel_width = (lon_max - lon_min) / (lon_size - 1)
    pixel_height = -(lat_max - lat_min) / (lat_size - 1)  # negative: rows run north to south
    origin_x = lon_min - pixel_width / 2
    origin_y = lat_max - pixel_height / 2

    proj_transform = [pixel_width, 0.0, origin_x, 0.0, pixel_height, origin_y]
    proj_shape = [lat_size, lon_size]
    proj_bbox = [
        origin_x,
        origin_y + pixel_height * lat_size,
        origin_x + pixel_width * lon_size,
        origin_y,
    ]

    valid_times = (nc_dims.get('valid_time') or {}).get('values')
    dims_order = data_var['dimensions']
    n_bands = data_var['shape'][dims_order.index('valid_time')] if 'valid_time' in dims_order else 1

    bands: list[dict[str, Any]] = []
    for i in range(n_bands):
        description = long_name
        if valid_times and i < len(valid_times):
            dt = datetime.datetime.fromtimestamp(int(valid_times[i]), tz=datetime.UTC)
            description = f'{long_name} at {ensure_iso_datetime(dt)}'
        bands.append({'name': f'b{i + 1}', 'description': description})

    asset_extra: dict[str, Any] = {
        'proj:code': _PROJ_CODE,
        'proj:shape': proj_shape,
        'proj:transform': proj_transform,
        'proj:bbox': proj_bbox,
        'data_type': data_type,
        'bands': bands,
        **({'nodata': nodata} if nodata is not None else {}),
    }

    extensions: set[StacExtension] = {StacExtension.PRODUCT, StacExtension.PROJECTION}

    history = nc_attrs.get('history')
    processing_version = None
    if history:
        if m := re.search(r'via ([\w.\-/]+) with', history):
            processing_version = m.group(1)

    props: dict[str, Any] = {
        'datetime': odata.content_isodate['Start'],
        'start_datetime': odata.content_isodate['Start'],
        'end_datetime': odata.content_isodate['End'],
        'gsd': _GSD,
        'proj:code': _PROJ_CODE,
        'product:type': od_attr.get('productType', variable),
        **({'processing:version': processing_version} if processing_version else {}),
    }

    private_flag = is_no_private()
    hidden_flag = is_hidden()
    if private_flag is False:
        props['_private'] = {}
        props['_private']['product_size'] = attr['private:product_size']
        props['_private']['product_uuid'] = odata.id
        props['_private']['product_name'] = odata.name
        if hidden_flag:
            props['_private']['visible'] = False
        else:
            props['_private']['visible'] = True
        if extended_private_data:
            props['_private']['brands'] = odata.zipper_data

    geom = from_geojson(orjson.dumps(odata.geo_footprint))
    coordinates = geom.wkt

    assets = {
        asset_name: NetCDFAsset(
            path=item_path,
            title=long_name,
            roles=('data',),
            checksum=attr.get(f'{identifier}.nc:checksum'),
            size=attr.get(f'{identifier}.nc:size'),
            extra=asset_extra,
        ),
    }

    item = STACItem(
        path=item_path,
        odata=odata,
        collection=f'era5_land_hourly_{variable}',
        identifier=identifier,
        coordinates=coordinates,
        links=[TraceabilityLink(href=odata.name)],
        assets=assets,
        product_asset_name=None,
        extensions=extensions,
        extra=props,
    )
    return await item.generate()
