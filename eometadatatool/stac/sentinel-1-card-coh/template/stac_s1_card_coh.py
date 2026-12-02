from typing import Any

import orjson
from shapely import from_geojson

from eometadatatool.dlc import get_odata_id
from eometadatatool.flags import is_extended_private_data, is_hidden, is_no_private
from eometadatatool.gdalinfo import run_gdalinfo
from eometadatatool.stac.framework.stac_asset import CloudOptimizedGeoTIFFAsset
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.utils import generate_product_uuid

_PLATFORM_DESIGNATOR = {
    'a': '2014-016A',
    'b': '2016-025A',
    'c': '2024-235A',
    'd': '2025-251A',
}


async def render(attr: dict[str, Any]) -> dict[str, Any]:
    item_path: str = attr['filepath']
    identifier: str = attr['identifier']

    extended_private_data = is_extended_private_data()
    odata = await get_odata_id(item_path, zipper=extended_private_data)
    od_attr = odata.attributes or {}

    product_type = 'CARD-COH6' if 'CARD-COH6' in identifier else 'CARD-COH12'

    pols = od_attr['polarisationChannels'].split('&')
    platform_letter = od_attr['platformSerialIdentifier'].lower()

    props: dict[str, Any] = {
        'datetime': odata.content_isodate['Start'],
        'start_datetime': odata.content_isodate['Start'],
        'end_datetime': odata.content_isodate['End'],
        'platform': f'sentinel-{od_attr["platformShortName"].rsplit("-", 1)[-1].lower()}{platform_letter}',
        'constellation': 'sentinel-1',
        'instruments': [od_attr['instrumentShortName'].lower()],
        'processing:level': 'L2',
        'product:type': product_type,
        'sar:frequency_band': 'C',
        'sar:center_frequency': 5.405,
        'sar:instrument_mode': od_attr['operationalMode'],
        'sar:polarizations': pols,
        'sar:observation_direction': 'right',
    }

    if facility := 'CloudFerro' if (odata.origin or '').upper() == 'CLOUDFERRO' else odata.origin:
        props['processing:facility'] = facility
    if processing_date := od_attr.get('processingDate'):
        props['processing:datetime'] = processing_date
    if processor_version := od_attr.get('processorVersion'):
        props['processing:software'] = {'CARD-COH processor': processor_version}
    if (datatake_id := od_attr.get('datatakeID')) is not None:
        props['eopf:datatake_id'] = str(datatake_id)

    designator = _PLATFORM_DESIGNATOR.get(platform_letter)
    has_sat_extension = False
    if designator:
        props['sat:platform_international_designator'] = designator
        has_sat_extension = True
        if orbit_direction := od_attr.get('orbitDirection'):
            props['sat:orbit_state'] = orbit_direction.lower()
        if (orbit_number := od_attr.get('orbitNumber')) is not None:
            props['sat:absolute_orbit'] = orbit_number
        if (relative_orbit := od_attr.get('relativeOrbitNumber')) is not None:
            props['sat:relative_orbit'] = relative_orbit

    if timeliness := od_attr.get('timeliness'):
        timeliness_map = {
            'NRT-10m': ('PT10M', 'NRT-10m'),
            'NRT-3h': ('PT3H', 'NRT-3h'),
            'Fast-24h': ('PT24H', 'Fast-24h'),
        }
        if mapped := timeliness_map.get(timeliness):
            props['product:timeliness'], props['product:timeliness_category'] = mapped

    private_flag = is_no_private()
    hidden_flag = is_hidden()
    if private_flag is False:
        props['_private'] = {}
        props['_private']['product_size'] = attr['private:product_size']
        props['_private']['product_uuid'] = generate_product_uuid(identifier)
        props['_private']['product_name'] = identifier
        props['_private']['visible'] = not hidden_flag
        if extended_private_data:
            props['_private']['brands'] = odata.zipper_data

    geom = from_geojson(orjson.dumps(odata.geo_footprint))
    coordinates = geom.wkt

    tif_name: str = next(iter(attr.get('asset:coh:name') or ()), f'{identifier}.tif')
    tif_path = f'{item_path}/{tif_name}'

    proj_code: str | None = None
    if gdalinfo_data := await run_gdalinfo(tif_path):
        gdalinfo_stac = orjson.loads(gdalinfo_data).get('stac', {})
        if epsg := gdalinfo_stac.get('proj:epsg'):
            proj_code = f'EPSG:{epsg}'

    bands = [
        {
            'name': pol.lower(),
            'description': f'{pol} interferometric coherence',
            'sar:polarizations': [pol],
        }
        for pol in pols
    ]

    asset_extra: dict[str, Any] = {
        'bands': bands,
        'nodata': 0.0,
        'data_type': 'float32',
    }
    if proj_code is not None:
        asset_extra['proj:code'] = proj_code

    assets = {
        'coherence': CloudOptimizedGeoTIFFAsset(
            path=tif_path,
            title='Interferometric coherence',
            description='Per-pixel interferometric coherence (0-1) between the two input SAR acquisitions, one band per polarization channel.',
            roles=('data',),
            checksum=attr.get(f'{tif_name}:checksum:MD5'),
            size=attr.get(f'{tif_name}:size'),
            extra=asset_extra,
        ),
    }

    collection = (
        'sentinel-1-card-coh6' if product_type == 'CARD-COH6' else 'sentinel-1-card-coh12'
    )

    item = STACItem(
        path=item_path,
        odata=odata,
        collection=collection,
        identifier=identifier,
        coordinates=coordinates,
        assets=assets,
        product_asset_name=None,
        extensions=(
            StacExtension.PROCESSING,
            StacExtension.PRODUCT,
            StacExtension.PROJECTION,
            StacExtension.SAR,
            *((StacExtension.SATELLITE,) if has_sat_extension else ()),
        ),
        extra=props,
    )

    return await item.generate()
