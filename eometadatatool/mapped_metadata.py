"""Metadata mapped from a scene's metafiles, aware of the metafiles that were missing."""

from collections.abc import Mapping
from typing import Any, Self

from eometadatatool.errors import MissingMetafileError


class MappedMetadata(dict[str, Any]):
    """Attributes of a scene.

    Looking up an attribute that a missing metafile should have provided raises
    :class:`MissingMetafileError` naming that metafile, instead of a bare ``KeyError``.
    """

    def __init__(
        self,
        data: Mapping[str, Any] = (),  # type: ignore[assignment]
        *,
        missing: Mapping[str, str] | None = None,
        mapping: str = '',
        scene: str = '',
    ) -> None:
        super().__init__(data)
        self.missing: dict[str, str] = dict(missing or {})  # attribute -> metafile
        self.mapping = mapping
        self.scene = scene

    def __missing__(self, key: str) -> Any:
        metafile = self.missing.get(key)
        if metafile is None:
            raise KeyError(key)
        raise MissingMetafileError(key, metafile, self.mapping, self.scene)

    def derive(self, data: Mapping[str, Any]) -> Self:
        """New attributes (e.g. plain values) that keep track of the same missing metafiles."""
        return type(self)(data, missing=self.missing, mapping=self.mapping, scene=self.scene)
