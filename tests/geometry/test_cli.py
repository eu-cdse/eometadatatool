from typing import TYPE_CHECKING, Any

import orjson
import pytest
from shapely import MultiPolygon, Polygon, is_valid
from shapely.geometry import shape

from eometadatatool.geometry.normalize import normalize_geometry
from eometadatatool.geometry.pipeline import process_footprint
from eometadatatool.geometry_cli import _Options, run_geometry

if TYPE_CHECKING:
    from pathlib import Path

# Raw footprint crossing the antimeridian, as a naive generator would emit it
_ANTIMERIDIAN = Polygon([(170, 10), (-170, 10), (-170, 20), (170, 20), (170, 10)])


def _item(item_id: str, geometry: Any) -> dict[str, Any]:
    return {
        'type': 'Feature',
        'stac_version': '1.1.0',
        'id': item_id,
        'bbox': [-180, -90, 180, 90],
        'geometry': geometry,
        'properties': {'datetime': '2025-01-01T00:00:00Z'},
        'links': [],
        'assets': {},
    }


def _write(path: Path, doc: Any) -> Path:
    path.write_bytes(orjson.dumps(doc))
    return path


def _assert_fixed(item: dict[str, Any]) -> None:
    geom = shape(item['geometry'])
    assert isinstance(geom, MultiPolygon)
    assert is_valid(geom)
    assert item['bbox'] == pytest.approx(geom.bounds)
    assert item['bbox'][2] - item['bbox'][0] > 300  # split at the antimeridian


def test_process_footprint_bbox_from_normalized() -> None:
    bbox, geom = process_footprint(_ANTIMERIDIAN)
    assert bbox == normalize_geometry(_ANTIMERIDIAN).bounds
    assert isinstance(geom, MultiPolygon)


def test_single_item_to_out_dir(tmp_path: Path) -> None:
    src = _write(tmp_path / 'item.json', _item('a', _ANTIMERIDIAN.__geo_interface__))
    out_dir = tmp_path / 'out'
    (result,) = run_geometry([src], out_dir=out_dir)
    assert (result.items, result.failed, result.error) == (1, 0, None)
    _assert_fixed(orjson.loads((out_dir / 'item.json').read_bytes()))
    # input untouched
    assert orjson.loads(src.read_bytes())['bbox'] == [-180, -90, 180, 90]


def test_feature_collection_in_place(tmp_path: Path) -> None:
    src = _write(
        tmp_path / 'fc.json',
        {
            'type': 'FeatureCollection',
            'features': [
                _item('a', _ANTIMERIDIAN.__geo_interface__),
                _item('b', _ANTIMERIDIAN.__geo_interface__),
            ],
        },
    )
    (result,) = run_geometry([src], in_place=True)
    assert result.items == 2
    for item in orjson.loads(src.read_bytes())['features']:
        _assert_fixed(item)


def test_ndjson_stdout(tmp_path: Path) -> None:
    src = tmp_path / 'items.ndjson'
    src.write_bytes(
        b''.join(
            orjson.dumps(_item(i, _ANTIMERIDIAN.__geo_interface__)) + b'\n'
            for i in ('a', 'b', 'c')
        )
    )
    (result,) = run_geometry([src])
    assert result.output is not None
    lines = result.output.splitlines()
    assert len(lines) == 3
    for line in lines:
        _assert_fixed(orjson.loads(line))


def test_unsupported_geometries_left_unchanged(tmp_path: Path) -> None:
    point = {'type': 'Point', 'coordinates': [10.0, 20.0]}
    src = _write(
        tmp_path / 'fc.json',
        {
            'type': 'FeatureCollection',
            'features': [_item('point', point), _item('null', None)],
        },
    )
    (result,) = run_geometry([src])
    assert (result.items, result.failed) == (2, 0)
    assert result.output is not None
    features = orjson.loads(result.output)['features']
    assert features[0]['geometry'] == point
    assert features[0]['bbox'] == [-180, -90, 180, 90]
    assert features[1]['geometry'] is None


def test_directory_skips_collections(tmp_path: Path) -> None:
    src_dir = tmp_path / 'src'
    (src_dir / 'sub').mkdir(parents=True)
    _write(src_dir / 'sub' / 'item.json', _item('a', _ANTIMERIDIAN.__geo_interface__))
    _write(src_dir / 'collection.json', {'type': 'Collection', 'id': 'c'})
    out_dir = tmp_path / 'out'
    results = run_geometry([src_dir], out_dir=out_dir, options=_Options(simplify=False))
    assert all(r.error is None for r in results)
    assert sorted(
        p.relative_to(out_dir).as_posix() for p in out_dir.rglob('*.json')
    ) == ['sub/item.json']


def test_invalid_item_counts_as_failure(tmp_path: Path) -> None:
    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])
    src = _write(tmp_path / 'item.json', _item('bowtie', bowtie.__geo_interface__))
    (result,) = run_geometry([src], options=_Options(strict=True))
    assert (result.items, result.failed) == (1, 1)


def test_multiple_files_require_destination(tmp_path: Path) -> None:
    a = _write(tmp_path / 'a.json', _item('a', None))
    b = _write(tmp_path / 'b.json', _item('b', None))
    with pytest.raises(ValueError, match='--in-place or --out-dir'):
        run_geometry([a, b])


def test_out_dir_collision(tmp_path: Path) -> None:
    (tmp_path / 'x').mkdir()
    (tmp_path / 'y').mkdir()
    a = _write(tmp_path / 'x' / 'item.json', _item('a', None))
    b = _write(tmp_path / 'y' / 'item.json', _item('b', None))
    with pytest.raises(ValueError, match='collision'):
        run_geometry([a, b], out_dir=tmp_path / 'out')
