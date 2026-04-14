"""cli.py — eulumdat-ies command-line interface."""

from __future__ import annotations

import sys
from pathlib import Path

import click

from .exceptions import IESParseError, IESTypeError
from .ies_to_ldt import ies_to_ldt
from .ldt_to_ies import ldt_to_ies


@click.command("ies-to-ldt")
@click.argument("ies_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--output-dir", "-o",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Output directory (default: same directory as IES_FILE).",
)
def cmd_ies_to_ldt(ies_file: Path, output_dir: Path | None) -> None:
    """Convert an IES LM-63-2002 file to EULUMDAT (.ldt) format."""
    from pyldt import LdtWriter

    dest = output_dir if output_dir is not None else ies_file.parent
    dest.mkdir(parents=True, exist_ok=True)
    out_path = dest / f"{ies_file.stem}.ldt"

    try:
        ldt = ies_to_ldt(ies_file)
    except IESTypeError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)
    except IESParseError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    saved = LdtWriter.write(ldt, out_path, overwrite=True)
    click.echo(f"LDT: {saved}")


@click.command("ldt-to-ies")
@click.argument("ldt_file", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--output-dir", "-o",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Output directory (default: same directory as LDT_FILE).",
)
def cmd_ldt_to_ies(ldt_file: Path, output_dir: Path | None) -> None:
    """Convert an EULUMDAT (.ldt) file to IES LM-63-2002 format."""
    from pyldt import LdtReader

    dest = output_dir if output_dir is not None else ldt_file.parent
    dest.mkdir(parents=True, exist_ok=True)
    out_path = dest / f"{ldt_file.stem}.ies"

    try:
        ldt = LdtReader.read(ldt_file)
    except Exception as exc:
        click.echo(f"Error reading {ldt_file.name}: {exc}", err=True)
        sys.exit(1)

    ldt_to_ies(ldt, out_path)
    click.echo(f"IES: {out_path}")
