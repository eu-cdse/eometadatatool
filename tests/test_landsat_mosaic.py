"""Landsat mosaic thumbnails must survive the complete template render."""

import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from eometadatatool.flags import configure_flags

_MISSION_DIR = (
    Path(__file__).resolve().parent.parent / 'eometadatatool/stac/landsat-mosaic'
)

template = importlib.import_module(
    'eometadatatool.stac.landsat-mosaic.template.stac_landsat_mosaic'
)


def scene_attributes(identifier, *, trailing_slash=False):
    year = identifier.split('_')[2]
    month = identifier.split('_')[3].split('-')[0]
    path = (
        f's3://eodata/Global-Mosaics/Landsat/OLM_SWA_ARD2/v1/'
        f'{year}/{month}/01/{identifier}'
    )
    filename = f'B03_{year}.tif'
    return {
        'identifier': identifier,
        'filename': identifier,
        'filepath': path + ('/' if trailing_slash else ''),
        's3_scene': SimpleNamespace(
            subkeys={
                filename: SimpleNamespace(
                    key_relative=filename,
                    path=Path(f'{path}/{filename}'),
                    size=1234,
                )
            }
        ),
    }


@pytest.mark.parametrize(
    ('tile', 'bbox'),
    [
        ('00N009E', [9, 0, 10, 1]),
        ('83N077W', [-78, 83, -77, 84]),
        ('33S018E', [18, -34, 19, -33]),
        ('55S068W', [-69, -56, -68, -55]),
    ],
)
@pytest.mark.parametrize('trailing_slash', [False, True])
async def test_render_includes_public_250px_thumbnail(
    monkeypatch, tile, bbox, trailing_slash
):
    identifier = f'Landsat_mosaic_2024_11-12_{tile}_V1.0.1'
    attr = scene_attributes(identifier, trailing_slash=trailing_slash)
    monkeypatch.setattr(template, 'get_odata_id', AsyncMock(return_value=None))
    with configure_flags(no_private=True):
        # Normalize tuples just as JSON output does.
        item = json.loads(json.dumps(await template.render(attr)))

    directory = attr['filepath'].rstrip('/') + '/'
    assert item['assets']['thumbnail'] == {
        'type': 'image/png',
        'title': 'Quicklook',
        'roles': ['thumbnail', 'overview'],
        'data_type': 'uint8',
        'proj:bbox': bbox,
        'proj:code': 'EPSG:4326',
        'proj:shape': [250, 250],
        'alternate:name': 'HTTPS',
        'href': (
            'https://thumbnails.dataspace.copernicus.eu/wms?SERVICE=WMS&VERSION=1.3.0'
            f'&REQUEST=GetMap&LAYERS={directory}&CRS=EPSG:4326'
            f'&BBOX={",".join(str(value) for value in bbox)}'
            '&WIDTH=250&HEIGHT=250&FORMAT=image/png&TRANSPARENT=false'
        ),
    }
    assert item['assets']['B03']['href'] == f'{directory}B03_2024.tif'
    assert item['bbox'] == bbox


@pytest.mark.parametrize(
    'identifier',
    [
        'Landsat_mosaic_1997_01-02_00N009E_V1.0.1',
        'Landsat_mosaic_2024_11-12_83N077W_V1.0.1',
    ],
)
async def test_rendered_thumbnail_matches_packaged_example(monkeypatch, identifier):
    example = json.loads((_MISSION_DIR / 'example' / f'{identifier}.json').read_text())
    collection = json.loads(
        (_MISSION_DIR / 'template/collection_landsat_mosaic.json').read_text()
    )
    monkeypatch.setattr(template, 'get_odata_id', AsyncMock(return_value=None))
    with configure_flags(no_private=True):
        item = json.loads(
            json.dumps(await template.render(scene_attributes(identifier)))
        )

    assert item['assets']['thumbnail'] == example['assets']['thumbnail']
    assert (
        item['assets']['thumbnail']['proj:shape']
        == collection['item_assets']['thumbnail']['proj:shape']
    )


async def test_invalid_tile_fails_before_odata_lookup(monkeypatch):
    attr = scene_attributes('Landsat_mosaic_2024_11-12_invalid_V1.0.1')
    odata_lookup = AsyncMock(return_value=None)
    monkeypatch.setattr(template, 'get_odata_id', odata_lookup)

    with (
        configure_flags(no_private=True),
        pytest.raises(ValueError, match='Cannot generate Landsat mosaic thumbnail'),
    ):
        await template.render(attr)

    odata_lookup.assert_not_awaited()
