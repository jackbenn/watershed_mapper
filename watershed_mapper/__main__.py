"""CLI entry point for watershed-mapper."""

import argparse
import sys

from . import formats
from . import generate as gen_module
from . import hydrology
from . import render as render_module


def cmd_generate(args: argparse.Namespace) -> None:
    from .generate import actual_size
    requested = args.size
    actual    = actual_size(requested)
    if actual != requested:
        print(
            f'Note: --size {requested} rounded up to {actual} (nearest 2^k+1)',
            file=sys.stderr,
        )

    elevation = gen_module.generate(
        size=requested,
        seed=args.seed,
        roughness=args.roughness,
    )
    formats.write_terrain(elevation, args.output)


def cmd_render(args: argparse.Namespace) -> None:
    elevation = formats.read_terrain(args.input)
    result    = hydrology.compute_all(elevation)

    render_module.render(
        elevation   = elevation,
        h_dist      = result['h_dist'],
        v_dist      = result['v_dist'],
        output_path = args.output,
        width_px    = args.width,
        height_px   = args.height,
        threshold   = args.line_threshold,
        scale       = args.line_scale,
        max_width   = args.line_max_width,
        colormap    = args.colormap,
        smoothing   = args.smoothing,
    )
    print(f'Saved {args.output}', file=sys.stderr)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog='watershed-mapper',
        description='Compute watershed boundaries from an elevation grid.',
    )
    sub = parser.add_subparsers(dest='command', required=True)

    # ── generate ─────────────────────────────────────────────────────────
    gen = sub.add_parser('generate', help='Generate synthetic fractal terrain')
    gen.add_argument(
        '--size', type=int, default=65,
        help=(
            'Grid side length N (produces an N×N grid). '
            'Silently rounded up to the nearest value of the form 2^k+1 '
            '(e.g. 33, 65, 129, 257). Default: 65.'
        ),
    )
    gen.add_argument(
        '--seed', type=int, default=None,
        help='Integer RNG seed for reproducibility (default: random)',
    )
    gen.add_argument(
        '--roughness', type=float, default=0.5,
        metavar='R',
        help='Fractal roughness; 0.0 = smooth Brownian, 1.0 = scale-invariant, >1.0 = very jagged (default: 0.5)',
    )
    gen.add_argument(
        '--output', type=str, default=None,
        metavar='FILE',
        help='Write terrain to FILE instead of stdout',
    )

    # ── render ────────────────────────────────────────────────────────────
    rend = sub.add_parser('render', help='Render a terrain file to a PNG map')
    rend.add_argument('input', help='Input terrain .txt file')
    rend.add_argument(
        '--output', default='map.png', metavar='FILE',
        help='Output PNG path (default: map.png)',
    )
    rend.add_argument(
        '--width',  type=int, default=800,
        help='Image width in pixels (default: 800)',
    )
    rend.add_argument(
        '--height', type=int, default=800,
        help='Image height in pixels (default: 800)',
    )
    rend.add_argument(
        '--line-threshold', type=float, default=None, dest='line_threshold',
        metavar='T',
        help=(
            'River distance below which lines are invisible. '
            'Default: 25th percentile of finite river distances.'
        ),
    )
    rend.add_argument(
        '--line-scale', type=float, default=None, dest='line_scale',
        metavar='S',
        help=(
            'Controls how quickly lines grow toward max width. '
            'Default: chosen so the median distance maps to 50%% of max width.'
        ),
    )
    rend.add_argument(
        '--line-max-width', type=float, default=3.0, dest='line_max_width',
        metavar='W',
        help='Maximum rendered line width in points (default: 3.0)',
    )
    rend.add_argument(
        '--colormap', default='terrain',
        help='Matplotlib colormap name for the elevation background (default: terrain)',
    )
    rend.add_argument(
        '--smoothing', type=int, default=2, dest='smoothing',
        metavar='N',
        help=(
            'Chaikin smoothing iterations applied to boundary lines '
            '(0 = off, default: 2). Higher values produce smoother curves '
            'but move lines slightly away from exact cell edges.'
        ),
    )

    args = parser.parse_args()

    if args.command == 'generate':
        cmd_generate(args)
    elif args.command == 'render':
        cmd_render(args)


if __name__ == '__main__':
    main()
