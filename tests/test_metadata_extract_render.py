from pathlib import Path

import orjson
import pytest

from eometadatatool import metadata_extract
from eometadatatool.errors import NoTemplateError

# A non-COG GRD product: detect_template_name() deliberately returns None for it
# (the GRD template only emits COG assets).
_GRD_SCENE = Path(
    's3://eodata/Sentinel-1/SAR/IW_GRDH_1S/2026/05/27/'
    'S1A_IW_GRDH_1SDV_20260527T231024_20260527T231049_064709_0826FE_106B.SAFE'
)


def _patch_extract(monkeypatch):
    async def fake_extract(scene, **_):
        # raw metadata carries non-JSON values such as S3Path objects
        return scene, {'ProductType': {'Value': 'IW_GRDH_1S'}, 'scene': object()}

    monkeypatch.setattr(metadata_extract, 'extract', fake_extract)


async def _render(scene: Path, **kwargs):
    defaults = {
        'parsed_odata_response': None,
        'template': None,
        'gdalinfo': False,
        'out_pattern': '{name}',
        'sequential': True,
        'minify': True,
    }
    return await metadata_extract._extract_and_render(scene=scene, **(defaults | kwargs))


async def test_scene_without_template_fails_instead_of_returning_raw_metadata(monkeypatch):
    _patch_extract(monkeypatch)
    with pytest.raises(NoTemplateError, match='S1A_IW_GRDH_1SDV_20260527T231024'):
        await _render(_GRD_SCENE)


async def test_scene_without_template_fails_when_printing_minified_json(monkeypatch):
    _patch_extract(monkeypatch)
    with pytest.raises(NoTemplateError):
        await _render(_GRD_SCENE, out_pattern=None)


async def test_template_off_still_returns_raw_metadata(monkeypatch):
    _patch_extract(monkeypatch)

    async def fake_render_template(scene, template, metadata):
        assert template == 'off'
        return {'raw': True}

    monkeypatch.setattr(metadata_extract, 'render_template', fake_render_template)
    assert orjson.dumps(await _render(_GRD_SCENE, template='off')) == b'{"raw":true}'
