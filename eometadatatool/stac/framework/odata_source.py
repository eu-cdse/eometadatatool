from dataclasses import dataclass

from eometadatatool.dlc import ODataInfo, find_odata_id


@dataclass(frozen=True, kw_only=True)
class ODataSource:
    indexed: bool
    """Whether the products have a record in the OData catalogue of the platform."""

    restricted: bool = False
    """Whether the records are only visible with a login."""

    own_folder: bool = True
    """Whether each product has its own folder, which Zipper downloads and the enclosure link need."""

    collection: str | None = None
    """OData collection name, if it differs from the upper-cased first folder of the S3 path."""

    async def lookup(self, path: str) -> ODataInfo | None:
        if not (self.indexed and self.own_folder):
            return None
        # A differing collection name can't be derived from the path, so don't filter on it
        return await find_odata_id(path, omit_collection=self.collection is not None)


NOT_IN_ODATA = ODataSource(indexed=False)
