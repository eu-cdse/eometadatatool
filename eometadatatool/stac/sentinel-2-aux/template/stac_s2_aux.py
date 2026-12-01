from pathlib import PurePath
from typing import Any

from eometadatatool.dlc import get_odata_id
from eometadatatool.flags import is_extended_private_data, is_hidden, is_no_private
from eometadatatool.stac.framework.stac_asset import EofProductAsset, STACAsset, TgzProductAsset
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.stac_link import TraceabilityLink
from eometadatatool.stac.framework.utils import ensure_iso_datetime


def _recognize_collection(scene_name: str) -> str:
    return f'sentinel-2-aux-{scene_name[13:19].lower()}'

async def render(attr: dict[str, Any]) -> dict[str, Any]:
    props: dict[str, Any] = {
        'datetime': ensure_iso_datetime(attr['beginningDateTime']),
        'start_datetime': ensure_iso_datetime(attr['beginningDateTime']),
        'end_datetime': ensure_iso_datetime(attr['endingDateTime']),
        'platform': (
            attr['platformShortName'] + attr['platformSerialIdentifier']
        ).lower(),
        'constellation': attr['platformShortName'].lower(),
        'instruments': [attr['instrumentShortName'].lower()],
        'product:type': attr['productType'],
        'processing:facility': attr['processingCenter'],
        'processing:datetime': ensure_iso_datetime(attr['processingDate']),
        'processing:version': attr['processorVersion'],
    }

    item_path: str = attr['filepath']

    extended_private_data = is_extended_private_data()
    odata = await get_odata_id(
        item_path.removesuffix('.tgz').removesuffix('.TGZ'),
        zipper=extended_private_data,
    )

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

    scene_name = PurePath(attr['filepath']).name
    collection = _recognize_collection(scene_name)

    if collection == 'sentinel-2-aux-ut1utc':
        props['processing:facility'] = scene_name[20:24].rstrip('_')

    if scene_name.endswith(('.tgz', '.TGZ')) or collection in (
        'sentinel-2-aux-proqua',
        'sentinel-2-aux-gnssrd',
    ):
        product_asset_cls = TgzProductAsset
    else:
        product_asset_cls = EofProductAsset

    item = STACItem(
        path=item_path,
        odata=odata,
        collection=collection,
        identifier=attr['identifier'].split('.', 1)[0],
        coordinates=attr.get('coordinates', {}),
        links=[
            TraceabilityLink(href=f'{odata.name}.zip'),
        ],
        assets=assets,
        product_asset_cls=product_asset_cls,
        extensions=(
            StacExtension.PROCESSING,
            StacExtension.PRODUCT,
        ),
        extra=props,
    )
    return await item.generate()
