"""EULUMDAT → IES LM-63-2002 converter."""

from __future__ import annotations

from pathlib import Path

from pyldt import Ldt


def ldt_to_ies(ldt: Ldt, path: str | Path | None = None) -> str | None:
    """Convert a :class:`~pyldt.Ldt` object to an IES LM-63-2002 string.

    Parameters
    ----------
    ldt:
        The photometric data to convert.  Must already be read/expanded
        by ``eulumdat-py`` (``ldt.intensities`` is the full ``[Mc × Ng]``
        matrix in cd/klm).
    path:
        If provided, the IES content is written to this file and the
        function returns ``None``.  If ``None``, the IES content is
        returned as a string.

    Returns
    -------
    str | None
        The IES file content, or ``None`` if *path* was provided.
    """
    content = _build_ies(ldt)
    if path is not None:
        Path(path).write_text(content, encoding="ascii")
        return None
    return content


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _build_ies(ldt: Ldt) -> str:
    h = ldt.header
    lines: list[str] = []

    # --- Header line --------------------------------------------------------
    lines.append("IESNA:LM-63-2002")

    # --- Keyword lines ------------------------------------------------------
    if h.report_number:
        lines.append(f"[TEST] {h.report_number}")
    if h.company:
        lines.append(f"[MANUFAC] {h.company}")
    if h.luminaire_number:
        lines.append(f"[LUMCAT] {h.luminaire_number}")
    if h.luminaire_name:
        lines.append(f"[LUMINAIRE] {h.luminaire_name}")
    if h.date_user:
        lines.append(f"[MORE] {h.date_user}")

    lines.append("TILT=NONE")

    # --- Lamp data ----------------------------------------------------------
    n_lamps_raw = h.num_lamps[0] if h.num_lamps else 1
    n_lamps = n_lamps_raw if n_lamps_raw > 0 else 1
    lamp_flux_val = h.lamp_flux[0] if h.lamp_flux else None
    input_watts = h.lamp_watt[0] if h.lamp_watt else 0.0

    if lamp_flux_val is None or lamp_flux_val <= 0.0 or n_lamps_raw <= 0:
        lamp_lumens = -1.0
        scale = 1.0  # store as cd (no normalization possible)
    else:
        lamp_lumens = lamp_flux_val
        scale = lamp_flux_val * n_lamps / 1000.0

    # Filter out duplicate 360°=0° plane
    c_angles, intensity_blocks = _filter_c_angles(h.c_angles, ldt.intensities)
    g_angles = h.g_angles

    n_h = len(c_angles)
    n_v = len(g_angles)

    # Line: n_lamps  lamp_lumens  candela_multiplier  n_v_angles  n_h_angles
    #       photometric_type  units_type  width  length  height
    width_m = h.width_lum_area / 1000.0
    length_m = h.length_lum_area / 1000.0

    lamp_lumens_str = f"{lamp_lumens:.1f}" if lamp_lumens != -1.0 else "-1"
    lines.append(
        f"1 {lamp_lumens_str} 1.0 {n_v} {n_h} 1 2 "
        f"{length_m:.3f} {width_m:.3f} 0.000"
    )
    lines.append(f"1.0 1.0 {input_watts:.2f}")

    # --- Vertical angles (γ) ------------------------------------------------
    lines.append(_format_values(g_angles, fmt=".1f"))

    # --- Horizontal angles (C) ----------------------------------------------
    lines.append(_format_values(c_angles, fmt=".1f"))

    # --- Candela values: one block per C-plane ------------------------------
    for c_idx, block in enumerate(intensity_blocks):
        cd_values = [v * scale for v in block]
        lines.append(_format_values(cd_values, fmt=".3f"))

    return "\n".join(lines) + "\n"


def _filter_c_angles(
    c_angles: list[float],
    intensities: list[list[float]],
) -> tuple[list[float], list[list[float]]]:
    """Remove trailing 360°=0° duplicate if present."""
    if len(c_angles) > 1 and c_angles[0] == 0.0 and c_angles[-1] == 360.0:
        return c_angles[:-1], intensities[:-1]
    return c_angles, intensities


def _format_values(values: list[float], fmt: str = ".2f", per_line: int = 10) -> str:
    """Format a list of floats, max *per_line* per line."""
    formatted = [f"{v:{fmt}}" for v in values]
    rows: list[str] = []
    for i in range(0, len(formatted), per_line):
        rows.append("  " + "  ".join(formatted[i: i + per_line]))
    return "\n".join(rows)
