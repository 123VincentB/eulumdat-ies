"""Tests for ldt_to_ies."""

import warnings
from pathlib import Path

import pytest
from pyldt import LdtReader

from eulumdat_ies import ies_to_ldt, ldt_to_ies

DATA = Path(__file__).parent.parent / "data" / "input"
ALL_LDT = sorted(DATA.glob("*.ldt"))


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _first_line(ies_str: str) -> str:
    return ies_str.splitlines()[0]


def _param_line(ies_str: str) -> str:
    """Return the line immediately after TILT=NONE."""
    lines = ies_str.splitlines()
    for i, ln in enumerate(lines):
        if ln.strip().upper().startswith("TILT"):
            return lines[i + 1].strip()
    raise ValueError("TILT line not found")


def _parse_param_line(ies_str: str) -> dict:
    tokens = _param_line(ies_str).split()
    return {
        "n_lamps": int(tokens[0]),
        "lamp_lumens": float(tokens[1]),
        "candela_multiplier": float(tokens[2]),
        "n_v": int(tokens[3]),
        "n_h": int(tokens[4]),
        "photometric_type": int(tokens[5]),
        "units_type": int(tokens[6]),
        "length": float(tokens[7]),
        "width": float(tokens[8]),
        "height": float(tokens[9]),
    }


# ---------------------------------------------------------------------------
# Basic smoke test — all 20 LDT files convert without error
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_converts_without_error(ldt_file):
    ldt = LdtReader.read(ldt_file)
    result = ldt_to_ies(ldt)
    assert isinstance(result, str)
    assert len(result) > 0


# ---------------------------------------------------------------------------
# Format validation
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_first_line(ldt_file):
    ldt = LdtReader.read(ldt_file)
    ies = ldt_to_ies(ldt)
    assert _first_line(ies) == "IESNA:LM-63-2002"


@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_photometric_type_1(ldt_file):
    ldt = LdtReader.read(ldt_file)
    ies = ldt_to_ies(ldt)
    params = _parse_param_line(ies)
    assert params["photometric_type"] == 1


@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_units_type_2(ldt_file):
    ldt = LdtReader.read(ldt_file)
    ies = ldt_to_ies(ldt)
    params = _parse_param_line(ies)
    assert params["units_type"] == 2


@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_candela_multiplier_1(ldt_file):
    ldt = LdtReader.read(ldt_file)
    ies = ldt_to_ies(ldt)
    params = _parse_param_line(ies)
    assert params["candela_multiplier"] == 1.0


@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_angle_block_count(ldt_file):
    """n_h_angles × n_v_angles candela values must be present."""
    ldt = LdtReader.read(ldt_file)
    ies = ldt_to_ies(ldt)
    params = _parse_param_line(ies)
    n_h = params["n_h"]
    n_v = params["n_v"]

    # Parse all numeric tokens after the angle lists
    lines = ies.splitlines()
    tilt_idx = next(i for i, ln in enumerate(lines) if ln.strip().upper().startswith("TILT"))
    # skip TILT, param line, watts line, then n_v + n_h angle tokens, then data
    import re
    all_tokens = []
    for ln in lines[tilt_idx + 1:]:
        all_tokens.extend(re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", ln))

    # tokens: 10 params + 3 lamp params + n_v angles + n_h angles + n_h*n_v values
    expected_total = 10 + 3 + n_v + n_h + n_h * n_v
    assert len(all_tokens) >= expected_total


@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_no_360_duplicate(ldt_file):
    """C=360° must not appear in the output if C=0° is present."""
    ldt = LdtReader.read(ldt_file)
    ies = ldt_to_ies(ldt)
    lines = ies.splitlines()
    tilt_idx = next(i for i, ln in enumerate(lines) if ln.strip().upper().startswith("TILT"))
    # C-angles line is 3 lines after TILT (param, watts, v-angles, then h-angles)
    # Actually we need to check the h-angles block
    params = _parse_param_line(ies)
    n_v = params["n_v"]
    n_h = params["n_h"]

    import re
    numeric_tokens: list[float] = []
    for ln in lines[tilt_idx + 1:]:
        numeric_tokens.extend(float(t) for t in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", ln))

    h_angles_start = 10 + 3 + n_v  # after params + lamp + v_angles
    h_angles = numeric_tokens[h_angles_start: h_angles_start + n_h]

    if 0.0 in h_angles:
        assert 360.0 not in h_angles


# ---------------------------------------------------------------------------
# Intensity conversion
# ---------------------------------------------------------------------------

def test_intensity_conversion_known_value():
    """Verify cd/klm → cd conversion on a known sample."""
    ldt = LdtReader.read(DATA / "1002.6428.ldt")
    ies = ldt_to_ies(ldt)

    # Parse first value of first C-block
    lines = ies.splitlines()
    tilt_idx = next(i for i, ln in enumerate(lines) if ln.strip().upper().startswith("TILT"))
    params = _parse_param_line(ies)
    n_v = params["n_v"]
    n_h = params["n_h"]

    import re
    numeric_tokens = []
    for ln in lines[tilt_idx + 1:]:
        numeric_tokens.extend(float(t) for t in re.findall(r"[-+]?\d*\.?\d+(?:[eE][-+]?\d+)?", ln))

    cd_start = 10 + 3 + n_v + n_h
    first_cd = numeric_tokens[cd_start]

    # Expected: ldt.intensities[0][0] * lamp_flux * n_lamps / 1000
    flux = ldt.header.lamp_flux[0]
    n_lamps = ldt.header.num_lamps[0]
    expected = ldt.intensities[0][0] * flux * n_lamps / 1000.0
    assert abs(first_cd - expected) < 0.01


def test_lamp_lumens_minus1_when_no_flux():
    """LDT with no lamp flux data → lamp_lumens=-1 in IES."""
    ldt = LdtReader.read(DATA / "1002.6428.ldt")
    # Artificially clear lamp flux
    ldt.header.lamp_flux = []
    ies = ldt_to_ies(ldt)
    params = _parse_param_line(ies)
    assert params["lamp_lumens"] == -1.0


# ---------------------------------------------------------------------------
# Round-trip: LDT → IES → LDT
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("ldt_file", ALL_LDT, ids=lambda p: p.stem)
def test_roundtrip_ldt_ies_ldt(ldt_file):
    """
    LDT → IES → LDT: intensities must be preserved to within 0.5 cd/klm
    on all C-planes and γ-angles.

    Files with num_lamps<=0 or lamp_flux<=0 produce lamp_lumens=-1 in the IES
    and cannot be normalised on the return trip — skipped.
    """
    ref = LdtReader.read(ldt_file)
    n_lamps = ref.header.num_lamps[0] if ref.header.num_lamps else 1
    flux = ref.header.lamp_flux[0] if ref.header.lamp_flux else 0.0
    if n_lamps <= 0 or flux <= 0.0:
        pytest.skip("num_lamps<=0 or lamp_flux<=0: round-trip normalisation not possible")

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        ies_str = ldt_to_ies(ref)
        recovered = ies_to_ldt(ies_str)

    for c_idx, row in enumerate(ref.intensities):
        for g_idx, ref_val in enumerate(row):
            rec_val = recovered.intensities[c_idx][g_idx]
            assert abs(ref_val - rec_val) < 0.5, (
                f"{ldt_file.stem}: C={ref.header.c_angles[c_idx]}° "
                f"γ={ref.header.g_angles[g_idx]}° "
                f"ref={ref_val:.3f} rec={rec_val:.3f} "
                f"diff={abs(ref_val - rec_val):.3f}"
            )


# ---------------------------------------------------------------------------
# File output
# ---------------------------------------------------------------------------

def test_writes_to_file(tmp_path):
    ldt = LdtReader.read(DATA / "1002.6428.ldt")
    out = tmp_path / "test.ies"
    result = ldt_to_ies(ldt, path=out)
    assert result is None
    assert out.exists()
    assert out.stat().st_size > 100
    assert out.read_text(encoding="ascii").startswith("IESNA:LM-63-2002")
