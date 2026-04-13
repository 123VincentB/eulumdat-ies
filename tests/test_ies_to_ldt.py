"""Tests for ies_to_ldt."""

import warnings
from pathlib import Path

import pytest
from pyldt import LdtReader

from eulumdat_ies import IESParseError, IESTypeError, ies_to_ldt

DATA = Path(__file__).parent.parent / "data" / "input"
ALL_PAIRS = sorted(DATA.glob("*.ies"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def ldt_path(ies_path: Path) -> Path:
    return ies_path.with_suffix(".ldt")


# ---------------------------------------------------------------------------
# Basic smoke test — all 20 files parse without error
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ies_file", ALL_PAIRS, ids=lambda p: p.stem)
def test_parses_without_error(ies_file):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ldt = ies_to_ldt(ies_file)
    assert ldt is not None


# ---------------------------------------------------------------------------
# Structure validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ies_file", ALL_PAIRS, ids=lambda p: p.stem)
def test_intensities_shape(ies_file):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ldt = ies_to_ldt(ies_file)
    assert len(ldt.intensities) == len(ldt.header.c_angles) == ldt.header.mc
    for row in ldt.intensities:
        assert len(row) == len(ldt.header.g_angles) == ldt.header.ng


@pytest.mark.parametrize("ies_file", ALL_PAIRS, ids=lambda p: p.stem)
def test_isym_zero(ies_file):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ldt = ies_to_ldt(ies_file)
    assert ldt.header.isym == 0


# ---------------------------------------------------------------------------
# Specific known cases
# ---------------------------------------------------------------------------

def test_isym4_c_planes():
    """ISYM=4 source: IES has 7 C-planes (0–90°)."""
    ldt = ies_to_ldt(DATA / "1002.6428.ies")
    assert ldt.header.c_angles == [0.0, 15.0, 30.0, 45.0, 60.0, 75.0, 90.0]


def test_isym1_dial_c_planes():
    """ISYM=1 DIAL export: IES has 1 C-plane (0°)."""
    ldt = ies_to_ldt(DATA / "2001.8400.ies")
    assert ldt.header.c_angles == [0.0]


def test_uplight_g_angles():
    """Uplight: γ starts at 90°, not 0°."""
    ldt = ies_to_ldt(DATA / "1018.2969.ies")
    assert ldt.header.g_angles[0] == 90.0
    assert ldt.header.g_angles[-1] == 180.0
    assert ldt.header.ng == 91


def test_isym3_c_planes():
    """ISYM=3: IES has 13 C-planes (90°–270°)."""
    ldt = ies_to_ldt(DATA / "2002.5468.ies")
    assert ldt.header.c_angles[0] == 90.0
    assert ldt.header.c_angles[-1] == 270.0
    assert ldt.header.mc == 13


def test_full_asymmetric_no_360_duplicate():
    """ISYM=0 full: IES has 73 planes (0–360°). 360° must be stripped."""
    ldt = ies_to_ldt(DATA / "1021.6513.ies")
    assert 360.0 not in ldt.header.c_angles
    assert ldt.header.c_angles[0] == 0.0
    assert ldt.header.mc == 72


def test_lamp_lumens_minus1_warning():
    """lamp_lumens=-1 must emit a UserWarning."""
    with warnings.catch_warnings(record=True) as w:
        warnings.simplefilter("always")
        ldt = ies_to_ldt(DATA / "1021.6513.ies")
    assert any(issubclass(warning.category, UserWarning) for warning in w)
    assert ldt.header.lamp_flux == [1000.0]


def test_lamp_lumens_minus1_flux_set():
    """With lamp_lumens=-1, lamp_flux must be [1000.0] for neutral round-trip."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ldt = ies_to_ldt(DATA / "1021.6513.ies")
    assert ldt.header.lamp_flux == [1000.0]
    assert ldt.header.num_lamps == [1]


def test_circular_source_dimensions():
    """Negative IES dimensions (circular source) → positive mm values."""
    ldt = ies_to_ldt(DATA / "2001.8400.ies")
    assert ldt.header.width_lum_area > 0
    assert ldt.header.length_lum_area > 0


def test_metadata_mapping():
    """MANUFAC, LUMCAT, LUMINAIRE, TEST are correctly mapped."""
    ldt = ies_to_ldt(DATA / "1002.6428.ies")
    assert ldt.header.company == "Regent"
    assert "1002.6428" in ldt.header.luminaire_number
    assert ldt.header.luminaire_name == "Traq"
    assert ldt.header.report_number == "1665"


def test_watt_mapping():
    """input_watts → lamp_watt."""
    ldt = ies_to_ldt(DATA / "1002.6428.ies")
    assert ldt.header.lamp_watt == [42.0]


# ---------------------------------------------------------------------------
# Round-trip intensity check vs. reference LDT
# ---------------------------------------------------------------------------

def _ies_lamp_lumens(ies_file: Path) -> float:
    """Return lamp_lumens from the IES numeric section."""
    text = ies_file.read_text(encoding="ascii", errors="replace").lstrip("\ufeff")
    lines = [ln.strip() for ln in text.splitlines()]
    for i, ln in enumerate(lines):
        if ln.upper().startswith("TILT"):
            tokens = " ".join(lines[i + 1:]).split()
            return float(tokens[1])  # lamp_lumens is the second token
    return -1.0


@pytest.mark.parametrize("ies_file", ALL_PAIRS, ids=lambda p: p.stem)
def test_roundtrip_intensity_vs_ldt(ies_file):
    """
    IES → Ldt: intensities (cd/klm) must match the reference LDT
    on the C-planes available in the IES file.

    Tolerance: 1.0 cd/klm (IES values are absolute cd rounded to 3 decimals,
    plus rounding in the original LDT → IES conversion by the manufacturer).

    Files with lamp_lumens=-1 are skipped: without flux, normalisation to
    cd/klm is impossible and the comparison is meaningless.
    """
    if _ies_lamp_lumens(ies_file) == -1.0:
        pytest.skip("lamp_lumens=-1: normalisation impossible, round-trip not comparable")

    ref_ldt = LdtReader.read(ldt_path(ies_file))

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        conv_ldt = ies_to_ldt(ies_file)

    ref_c = ref_ldt.header.c_angles
    conv_c = conv_ldt.header.c_angles

    # Only compare C-planes present in the IES
    for c_idx, c_val in enumerate(conv_c):
        # Find nearest matching C-plane in the reference (expanded) LDT
        if c_val in ref_c:
            ref_c_idx = ref_c.index(c_val)
        else:
            continue  # C-plane not in reference, skip

        # Compare g-angles that exist in both
        ref_g = ref_ldt.header.g_angles
        conv_g = conv_ldt.header.g_angles
        for g_idx, g_val in enumerate(conv_g):
            if g_val not in ref_g:
                continue
            ref_g_idx = ref_g.index(g_val)
            ref_val = ref_ldt.intensities[ref_c_idx][ref_g_idx]
            conv_val = conv_ldt.intensities[c_idx][g_idx]
            assert abs(ref_val - conv_val) < 1.0, (
                f"{ies_file.stem}: C={c_val}° γ={g_val}° "
                f"ref={ref_val:.3f} conv={conv_val:.3f} "
                f"diff={abs(ref_val - conv_val):.3f}"
            )


# ---------------------------------------------------------------------------
# Error cases
# ---------------------------------------------------------------------------

def test_type_error_on_non_type_c():
    """photometric_type != 1 must raise IESTypeError."""
    fake_ies = (
        "IESNA:LM-63-2002\n"
        "TILT=NONE\n"
        "1 1000 1.0 2 1 2 2 0.1 0.1 0.0\n"  # photometric_type=2 (Type B)
        "1.0 1.0 10\n"
        "0.0 90.0\n"
        "0.0\n"
        "100.0 50.0\n"
    )
    with pytest.raises(IESTypeError):
        ies_to_ldt(fake_ies)


def test_parse_error_on_malformed():
    """Truncated numeric data must raise IESParseError."""
    fake_ies = (
        "IESNA:LM-63-2002\n"
        "TILT=NONE\n"
        "1 1000 1.0 37 7 1 2 0.1 0.1 0.0\n"
        "1.0 1.0 10\n"
        # missing angles and values
    )
    with pytest.raises(IESParseError):
        ies_to_ldt(fake_ies)


def test_parse_error_no_tilt():
    """File without TILT line must raise IESParseError."""
    fake_ies = "IESNA:LM-63-2002\n[MANUFAC] Test\n"
    with pytest.raises(IESParseError):
        ies_to_ldt(fake_ies)


def test_accepts_string_content():
    """ies_to_ldt must accept raw IES string content (not just a path)."""
    content = (DATA / "1002.6428.ies").read_text(encoding="ascii", errors="replace")
    ldt = ies_to_ldt(content)
    assert ldt.header.company == "Regent"
