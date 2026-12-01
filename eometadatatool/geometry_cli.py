#!/usr/bin/env python3
"""Re-run the geometry pipeline on already generated STAC items.

Each item's ``geometry`` is normalized (antimeridian/pole handling, clamping,
orientation, validity), simplified and densified exactly as during
``metadata_extract``, and ``bbox`` is recomputed from the normalized footprint.
"""

import logging
import sys
from argparse import ArgumentParser
from concurrent.futures import ProcessPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal, NamedTuple

import orjson
from rich_argparse import ArgumentDefaultsRichHelpFormatter
from shapely import MultiPolygon, Polygon
from shapely.geometry import shape

from eometadatatool.flags import configure_flags
from eometadatatool.geometry.pipeline import process_footprint
from eometadatatool.geometry.simplify import DEFAULT_SIMPLIFY_CONFIG, SimplifyConfig
from eometadatatool.logging_conf import configure_logging

if TYPE_CHECKING:
    from collections.abc import Iterable, Iterator

_NDJSON_SUFFIXES = frozenset(('.ndjson', '.jsonl', '.geojsonl'))
_JSON_SUFFIXES = frozenset(('.json', '.geojson', *_NDJSON_SUFFIXES))


@dataclass(frozen=True, slots=True)
class _Options:
    simplify: bool = True
    simplify_config: SimplifyConfig = DEFAULT_SIMPLIFY_CONFIG
    strict: bool = False
    minify: bool = False


class _Job(NamedTuple):
    src: Path
    dest: Path | None
    """Output path; None to return the output instead of writing it."""


class _Result(NamedTuple):
    src: Path
    items: int
    failed: int
    output: bytes | None = None
    error: Exception | None = None


def _iter_features(doc: Any) -> Iterator[dict[str, Any]]:
    """Yield STAC items; other documents (e.g. collections) yield nothing."""
    if isinstance(doc, list):
        for d in doc:
            yield from _iter_features(d)
    elif isinstance(doc, dict):
        if doc.get('type') == 'FeatureCollection':
            yield from doc.get('features', ())
        elif doc.get('type') == 'Feature':
            yield doc


def process_item(item: dict[str, Any], options: _Options) -> bool:
    """Update the item's geometry and bbox in place.

    Returns:
        False when the item has a non-areal geometry and was left unchanged.
    """
    geometry = item.get('geometry')
    if geometry is None:
        return True
    geom = shape(geometry)
    if not isinstance(geom, Polygon | MultiPolygon):
        logging.warning(
            'Item %r: skipping unsupported %s geometry', item.get('id'), geom.geom_type
        )
        return False
    bbox, processed = process_footprint(
        geom,
        simplify=options.simplify,
        simplify_config=options.simplify_config,
    )
    item['bbox'] = bbox
    item['geometry'] = processed.__geo_interface__
    return True


def _process_doc(doc: Any, src: Path, options: _Options) -> tuple[int, int]:
    items = failed = 0
    for item in _iter_features(doc):
        items += 1
        try:
            process_item(item, options)
        except Exception:
            failed += 1
            logging.exception('%s: failed to process item %r', src, item.get('id'))
    return items, failed


def _process_file(job: _Job, options: _Options) -> _Result:
    try:
        with configure_flags(strict=options.strict):
            data = job.src.read_bytes()
            if job.src.suffix.lower() in _NDJSON_SUFFIXES:
                docs = [
                    orjson.loads(line) for line in data.splitlines() if line.strip()
                ]
                items = failed = 0
                for doc in docs:
                    i, f = _process_doc(doc, job.src, options)
                    items += i
                    failed += f
                output = b''.join(
                    orjson.dumps(doc, option=orjson.OPT_APPEND_NEWLINE) for doc in docs
                )
            else:
                doc = orjson.loads(data)
                items, failed = _process_doc(doc, job.src, options)
                output = orjson.dumps(
                    doc,
                    option=orjson.OPT_APPEND_NEWLINE
                    | (0 if options.minify else orjson.OPT_INDENT_2),
                )
    except Exception as e:
        logging.exception('Failed to process %s', job.src)
        return _Result(job.src, 0, 0, error=e)

    if not items:
        logging.warning('%s: no STAC items found, skipping', job.src)
        return _Result(job.src, 0, 0)

    if job.dest is None:
        return _Result(job.src, items, failed, output)

    job.dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = job.dest.with_name(f'.{job.dest.name}.tmp')
    tmp.write_bytes(output)
    tmp.replace(job.dest)
    logging.info('%s: processed %d items -> %s', job.src, items, job.dest)
    return _Result(job.src, items, failed)


def _expand_inputs(paths: Iterable[Path]) -> list[tuple[Path, Path]]:
    """Expand directories into (file, path relative to the output root) pairs."""
    result: list[tuple[Path, Path]] = []
    for path in paths:
        if path.is_dir():
            result.extend(
                (p, p.relative_to(path))
                for p in sorted(path.rglob('*'))
                if p.is_file() and p.suffix.lower() in _JSON_SUFFIXES
            )
        else:
            result.append((path, Path(path.name)))
    return result


def _plan_jobs(
    paths: Iterable[Path],
    *,
    in_place: bool,
    out_dir: Path | None,
) -> list[_Job]:
    inputs = _expand_inputs(paths)
    if in_place:
        return [_Job(src, src) for src, _ in inputs]
    if out_dir is None:
        if len(inputs) != 1:
            raise ValueError(
                f'Got {len(inputs)} input files; use --in-place or --out-dir '
                'unless processing exactly one file'
            )
        return [_Job(inputs[0][0], None)]
    jobs: list[_Job] = []
    seen: dict[Path, Path] = {}
    for src, rel in inputs:
        dest = out_dir / rel
        if (other := seen.setdefault(dest, src)) != src:
            raise ValueError(f'Output collision: {other} and {src} both map to {dest}')
        jobs.append(_Job(src, dest))
    return jobs


def run_geometry(
    paths: Iterable[Path],
    *,
    in_place: bool = False,
    out_dir: Path | None = None,
    options: _Options = _Options(),  # noqa: B008
    num_workers: int = 1,
    log_level: Literal['DEBUG', 'INFO', 'WARNING'] = 'WARNING',
) -> list[_Result]:
    jobs = _plan_jobs(paths, in_place=in_place, out_dir=out_dir)
    if num_workers <= 1 or len(jobs) <= 1:
        return [_process_file(job, options) for job in jobs]
    with ProcessPoolExecutor(
        max_workers=num_workers,
        initializer=configure_logging,
        initargs=(log_level,),
    ) as pool:
        return list(pool.map(_process_file, jobs, [options] * len(jobs), chunksize=8))


def main() -> None:
    parser = ArgumentParser(
        description=(
            'Re-run the STAC item geometry pipeline (normalize, simplify, densify) '
            'on existing STAC item JSON files and recompute their bbox. '
            'Accepts single items, FeatureCollections and NDJSON files.'
        ),
        formatter_class=ArgumentDefaultsRichHelpFormatter,
    )
    parser.add_argument(
        'item',
        type=Path,
        nargs='+',
        help='STAC item JSON/NDJSON files, or directories searched recursively',
    )
    output = parser.add_mutually_exclusive_group()
    output.add_argument(
        '-i',
        '--in-place',
        help='Overwrite the input files',
        action='store_true',
    )
    output.add_argument(
        '-o',
        '--out-dir',
        type=Path,
        help='Write results into this directory (default: stdout, single file only)',
    )
    parser.add_argument(
        '--no-simplify',
        help=(
            'Only normalize; skip adaptive simplification. Recommended for items '
            'already produced by metadata_extract: simplification is not '
            'idempotent and each run may remove up to --max-area-change again'
        ),
        action='store_true',
    )
    parser.add_argument(
        '--max-area-change',
        type=float,
        default=DEFAULT_SIMPLIFY_CONFIG.max_area_change,
        help='Maximum relative area change allowed by simplification',
    )
    parser.add_argument(
        '--max-area-change-tol',
        type=float,
        default=DEFAULT_SIMPLIFY_CONFIG.max_area_change_tol,
        help='Accepted deviation from --max-area-change',
    )
    parser.add_argument(
        '--strict',
        help='Fail on invalid input geometries instead of repairing them',
        action='store_true',
    )
    parser.add_argument(
        '--minify',
        help='Minify JSON output (NDJSON output is always minified)',
        action='store_true',
    )
    parser.add_argument(
        '-j',
        '--num-workers',
        type=int,
        default=1,
        help='Number of worker processes',
    )
    parser.add_argument(
        '-v',
        '--verbose',
        help='Verbosity level, repeat to increase verbosity',
        action='count',
        default=0,
    )
    args = parser.parse_args()

    log_level: Literal['WARNING', 'INFO', 'DEBUG']
    match args.verbose:
        case 0:
            log_level = 'WARNING'
        case 1:
            log_level = 'INFO'
        case _:
            log_level = 'DEBUG'
    configure_logging(log_level)

    options = _Options(
        simplify=not args.no_simplify,
        simplify_config=replace(
            DEFAULT_SIMPLIFY_CONFIG,
            max_area_change=args.max_area_change,
            max_area_change_tol=args.max_area_change_tol,
        ),
        strict=args.strict,
        minify=args.minify,
    )

    try:
        results = run_geometry(
            args.item,
            in_place=args.in_place,
            out_dir=args.out_dir,
            options=options,
            num_workers=args.num_workers,
            log_level=log_level,
        )
    except ValueError as e:
        parser.error(str(e))

    for result in results:
        if result.output is not None:
            sys.stdout.buffer.write(result.output)

    failed_files = sum(r.error is not None for r in results)
    failed_items = sum(r.failed for r in results)
    total_items = sum(r.items for r in results)
    logging.info(
        'Processed %d items in %d files (%d failed items, %d failed files)',
        total_items,
        len(results),
        failed_items,
        failed_files,
    )
    if failed_files or failed_items:
        sys.exit(1)


if __name__ == '__main__':
    main()
