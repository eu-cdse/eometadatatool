import csv
import io
import re
from collections.abc import Mapping
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from typing import Any

from pyproj import Transformer

from eometadatatool.flags import is_hidden, is_no_private
from eometadatatool.metafile_loader import get_s3_fs
from eometadatatool.stac.framework.odata_source import NOT_IN_ODATA
from eometadatatool.stac.framework.ortho import ortho_properties
from eometadatatool.stac.framework.stac_asset import GeoTIFFAsset, STACAsset
from eometadatatool.stac.framework.stac_bands import DOP_RGBI_Bands
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_item import STACItem
from eometadatatool.stac.framework.utils import generate_product_uuid

_NAME = re.compile(r'^dop_th_(?P<east>\d{6})_(?P<north>\d{7})_(?P<bands>rgbi|rgb|pan)$')
_BANDS = {'rgbi': ('red', 'green', 'blue', 'nir'), 'rgb': ('red', 'green', 'blue')}
_DATE_TABLE = 'befliegungsdaten_shape_overview/*_utm.csv'


@lru_cache(maxsize=4)
def _cells(folder: str) -> Mapping[str, Mapping[str, str]]:
    # Per 1 km cell (NAME, e.g. 32_561_5609): flight date ERFASSUNG (DD.MM.YYYY), BEZUG (bDOM/DGM), flight BILDFLUG
    if folder.startswith('s3://'):
        fs = get_s3_fs()
        paths = sorted(fs.glob(f'{folder.removeprefix("s3://")}/{_DATE_TABLE}'))
        if not paths:
            raise FileNotFoundError(f'No flight date table in {folder}')
        text = fs.cat_file(paths[-1]).decode('utf-8')
    else:
        paths = sorted(Path(folder).glob(_DATE_TABLE))
        if not paths:
            raise FileNotFoundError(f'No flight date table in {folder}')
        text = paths[-1].read_text(encoding='utf-8')
    return {
        row['NAME']: row
        for row in csv.DictReader(io.StringIO(text), delimiter=';')
        if row.get('NAME') and row.get('ERFASSUNG')
    }


def _file(attr: Mapping[str, Any], name: str) -> dict[str, Any]:
    return {
        'path': f'{attr["filedir"]}/{name}',
        'checksum': attr.get(f'{name}:checksum'),
        'size': attr.get(f'{name}:size'),
    }


async def render(attr: dict[str, Any]) -> dict[str, Any]:
    name: str = attr['filename']
    if (match := _NAME.fullmatch(name)) is None:
        raise ValueError(f'Unsupported tile {name!r}')
    if (band_names := _BANDS.get(match['bands'])) is None:
        raise ValueError(f'Unsupported bands {match["bands"]!r}')

    # Raster bounds from the header: the size of the mosaics varies at the border
    transform: list[float] = attr['transform']
    width, height = attr['width'], attr['height']
    west, north = transform[2], transform[5]
    east, south = west + width * transform[0], north + height * transform[4]
    epsg = attr['epsg']
    to_wgs84 = Transformer.from_crs(f'EPSG:{epsg}', 'EPSG:4326', always_xy=True)
    corners = [
        to_wgs84.transform(x, y)
        for x, y in ((west, south), (east, south), (east, north), (west, north))
    ]
    coordinates = (
        'POLYGON(('
        + ', '.join(f'{lon} {lat}' for lon, lat in [*corners, corners[0]])
        + '))'
    )

    # The 1 km cells of the mosaic; cells filled with 255 are not in the table
    table = _cells(attr['filedir'].rstrip('/'))
    cells = [
        table[key]
        for e in range(round(west) // 1000, round(east) // 1000)
        for n in range(round(south) // 1000, round(north) // 1000)
        if (key := f'32_{e}_{n}') in table
    ]
    if not cells:
        raise ValueError(f'No flight dates for {name!r}')
    cell_dates = [datetime.strptime(c['ERFASSUNG'], '%d.%m.%Y').date() for c in cells]  # noqa: DTZ007
    start, end = min(cell_dates), max(cell_dates)
    flights = {c['BILDFLUG'] for c in cells if c.get('BILDFLUG')}

    grid = {'proj:shape': [height, width], 'proj:transform': transform}
    props: dict[str, Any] = {
        'datetime': f'{start}T00:00:00.000000Z',
        'start_datetime': f'{start}T00:00:00.000000Z',
        'end_datetime': f'{end}T23:59:59.999999Z',
        'gsd': 0.2,
        'processing:level': 'L1',
        'product:type': f'de_th_dop20{match["bands"]}',
        'proj:code': f'EPSG:{epsg}',
        **ortho_properties(c.get('BEZUG') for c in cells),
    }
    # A mosaic of cells from several flights has no single mission
    if len(flights) == 1:
        props['mission'] = flights.pop()

    assets: dict[str, STACAsset] = {
        'data': GeoTIFFAsset(
            **_file(attr, f'{name}.tif'),
            title='Orthophoto - 0.2m',
            roles=('data',),
            https_href=None,
            extra={
                'bands': [dict(DOP_RGBI_Bands[b]) for b in band_names],
                'data_type': 'uint8',
                'nodata': 255,
                **grid,
            },
        ),
    }
    if f'{name}.tfw:size' in attr:
        assets['georeferencing_metadata'] = STACAsset(
            **_file(attr, f'{name}.tfw'),
            media_type='text/plain',
            title='World file',
            roles=('metadata',),
            https_href=None,
        )

    if is_no_private() is False:
        props['_private'] = {}
        props['_private']['product_size'] = attr['private:product_size']
        props['_private']['product_uuid'] = generate_product_uuid(name)
        props['_private']['product_name'] = name
        props['_private']['visible'] = not is_hidden()

    item = STACItem(
        path=attr['filepath'],
        odata=None,
        odata_source=NOT_IN_ODATA,
        collection='dop20-de-th',
        identifier=name,
        coordinates=coordinates,
        assets=assets,
        product_asset_name=None,
        extensions={
            StacExtension.EO,
            StacExtension.ORTHO,
            StacExtension.PROCESSING,
            StacExtension.PRODUCT,
            StacExtension.PROJECTION,
        },
        extra=props,
        eopf=False,
    )
    return await item.generate()
