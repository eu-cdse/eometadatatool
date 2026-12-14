import pytest

from eometadatatool.dlc import get_odata_id
from eometadatatool.errors import MissingPublicationDateError
from eometadatatool.odata_response import configure_odata_response

NAME = 'S5P_NRTI_L2__NO2____20261209T051052_20261209T051552_47440_03_030000_20261209T055601.nc'


def _odata(publication_date):
    return {
        'Id': 'id-1',
        'Name': NAME,
        'ContentLength': 1,
        'OriginDate': '2026-12-09T05:56:01Z',
        'ModificationDate': '2026-12-09T06:08:25Z',
        'PublicationDate': publication_date,
        'Attributes': [],
    }


async def test_product_not_yet_published_in_source_raises():
    # HIDDEN products have no publication date in the catalogue yet
    with configure_odata_response(_odata(None)):
        with pytest.raises(MissingPublicationDateError, match=f"Missing publication date in source for '{NAME}'"):
            await get_odata_id(f's3://eodata/Sentinel-5P/{NAME}')


async def test_published_product_keeps_its_publication_date():
    with configure_odata_response(_odata('2026-12-09T07:00:00Z')):
        info = await get_odata_id(f's3://eodata/Sentinel-5P/{NAME}')
    assert info.published_isodate == '2026-12-09T07:00:00Z'
