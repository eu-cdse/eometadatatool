from typing import Any

import orjson
from shapely import from_geojson

from eometadatatool.dlc import get_odata_id
from eometadatatool.flags import is_extended_private_data, is_hidden, is_no_private
from eometadatatool.gdalinfo import run_gdalinfo
from eometadatatool.stac.framework.clms_thumbnail import stac_extra_from_gdalinfo
from eometadatatool.stac.framework.stac_asset import CloudOptimizedGeoTIFFAsset
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.stac_link import TraceabilityLink

from .const import PARAMS, QFLAG_CLASSES, QFLAG_DESCRIPTION


async def render(attr: dict[str, Any]) -> dict[str, Any]:
    item_path: str = attr['filepath']
    identifier: str = attr['identifier']

    extended_private_data = is_extended_private_data()
    odata = await get_odata_id(item_path, zipper=extended_private_data, omit_date=True)
    od_attr = odata.attributes or {}

    dataset_id = od_attr['datasetIdentifier']
    file_id = identifier.rsplit('_', 1)[-1]
    is_utm = '_utm_' in dataset_id

    extensions: set[StacExtension] = {StacExtension.PRODUCT, StacExtension.PROJECTION}

    if is_utm:
        mgrs_info = STACItem.from_mgrs(od_attr['cellID'], extensions)

    tif_name: str = next(iter(attr.get('asset:vpp:name') or ()), f'{identifier}.tif')
    tif_path = f'{item_path}/{tif_name}'

    gdal_content = await run_gdalinfo(tif_path)
    if not gdal_content:
        raise ValueError(f'Could not run gdalinfo for {tif_path}')

    asset_extra = await stac_extra_from_gdalinfo(
        orjson.loads(gdal_content),
        fallback_proj_code=mgrs_info['proj:code'] if is_utm else 'EPSG:3035',
    )
    if 'proj:code' not in asset_extra:
        raise ValueError(f'Could not determine CRS from {tif_path}')

    props: dict[str, Any] = {
        'datetime': odata.content_isodate['Start'],
        'start_datetime': odata.content_isodate['Start'],
        'end_datetime': odata.content_isodate['End'],
        'gsd': 100 if '_100m_' in dataset_id else 10,
        'proj:code': asset_extra['proj:code'],
        'product:type': 'vegetation_phenology_and_productivity_parameters',
        'processing:version': od_attr['productVersion'],
    }

    if file_id == 'QFLAG':
        props['classification:classes'] = list(QFLAG_CLASSES)
        extensions.add(StacExtension.CLASSIFICATION)

    if is_utm:
        props['grid:code'] = mgrs_info['grid:code']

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

    if file_id == 'QFLAG':
        asset_name = 'qflag'
        asset_title = 'Vegetation Phenology and Productivity Quality Flag (VPP-QFLAG)'
        asset_extra['bands'] = [{'name': 'qflag', 'description': QFLAG_DESCRIPTION}]
    elif file_id in PARAMS:
        param = PARAMS[file_id]
        asset_name = file_id.lower()
        asset_title = param['title']
        asset_extra['bands'] = [{'name': asset_name, 'description': param['description']}]
        if 'raster:scale' in asset_extra or 'raster:offset' in asset_extra:
            extensions.add(StacExtension.RASTER)
    else:
        raise ValueError(f'Unknown VPP file identifier {file_id!r} for {identifier}')

    assets = {
        asset_name: CloudOptimizedGeoTIFFAsset(
            path=tif_path,
            title=asset_title,
            roles=('data',),
            checksum=attr.get(f'{tif_name}:checksum'),
            size=attr.get(f'{tif_name}:size'),
            extra=asset_extra,
        ),
    }

    item = STACItem(
        path=item_path,
        odata=odata,
        collection=dataset_id,
        identifier=identifier,
        coordinates=coordinates,
        links=[TraceabilityLink(href=odata.name)],
        assets=assets,
        product_asset_name=None,
        extensions=extensions,
        extra=props,
    )
    return await item.generate()
