from typing import Any

from eometadatatool.flags import is_extended_private_data, is_hidden, is_no_private
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.stac_asset import (
    STACAsset,
)
from eometadatatool.dlc import get_odata_id

async def render(attr: dict[str, Any]) -> dict[str, Any]:
    props = {
        'datetime': attr['beginningDateTime'],
        'start_datetime': attr['beginningDateTime'],
        'end_datetime': attr['endingDateTime'],
        'platform': f'sentinel-2{attr["platformSerialIdentifier"].lower()}',
        'constellation': attr['platformShortName'].lower(),
        'instruments': [attr['instrumentShortName'].lower()],
        'processing:level': 'L1',
        'processing:facility': attr['processingCenter'],
        'processing:datetime': attr['processingDate'],
        'processing:version': attr['processorVersion'],
        'product:type': attr['productType'],
        'product:quality_status': attr['qualityStatus'].lower(),
        'eo:cloud_cover': round(attr['cloudCover'], 2),
        'sat:orbit_state': attr['orbitDirection'].lower(),
        'sat:relative_orbit': attr['relativeOrbitNumber'],
        'sat:absolute_orbit': attr['orbitNumber'],
        'sat:platform_international_designator': {
            'A': '2015-028A',
            'B': '2017-013A',
            'C': '2024-157A',
        }.get(attr['platformSerialIdentifier']),
        'view:sun_azimuth': attr['sunAzimuth'],
        'view:sun_elevation': attr['sunElevation'],
        'eopf:datastrip_id': attr['datastripId'],
        'eopf:datatake_id': attr['productGroupId'],
        'eopf:instrument_mode': attr['operationalMode'],
    }

    item_path: str = attr['filepath']

    extended_private_data = is_extended_private_data()
    odata = await get_odata_id(item_path[:-4], zipper=extended_private_data)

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

    assets: dict[str, STACAsset] = {}

    item = STACItem(
        path=item_path,
        odata=odata,
        collection='sentinel-2-l1b-ds',
        identifier=attr['identifier'][:-4],
        coordinates=attr['coordinates'],
        product_asset_name='Product',
        assets=assets,
        extensions=(
            StacExtension.EO,
            StacExtension.SATELLITE,
            StacExtension.VIEW,
            StacExtension.PRODUCT,
            StacExtension.EOPF,
        ),
        extra=props,
    )

    return await item.generate()
