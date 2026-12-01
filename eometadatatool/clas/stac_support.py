import importlib
from pathlib import Path

from eometadatatool.clas.collection_name import _copdem_cog_collection, _s6_collection
from eometadatatool.clas.mapping import _get_mapping_resources, get_mapping_name
from eometadatatool.clas.product_type import get_product_type
from eometadatatool.clas.template import detect_template_name
from eometadatatool.custom_types import TemplateName
from eometadatatool.renderers.python_render import _get_template_modules


def is_stac_supported(scene: str | Path) -> bool:
    """Check whether a STAC item can be rendered for the scene from its path."""
    scene = Path(scene)
    try:
        product_type = get_product_type(scene)
    except ValueError:
        return False

    template = detect_template_name(scene, product_type=product_type)
    if template is None:
        return False
    module_name = _get_template_modules().get(TemplateName(f'{template}.py'))
    if module_name is None:
        return False

    try:
        mapping = get_mapping_name(scene)
    except KeyError:
        return False
    if mapping not in _get_mapping_resources():
        return False

    module = importlib.import_module(module_name)
    name = scene.name
    match template:
        case 'stac_modis':
            product = name.split('.', 1)[0]
            return product in module.PT_BASE_TO_GSD and product in module.MODIS_BANDS
        case 'stac_clms_landcover_landuse':
            try:
                module.get_config(name)
            except KeyError:
                return False
        case 'stac_clms':
            path = 's3://' + scene.as_posix().removeprefix('s3:/').lstrip('/')
            try:
                _, config = module.identify_product(path, module.PROD_MAP)
            except IndexError:
                return False
            return module.identify_type(name) is not None and config is not None
        case 'stac_clms_st':
            return name.split('.', 1)[0].rsplit('_', 1)[-1] in {'PPI', 'QFLAG'}
        case 'stac_clms_vpp':
            parameter = name.split('.', 1)[0].rsplit('_', 1)[-1]
            return parameter == 'QFLAG' or parameter in module.PARAMS
        case 'stac_dop20_de_th':
            match = module._NAME.fullmatch(name)
            return match is not None and match['bands'] in module._BANDS
        case 'stac_s6':
            return _s6_collection(scene) is not None
        case 'stac_copdem_cog':
            return _copdem_cog_collection(scene) is not None
    return True
