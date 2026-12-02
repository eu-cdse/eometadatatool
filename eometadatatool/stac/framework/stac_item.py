import datetime
import logging
import posixpath
import re
from collections.abc import Collection, Mapping, MutableSet
from dataclasses import dataclass
from typing import Any

from dateutil import parser

from shapely import from_wkt

from eometadatatool._version import __version__
from eometadatatool.dlc import (
    ODataInfo,
)
from eometadatatool.flags import is_extended_private_data, is_no_private
from eometadatatool.geometry.pipeline import process_footprint
from eometadatatool.stac.framework.stac_asset import (
    ProductAsset,
    STACAsset,
    ThumbnailAsset,
)
from eometadatatool.stac.framework.odata_source import ODataSource
from eometadatatool.stac.framework.stac_extension import StacExtension
from eometadatatool.stac.framework.stac_link import STACLink, ZipperLink
from eometadatatool.stac.framework.utils import generate_product_uuid

logger = logging.getLogger(__name__)


@dataclass(kw_only=True, slots=True)
class STACItem:
    path: str
    """Path to the product/scene in the filesystem or S3."""

    odata: ODataInfo | None
    """OData information about the item."""

    collection: str
    """Collection name."""

    identifier: str
    """Item identifier."""

    coordinates: str | None = None
    """Geometry coordinates in WKT format."""

    links: Collection[STACLink] = ()
    """Links belonging to the item. A ZipperLink is generated automatically from `path`, unless `enclosure` is False."""

    assets: Mapping[str, STACAsset]
    """Assets belonging to the item."""

    product_asset_name: str | None = 'product'
    """Name of the automatically generated product asset. None to disable."""

    product_asset_cls: type[ProductAsset] = ProductAsset
    """Asset class used for the automatically generated product asset."""

    extensions: Collection[StacExtension] = ()
    """Additional STAC extensions implemented by this item."""

    extra: Mapping[str, Any]
    """Additional properties."""

    eopf: bool = True
    """Whether to include EOPF properties and extension."""

    enclosure: bool | None = None
    """Whether to link the source folder (rel `enclosure`); default yes. Without it, the path goes into `_private.source_path`."""

    odata_source: ODataSource | None = None
    """What is known about the products in OData. If set, it decides on `odata`, `enclosure` and the HTTPS (Zipper) links."""

    def __post_init__(self) -> None:
        if self.odata_source is not None and (
            self.odata is not None or self.enclosure is not None
        ):
            raise ValueError('odata_source decides odata and enclosure, set neither')

    async def generate(self) -> dict[str, Any]:
        if self.odata_source is not None:
            self.odata = await self.odata_source.lookup(self.path)
            self.enclosure = self.odata is not None
            if self.odata is not None:
                for asset in self.assets.values():
                    # Thumbnails keep their own public link
                    if not isinstance(asset, ThumbnailAsset):
                        asset.https_href = asset.https_href or 'zipper'

        footprint = (
            process_footprint(from_wkt(self.coordinates)) if self.coordinates
            else None
        )

        extensions = {
            StacExtension.AUTHENTICATION,
            StacExtension.STORAGE,
            StacExtension.TIMESTAMP,
            StacExtension.PROCESSING,
            *self.extensions,
        }

        props: dict[str, Any] = {}

        if self.odata:
            timestamps = (
                ('created', self.odata.created_isodate),
                ('updated', self.odata.updated_isodate),
                ('published', self.odata.published_isodate),
            )
            if self.eopf:
                timestamps += (('eopf:origin_datetime', self.odata.created_isodate),)

            props.update(
                (k, v) for k, v in timestamps if not v.startswith('1970-01-01T00:00:00')
            )

        if self.eopf and 'eopf:origin_datetime' in props:
            extensions.add(StacExtension.EOPF)

        props.update({
            'auth:schemes': {
                's3': {
                    'type': 's3',
                },
            },
            'storage:schemes': {
                'cdse-s3': {
                    'title': 'Copernicus Data Space Ecosystem S3',
                    'description': 'This endpoint provides access to EO data which is stored on the object storage of both CloudFerro Cloud and OpenTelekom Cloud (OTC). See the [documentation](https://documentation.dataspace.copernicus.eu/APIs/S3.html) for more information, including how to get credentials.',
                    'platform': 'https://eodata.dataspace.copernicus.eu',
                    'requester_pays': False,
                    'type': 'custom-s3',
                    'class': 'hot',
                },
                'creodias-s3': {
                    'title': 'CREODIAS S3',
                    'description': 'Comprehensive Earth Observation Data (EODATA) archive offered by CREODIAS as a commercial part of CDSE, designed to provide users with access to a vast repository of satellite data without predefined quota limits.',
                    'platform': 'https://eodata.cloudferro.com',
                    'requester_pays': True,
                    'type': 'custom-s3',
                    'class': 'hot',
                },
            },
            **self.extra,
        })

        if self.odata:
            props['auth:schemes']['oidc'] = {
                'type': 'openIdConnect',
                'openIdConnectUrl': 'https://identity.dataspace.copernicus.eu/auth/realms/CDSE/.well-known/openid-configuration',
            }

        props.update(self.extra)

        if is_no_private():
            props.pop('_private', None)

        if 'processing:software' not in props:
            props['processing:software'] = {'eometadatatool': __version__}
        else:
            props['processing:software']['eometadatatool'] = __version__

        if 'processing:facility' not in props and self.odata and self.odata.origin:
            props['processing:facility'] = self.odata.origin

        # Remove invalid values for relative orbit numbers, especially 0
        if 'sat:relative_orbit' in props and not (props['sat:relative_orbit'] >= 1):
            del props['sat:relative_orbit']

        assets: dict[str, dict] = {
            k: await asset.generate(self.odata, extensions, props)
            for k, asset in self.assets.items()
        }
        if self.product_asset_name is not None and self.odata:
            assert self.product_asset_name not in assets, (
                'product asset is managed automatically'
            )
            assets[self.product_asset_name] = await self.product_asset_cls(
                path=self.path
            ).generate(self.odata, extensions)

        if 'start_datetime' not in props and props['datetime']:
            props['start_datetime'] = props['datetime']

        if 'end_datetime' not in props and props['datetime']:
            props['end_datetime'] = props['datetime']

        if parser.isoparse(props['end_datetime']) < parser.isoparse(props['start_datetime']):
            logger.warning('start_datetime value is past end_datetime value, defaulting to datetime value')
            props['start_datetime'] = props['datetime']
            props['end_datetime'] = props['datetime']

        if parser.isoparse(props['datetime']) < parser.isoparse(props['start_datetime']) or parser.isoparse(props['datetime']) > parser.isoparse(props['end_datetime']):
            logger.warning('datetime value falls outside of range ("start_datetime", "end_datetime"), defaulting to midpoint')
            midpoint = parser.isoparse(props['start_datetime']) + (parser.isoparse(props['end_datetime']) - parser.isoparse(props['start_datetime'])) / 2
            props['datetime'] = midpoint.strftime('%Y-%m-%dT%H:%M:%S.%fZ')

        if self.enclosure is False and not is_no_private():
            props.setdefault('_private', {})['source_path'] = self.path

        # A record found via odata_source is unknown to the template, so set its values here
        if self.odata_source and self.odata and '_private' in props:
            props['_private']['product_uuid'] = self.odata.id
            props['_private']['product_name'] = self.odata.name
            if is_extended_private_data():
                props['_private']['brands'] = self.odata.zipper_data

        if not is_no_private() and self.odata is None and '_private' in props:
            private = props['_private']
            name = posixpath.basename(self.path.rstrip('/'))
            private['product_name'] = name
            private['product_uuid'] = private.get('product_uuid') or generate_product_uuid(name)
            private['brands'] = {
                'd1824fef-8cf8-2125-3788-e75e9075bfe3': {
                    'status': 'ONLINE',
                    'eviction_date': '2262-04-11T23:47:16.854775Z',
                    'assets': [],
                    'locations': [],
                }
            }
            private['odata_attributes'] = {}

        links = [link.generate() for link in self.links]
        if self.enclosure is not False:
            links.insert(0, ZipperLink(href=self.path).generate())

        props['expires'] = datetime.datetime(
            2262, 1, 1, 0, 0, 0, tzinfo=datetime.UTC
        ).strftime('%Y-%m-%dT%H:%M:%S.%fZ')

        return {
            'type': 'Feature',
            'stac_version': '1.1.0',
            'collection': self.collection,
            'id': self.identifier,
            'properties': props,
        **(
            {'bbox': footprint[0], 'geometry': footprint[1].__geo_interface__}
            if footprint is not None
            else {'geometry': None}
        ),
            'links': links,
            'assets': assets,
            'stac_extensions': sorted(extensions),
        }

    @staticmethod
    def from_mgrs(mgrs: str, extensions: MutableSet[StacExtension]) -> dict[str, str]:
        # Extract UTM zone number and latitude band
        match = re.match(r'^(\d{1,2})([C-X])', mgrs)
        if not match:
            raise ValueError('Invalid MGRS format')

        utm_zone = int(match.group(1))  # Extract UTM zone number
        lat_band = match.group(2)  # Extract latitude band

        # Determine the hemisphere
        if lat_band >= 'N':
            epsg_code = 32600 + utm_zone  # Northern Hemisphere
        else:
            epsg_code = 32700 + utm_zone  # Southern Hemisphere

        extensions.add(StacExtension.GRID)
        extensions.add(StacExtension.PROJECTION)
        return {
            'grid:code': f'MGRS-{mgrs}',
            'proj:code': f'EPSG:{epsg_code}',
        }
