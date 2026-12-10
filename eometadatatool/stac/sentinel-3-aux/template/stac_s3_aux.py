from pathlib import PurePath
from typing import Any

from eometadatatool.dlc import get_odata_id
from eometadatatool.flags import is_extended_private_data, is_hidden, is_no_private
from eometadatatool.stac.framework.stac_asset import (
    EofProductAsset,
    GzipProductAsset,
    ProductAsset,
    STACAsset,
    TgzProductAsset,
)
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.stac_link import TraceabilityLink
from eometadatatool.stac.framework.utils import ensure_iso_datetime

_ODATA_ATTRIBUTES: dict[str, tuple[str, ...]] = {
    'sentinel-3-aux-comb': (
        'timeliness',
        'processorName',
        'processingDate',
        'processorVersion',
        'baselineCollection',
    ),
    'sentinel-3-aux-gnssrd': ('processorName', 'baselineCollection'),
    'sentinel-3-aux-moeorb': ('timeliness', 'processorName', 'baselineCollection'),
    'sentinel-3-aux-poeorb': ('timeliness', 'processorName', 'baselineCollection'),
    'sentinel-3-aux-prcptf': ('timeliness', 'processorName', 'baselineCollection'),
    'sentinel-3-aux-proqua': ('timeliness', 'processorName', 'baselineCollection'),
    'sentinel-3-aux-mdo': ('baselineCollection',),
    'sentinel-3-aux-poe': ('baselineCollection',),
    'sentinel-3-aux-roe': ('baselineCollection',),
}


def _recognize_collection(scene_name: str) -> str:
    if scene_name[9:13] == 'AUX_':
        suffix = scene_name[13:19].strip('_').lower()
    elif scene_name[4:9] == 'SR___':
        suffix = scene_name[9:15].removesuffix('_AX').strip('_').lower()
    else:
        suffix = scene_name[3:7].lower()
    return f'sentinel-3-aux-{suffix}'


async def render(attr: dict[str, Any]) -> dict[str, Any]:
    scene_name = PurePath(attr['filepath']).name
    collection = _recognize_collection(scene_name)

    if collection == 'sentinel-3-aux-comb':
        platform_serial = scene_name[2]
    else:
        platform_serial = attr['platformSerialIdentifier']

    props: dict[str, Any] = {
        'datetime': ensure_iso_datetime(attr['beginningDateTime']),
        'start_datetime': ensure_iso_datetime(attr['beginningDateTime']),
        'end_datetime': ensure_iso_datetime(attr['endingDateTime']),
        'platform': (attr['platformShortName'] + platform_serial).lower(),
        'constellation': attr['platformShortName'].lower(),
        'instruments': [attr['instrumentShortName'].lower()],
        'product:type': attr['productType'],
    }
    if facility := (
        attr.get('processingFacilityName') or attr.get('processingCenter')
    ):
        props['processing:facility'] = facility
    if processing_date := attr.get('processingDate'):
        props['processing:datetime'] = ensure_iso_datetime(processing_date)
    if processor_version := attr.get('processorVersion'):
        props['processing:version'] = processor_version
    if collection == 'sentinel-3-aux-roe':
        props['processing:software'] = {
            attr['processorName']: attr['processorVersion']
        }
    if scene_name[4:9] == 'SR___':
        props['product:timeliness_category'] = scene_name[88:90]

    item_path: str = attr['filepath']

    extended_private_data = is_extended_private_data()
    odata = await get_odata_id(
        item_path.removesuffix('.tgz').removesuffix('.TGZ').removesuffix('.zip'),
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

        od_attr = odata.attributes or {}
        props['_private']['odata_attributes'] = {
            k: od_attr[k] for k in _ODATA_ATTRIBUTES[collection] if k in od_attr
        }

    assets: dict[str, STACAsset] = {}

    product_asset_cls: type[ProductAsset]
    if scene_name.endswith(('.tgz', '.TGZ')) or collection in (
        'sentinel-3-aux-gnssrd',
        'sentinel-3-aux-proqua',
    ):
        product_asset_cls = TgzProductAsset
    elif scene_name.endswith('.zip'):
        product_asset_cls = ProductAsset
    elif scene_name.endswith('.gz'):
        product_asset_cls = GzipProductAsset
    else:
        product_asset_cls = EofProductAsset

    item = STACItem(
        path=item_path,
        odata=odata,
        collection=collection,
        identifier=attr['identifier'].split('.', 1)[0],
        coordinates=attr.get('coordinates', {}),
        links=[
            TraceabilityLink(href=scene_name),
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
