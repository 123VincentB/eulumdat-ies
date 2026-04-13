"""IES LM-63-2002 → EULUMDAT converter."""

from __future__ import annotations

import warnings
from pathlib import Path

from pyldt import Ldt, LdtHeader

from eulumdat_ies.exceptions import IESParseError, IESTypeError


def ies_to_ldt(source: str | Path) -> Ldt:
    """Convert an IES LM-63-2002 file (Type C) to a :class:`~pyldt.Ldt` object.

    Parameters
    ----------
    source:
        Path to a ``.ies`` file, or the raw IES content as a string.

    Returns
    -------
    Ldt
        Fully populated ``Ldt`` object usable by the entire eulumdat-* ecosystem.
        The matrix is always ``ISYM=0`` (full matrix as stored in the IES file).

    Raises
    ------
    IESTypeError
        If ``photometric_type`` is not 1 (Type C).
    IESParseError
        If the file is malformed or cannot be parsed.
    """
    text = _load_text(source)
    lines = _split_lines(text)
    meta, rest = _parse_metadata(lines)

    try:
        ldt = _build_ldt(meta, rest)
    except IESTypeError:
        raise
    except (ValueError, IndexError) as exc:
        raise IESParseError(f"Failed to parse IES data: {exc}") from exc

    return ldt


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _load_text(source: str | Path) -> str:
    path = Path(source)
    if path.exists():
        return path.read_text(encoding="ascii", errors="replace")
    # Treat as raw content
    return str(source)


def _split_lines(text: str) -> list[str]:
    """Strip BOM, split into non-empty lines."""
    text = text.lstrip("\ufeff")  # remove UTF-8 BOM if present
    return [ln.rstrip() for ln in text.splitlines()]


def _parse_metadata(lines: list[str]) -> tuple[dict[str, str], list[str]]:
    """Separate keyword lines ([TAG]) from data lines.

    Returns
    -------
    meta
        Dict of tag → value, e.g. ``{"MANUFAC": "Regent"}``.
    rest
        Remaining lines starting at ``TILT=``.
    """
    meta: dict[str, str] = {}
    i = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith("["):
            end = stripped.find("]")
            if end != -1:
                key = stripped[1:end].strip()
                value = stripped[end + 1:].strip()
                meta[key] = value
        elif stripped.upper().startswith("TILT") or stripped.upper().startswith("IESNA"):
            # IESNA header line — skip it
            if stripped.upper().startswith("IESNA"):
                continue
            # TILT line found — data starts here
            break
    else:
        raise IESParseError("TILT line not found in IES file")

    return meta, lines[i:]


def _build_ldt(meta: dict[str, str], rest: list[str]) -> Ldt:
    """Parse the TILT + numeric section and build an Ldt object."""
    # Collect all tokens from the TILT line onward
    tokens = _tokenize(rest)
    idx = 0

    # TILT line
    tilt_line = _next_token(tokens, idx)
    idx += 1
    if not tilt_line.upper().startswith("TILT"):
        raise IESParseError(f"Expected TILT line, got: {tilt_line!r}")
    tilt_value = tilt_line.split("=", 1)[1].strip().upper()
    if tilt_value != "NONE":
        raise IESParseError(f"TILT={tilt_value} is not supported (only TILT=NONE)")

    # Line 1: n_lamps  lamp_lumens  candela_multiplier  n_v_angles  n_h_angles
    #          photometric_type  units_type  width  length  height
    n_lamps = int(_next_token(tokens, idx)); idx += 1
    lamp_lumens = float(_next_token(tokens, idx)); idx += 1
    candela_multiplier = float(_next_token(tokens, idx)); idx += 1
    n_v_angles = int(_next_token(tokens, idx)); idx += 1
    n_h_angles = int(_next_token(tokens, idx)); idx += 1
    photometric_type = int(_next_token(tokens, idx)); idx += 1
    units_type = int(_next_token(tokens, idx)); idx += 1
    width = float(_next_token(tokens, idx)); idx += 1
    length = float(_next_token(tokens, idx)); idx += 1
    height = float(_next_token(tokens, idx)); idx += 1

    if photometric_type != 1:
        raise IESTypeError(
            f"photometric_type={photometric_type} is not supported "
            "(only Type C, photometric_type=1, is accepted)"
        )

    # Line 2: ballast_factor  future_use  input_watts
    _ballast_factor = float(_next_token(tokens, idx)); idx += 1
    _future_use = float(_next_token(tokens, idx)); idx += 1
    input_watts = float(_next_token(tokens, idx)); idx += 1

    # Vertical angles (γ)
    v_angles = [float(_next_token(tokens, idx + k)) for k in range(n_v_angles)]
    idx += n_v_angles

    # Horizontal angles (C)
    h_angles = [float(_next_token(tokens, idx + k)) for k in range(n_h_angles)]
    idx += n_h_angles

    # Candela values: n_h_angles blocks of n_v_angles values each
    total = n_h_angles * n_v_angles
    raw_cd = [float(_next_token(tokens, idx + k)) for k in range(total)]
    idx += total

    # --- Normalisation cd → cd/klm ----------------------------------------
    if lamp_lumens == -1.0:
        warnings.warn(
            "lamp_lumens=-1 in IES file: candela values cannot be normalised to cd/klm. "
            "Intensities are stored as-is (cd). "
            "lamp_flux is set to 1000 lm so that ldt_to_ies produces a round-trip "
            "with lamp_lumens=-1.",
            UserWarning,
            stacklevel=3,
        )
        scale = 1.0
        stored_flux = 1000.0
    else:
        # I_ldt = I_abs / (lamp_lumens * n_lamps / 1000)
        denom = lamp_lumens * n_lamps / 1000.0
        scale = (1.0 / denom) if denom != 0.0 else 1.0
        stored_flux = lamp_lumens

    # Apply candela_multiplier then scale
    intensities_flat = [v * candela_multiplier * scale for v in raw_cd]

    # --- Reshape to [n_h_angles][n_v_angles] --------------------------------
    # Remove duplicate 360°=0° if present at the end of h_angles
    h_angles_out, intensity_blocks = _deduplicate_360(h_angles, intensities_flat, n_v_angles)

    # --- Dimensions (m → mm) -----------------------------------------------
    # Negative value = diameter of circular source → use abs()
    width_mm = abs(width) * 1000.0
    length_mm = abs(length) * 1000.0

    # units_type=1 → feet → convert to mm
    if units_type == 1:
        width_mm *= 304.8
        length_mm *= 304.8

    # --- Build LdtHeader ----------------------------------------------------
    mc = len(h_angles_out)
    ng = len(v_angles)
    dc = (h_angles_out[1] - h_angles_out[0]) if mc > 1 else 0.0
    dg = (v_angles[1] - v_angles[0]) if ng > 1 else 0.0

    header = LdtHeader(
        company=meta.get("MANUFAC", ""),
        ityp=1,
        isym=0,  # always ISYM=0 for ies_to_ldt
        mc=mc,
        dc=dc,
        ng=ng,
        dg=dg,
        report_number=meta.get("TEST", ""),
        luminaire_name=meta.get("LUMINAIRE", ""),
        luminaire_number=meta.get("LUMCAT", ""),
        date_user=meta.get("MORE", ""),
        length=length_mm,
        width=width_mm,
        height=0.0,
        length_lum_area=length_mm,
        width_lum_area=width_mm,
        h_lum_c0=0.0,
        h_lum_c90=0.0,
        h_lum_c180=0.0,
        h_lum_c270=0.0,
        dff=100.0,
        lorl=100.0,
        conv_factor=1.0,
        tilt=0.0,
        n_sets=1,
        num_lamps=[n_lamps],
        lamp_types=[""],
        lamp_flux=[stored_flux],
        lamp_cct=[""],
        lamp_cri=[""],
        lamp_watt=[input_watts],
        direct_ratios=[],
        c_angles=h_angles_out,
        g_angles=v_angles,
    )

    return Ldt(header=header, intensities=intensity_blocks)


def _deduplicate_360(
    h_angles: list[float],
    flat: list[float],
    n_v: int,
) -> tuple[list[float], list[list[float]]]:
    """Remove the trailing 360°=0° plane if present, then reshape."""
    blocks = [flat[i * n_v: (i + 1) * n_v] for i in range(len(h_angles))]

    # If the last C-plane is 360° and the first is 0°, they are equivalent
    if len(h_angles) > 1 and h_angles[0] == 0.0 and h_angles[-1] == 360.0:
        h_angles = h_angles[:-1]
        blocks = blocks[:-1]

    return h_angles, blocks


def _tokenize(lines: list[str]) -> list[str]:
    """Flatten all lines into a single list of whitespace-separated tokens."""
    tokens: list[str] = []
    for line in lines:
        tokens.extend(line.split())
    return tokens


def _next_token(tokens: list[str], idx: int) -> str:
    if idx >= len(tokens):
        raise IESParseError(f"Unexpected end of IES data at token index {idx}")
    return tokens[idx]
