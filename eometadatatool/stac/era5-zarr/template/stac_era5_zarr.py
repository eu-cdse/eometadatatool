"""Monthly ERA5-Land Items rendered from virtual Zarr stores in Icechunk."""

import math
import posixpath
import re
from calendar import monthrange
from datetime import UTC
from pathlib import Path
from typing import Any

from shapely.geometry import box

from eometadatatool.flags import is_hidden, is_no_private
from eometadatatool.metafile_loader import extract_from_icechunk
from eometadatatool.stac.framework.stac_asset import STACAsset
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import CREODIAS_S3_SCHEME, STACItem
from eometadatatool.stac.framework.stac_link import STACLink
from eometadatatool.stac.framework.utils import generate_product_uuid

_MEDIA_TYPE = 'application/vnd.zarr+icechunk'
_GSD = 11132.0  # metres per 0.1 degree of latitude, the ERA5-Land grid step
_PROJ_CODE = 'EPSG:4326'
_STORAGE_SCHEME = 'creodias-s3'
# The stores are public on WAW3-2; other buckets use the default credentials
_PUBLIC_ENDPOINT = 'https://s3.waw3-2.cloudferro.com'
_ACCESS = {'auth:refs': ['s3'], 'storage:refs': [_STORAGE_SCHEME]}
_NAME = re.compile(r'(era5_lh_.+?)_(\d{4})_(\d{2})_(.+)')


def _nodata(value: Any) -> Any:
    if value is None:
        return None
    try:
        if math.isnan(value):
            return 'nan'
    except TypeError:
        return value
    return float(value)


async def render(attr: dict[str, Any]) -> dict[str, Any]:
    filepath: str = attr['filepath'].rstrip('/')
    is_s3 = filepath.startswith('s3:/')
    href = f's3://{filepath[4:].lstrip("/")}' if is_s3 else filepath
    identifier = posixpath.basename(href).removesuffix('.icechunk')
    match = _NAME.fullmatch(identifier)
    if match is None:
        raise ValueError(f'Unexpected ERA5 store name {identifier!r}')
    year, month, parameter = int(match[2]), int(match[3]), match[4]

    store = extract_from_icechunk(
        Path(filepath), public_endpoint=_PUBLIC_ENDPOINT if is_s3 else None
    )
    variable = next(
        (
            name
            for name, info in store['variables'].items()
            if {'latitude', 'longitude'} <= set(info['dimensions'])
        ),
        None,
    )
    if variable is None:
        raise ValueError(f'Could not find a gridded data variable in {href}')
    data_var = store['variables'][variable]
    title = data_var.get('long_name') or parameter
    unit = data_var.get('units')
    nodata = _nodata(data_var.get('nodata'))

    lat_dim = store['dimensions'].get('latitude') or {}
    lon_dim = store['dimensions'].get('longitude') or {}
    if lat_dim.get('values') is None or lon_dim.get('values') is None:
        raise ValueError(f'Could not determine the lat/lon grid extent from {href}')
    south, north = lat_dim['values']
    west, east = lon_dim['values']
    height, width = lat_dim['size'], lon_dim['size']
    dx = (east - west) / (width - 1)
    dy = (north - south) / (height - 1)
    left, right = west - dx / 2, east + dx / 2
    bottom, top = south - dy / 2, north + dy / 2

    # The STAC API cannot change the datetimes of an indexed Item, so they cover the
    # whole month; only `updated` follows the commits that add new days
    last_day = monthrange(year, month)[1]
    month_start = f'{year:04d}-{month:02d}-01T00:00:00Z'
    month_end = f'{year:04d}-{month:02d}-{last_day:02d}T23:59:59.999999Z'
    last_hour = f'{year:04d}-{month:02d}-{last_day:02d}T23:00:00Z'
    updated = store['snapshot']['written_at'].astimezone(UTC)

    props: dict[str, Any] = {
        'datetime': month_start,
        'start_datetime': month_start,
        'end_datetime': month_end,
        'created': month_start,
        'updated': updated.strftime('%Y-%m-%dT%H:%M:%S.%fZ'),
        'product:type': parameter,
        'proj:code': _PROJ_CODE,
        'gsd': _GSD,
        'storage:schemes': {
            _STORAGE_SCHEME: {**CREODIAS_S3_SCHEME, 'platform': _PUBLIC_ENDPOINT},
        },
        'cube:dimensions': {
            'valid_time': {'type': 'temporal', 'extent': [month_start, last_hour]},
            'longitude': {
                'type': 'spatial',
                'axis': 'x',
                'extent': [west, east],
                'reference_system': 4326,
            },
            'latitude': {
                'type': 'spatial',
                'axis': 'y',
                'extent': [south, north],
                'reference_system': 4326,
            },
        },
        'cube:variables': {
            variable: {
                'type': 'data',
                'dimensions': data_var['dimensions'],
                'description': title,
                **({'unit': unit} if unit else {}),
            },
        },
    }

    if is_no_private() is False:
        # STACItem adds the source path, product name and default brand
        props['_private'] = {}
        props['_private']['product_size'] = 1  # a virtual product has no size
        props['_private']['product_uuid'] = generate_product_uuid(identifier)
        props['_private']['visible'] = not is_hidden()

    item = STACItem(
        path=href,
        odata=None,
        # The store has no source folder of its own; its path goes to _private
        enclosure=False,
        collection=f'era5_land_hourly_{parameter}_monthly_zarr',
        identifier=identifier,
        # The outermost grid cells reach past the poles
        coordinates=box(left, max(bottom, -90), right, min(top, 90)).wkt,
        links=[
            STACLink(
                rel='store',
                href=href,
                media_type=_MEDIA_TYPE,
                title='Virtual Zarr store',
                extra=_ACCESS,
            ),
        ],
        assets={
            'zarr': STACAsset(
                path=href,
                https_href=None,
                s3_storage_refs=(_STORAGE_SCHEME,),
                media_type=_MEDIA_TYPE,
                title=title,
                roles=['data', 'virtual'],
                extra={
                    'href': href,  # Local stores do not get an alternate href
                    'zarr:zarr_format': 3,
                    'zarr:node_type': 'group',
                    'zarr:consolidated': False,
                    'bands': [{'name': variable, 'description': title}],
                    'proj:code': _PROJ_CODE,
                    'proj:shape': [height, width],
                    'proj:transform': [dx, 0.0, left, 0.0, -dy, top],
                    'proj:bbox': [left, bottom, right, top],
                    'data_type': data_var['dtype'].name,
                    **({'nodata': nodata} if nodata is not None else {}),
                },
            )
        },
        product_asset_name=None,
        extensions=(
            StacExtension.DATACUBE,
            StacExtension.PRODUCT,
            StacExtension.PROJECTION,
            StacExtension.ZARR,
        ),
        extra=props,
    )
    return await item.generate()
