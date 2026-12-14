"""Exceptions raised while extracting metadata for STAC Items."""


class MissingMetafileError(KeyError):
    """An attribute is unavailable because the metafile its mapping reads it from was not found.

    A subclass of ``KeyError``: templates that treat the attribute as optional
    (``except KeyError``, ``.get()``) keep working.
    """

    def __init__(self, attribute: str, metafile: str, mapping: str, scene: str) -> None:
        super().__init__(attribute)
        self.attribute = attribute
        self.metafile = metafile
        self.mapping = mapping
        self.scene = scene

    def __reduce__(self):
        # Rebuild with all fields when the error is sent from a worker process
        return type(self), (self.attribute, self.metafile, self.mapping, self.scene)

    def __str__(self) -> str:
        return (
            f'Metafile {self.metafile!r} expected by mapping {self.mapping!r} '
            f'not found in {self.scene}; attribute {self.attribute!r} is unavailable'
        )


class MissingPublicationDateError(Exception):
    """The source has no publication date for the product (e.g. it is still HIDDEN).

    Templates that tolerate a missing OData record should propagate this error.
    """


class ODataNotFoundError(ValueError):
    """The source has no OData record for the product."""


class NoTemplateError(LookupError):
    """No STAC template handles the scene (e.g. non-COG Sentinel-1 GRD)."""


class ProductNotFoundError(FileNotFoundError):
    """The scene has no object, directory or file group on S3 (e.g. it was removed)."""

