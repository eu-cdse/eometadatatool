from collections.abc import Iterable

# AdV product standard for digital orthophotos (PQS DOP): Bezugsflaeche and Belaubungszustand per tile
_ELEVATION_MODELS = {
    'bDOM': 'surface',
    'DOM': 'surface',
    'ATKIS-DGM': 'terrain',
    'DGM': 'terrain',
}
# Belaubungszustand 0 means no information
_LEAF_STATES = {'1': 'leaf-off', '2': 'partial', '3': 'leaf-on'}


def elevation_model(values: Iterable[str | None]) -> list[str]:
    return sorted({
        model
        for value in values
        if value and (model := _ELEVATION_MODELS.get(value.strip()))
    })


def leaf_state(values: Iterable[str | None]) -> list[str]:
    states = {_LEAF_STATES.get((value or '').strip(), 'unknown') for value in values}
    # 'unknown' can't be combined with known states
    return sorted(states - {'unknown'}) or ['unknown']


def ortho_properties(
    elevation_models: Iterable[str | None], leaf_states: Iterable[str | None] = ()
) -> dict[str, list[str]]:
    props = {'ortho:leaf_state': leaf_state(leaf_states)}
    if models := elevation_model(elevation_models):
        props['ortho:elevation_model'] = models
    return props
