"""Writes the Proto75 JLCPCB order files to build/fab/: the zipped Gerbers and drill files, the BOM,
and the placement (CPL) file. plate.py writes the plate Gerbers.

Run from the repo root with KiCad's bundled Python:

    "C:/Program Files/KiCad/10.0/bin/python.exe" boards/proto75/scripts/fab.py
"""

import csv
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path

import pcbnew

KICAD_CLI = "C:/Program Files/KiCad/10.0/bin/kicad-cli.exe"
BOARD_DIR = Path(__file__).resolve().parent.parent
PCB = BOARD_DIR / "pcb" / "proto75.kicad_pcb"
SCHEMATIC = BOARD_DIR / "pcb" / "proto75.kicad_sch"
OUT = BOARD_DIR / "build" / "fab"
LAYERS = "F.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"

# JLCPCB's rotation offsets, by LCSC part number. Their part library holds these parts turned from
# KiCad's convention (checked against pin 1 in their placement preview). A top part gets KiCad's rotation
# plus the offset. A bottom part gets the offset minus KiCad's rotation: KiCad mirrors a bottom part,
# while JLCPCB flips it over, so the two turn opposite ways there. The bottom offsets were first checked
# on parts at 0 and 180 degrees, where both rules agree.
JLCPCB_ROTATION = {
    # RP2040
    "C2040": 180,
    # AP2112K-3.3
    "C51118": 90,
    # W25Q16JV
    "C2843335": 90,
    # USBLC6-2SC6
    "C7519": 90,
    # SK6812MINI-E
    "C5149201": 180,
    # PEC11R-4215K-S0024 (top). A, C, and B lie along the bottom edge of LCSC's footprint at rotation 0,
    # where KiCad's has them along the left. Confirmed in the placement preview.
    "C7275025": 270,
    # X322512MSB4SI crystal (bottom). Its pin 1 dot sat on pin 3 in the preview without it. Either way works
    # (pins 1 and 3 are the crystal, 2 and 4 both GND), but this matches the silkscreen.
    "C9002": 180,
    # X1224WRS-04-LPV01 (bottom). Its pin 1 dot sat on the mounting pad corner in the preview without it.
    "C528030": 180,
}


def cli(*args):
    subprocess.run([KICAD_CLI, *args], check=True, capture_output=True)


def gerbers():
    folder = OUT / "proto75-gerbers"
    folder.mkdir(parents=True)
    cli("pcb", "export", "gerbers", "--layers", LAYERS, "--subtract-soldermask", "-o", f"{folder}/", str(PCB))
    cli("pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th", "--generate-map",
        "--map-format", "gerberx2", "-o", f"{folder}/", str(PCB))
    with zipfile.ZipFile(OUT / "proto75-gerbers.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for path in sorted(folder.iterdir()):
            archive.write(path, path.name)


def excluded_references():
    """Footprints marked excluded from the BOM (the stabilizers). The schematic doesn't carry the flag."""
    board = pcbnew.LoadBoard(str(PCB))
    return {footprint.GetReference() for footprint in board.GetFootprints() if footprint.IsExcludedFromBOM()}


def bom():
    """JLCPCB's BOM columns, one line per part number."""
    raw = OUT / "bom-raw.csv"
    cli("sch", "export", "bom", "--fields", "Reference,${QUANTITY},MPN,LCSC,Value,Footprint",
        "--labels", "Designator,Qty,MPN,LCSC,Value,Footprint", "--group-by", "Value,MPN",
        "--exclude-dnp", "-o", str(raw), str(SCHEMATIC))
    excluded = excluded_references()
    # LCSC part number to its comment, footprint, and designators.
    parts = {}
    with raw.open(encoding="utf-8") as source:
        for row in csv.DictReader(source):
            footprint = row["Footprint"].split(":")[-1]
            references = expand(row["Designator"]) - excluded
            if not references:
                continue
            if not row["LCSC"]:
                sys.exit(f"No LCSC part number in the schematic for {', '.join(sorted(references, key=natural))}")
            part = parts.setdefault(row["LCSC"], [row["MPN"] or row["Value"], footprint, set()])
            part[2] |= references
    raw.unlink()
    designators = {}
    with (OUT / "proto75-bom-jlcpcb.csv").open("w", newline="", encoding="utf-8") as jlcpcb_file:
        # JLCPCB wants every designator listed, not ranges.
        jlcpcb = csv.writer(jlcpcb_file)
        jlcpcb.writerow(["Comment", "Designator", "Footprint", "LCSC Part #"])
        for lcsc, (comment, footprint, references) in parts.items():
            jlcpcb.writerow([comment, ",".join(sorted(references, key=natural)), footprint, lcsc])
            designators.update(dict.fromkeys(references, lcsc))
    # Designator to LCSC part number.
    return designators


def natural(reference):
    """'C10' sorts after 'C9'."""
    prefix = reference.rstrip("0123456789")
    return prefix, int(reference[len(prefix):])


def expand(field):
    """'C1-C3,C9' to {'C1', 'C2', 'C3', 'C9'}."""
    result = set()
    for part in field.split(","):
        if "-" in part:
            start, end = part.split("-")
            prefix = start.rstrip("0123456789")
            result.update(f"{prefix}{number}" for number in range(int(start[len(prefix):]), int(end[len(prefix):]) + 1))
        else:
            result.add(part)
    return result


def part_centers():
    """Body centers for the parts whose footprint origin isn't JLCPCB's, in the position file's frame: the
    hotswap sockets (midpoint of the two plated pin holes, about 3.8 mm from the switch center origin) and
    the encoder (its shaft, midway between the mounting pins, where the origin is pin A)."""
    board = pcbnew.LoadBoard(str(PCB))
    centers = {}
    for footprint in board.GetFootprints():
        name = footprint.GetFPIDAsString().split(":")[-1]
        if name.startswith("SW_MX_HS"):
            holes = [pad.GetPosition() for pad in footprint.Pads() if pad.GetAttribute() == pcbnew.PAD_ATTRIB_PTH]
        elif name.startswith("RotaryEncoder"):
            holes = [pad.GetPosition() for pad in footprint.Pads() if pad.GetNumber() == "MP"]
        else:
            continue
        x = pcbnew.ToMM(sum(hole.x for hole in holes)) / len(holes)
        y = pcbnew.ToMM(sum(hole.y for hole in holes)) / len(holes)
        # The position file has Y pointing up.
        centers[footprint.GetReference()] = (x, -y)
    return centers


def placement(designators):
    """JLCPCB's CPL columns for every part in the BOM. Every part is on the bottom, except the encoder."""
    raw = OUT / "pos-raw.csv"
    cli("pcb", "export", "pos", "--side", "both", "--format", "csv", "--units", "mm", "--exclude-dnp", "-o", str(raw), str(PCB))
    centers = part_centers()
    placed = set()
    with (raw.open(encoding="utf-8") as source,
          (OUT / "proto75-cpl-jlcpcb.csv").open("w", newline="", encoding="utf-8") as jlcpcb_file):
        jlcpcb = csv.writer(jlcpcb_file)
        jlcpcb.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for row in csv.DictReader(source):
            reference = row["Ref"]
            if reference not in designators:
                continue
            x, y = centers.get(reference, (float(row["PosX"]), float(row["PosY"])))
            position = [reference, f"{x:.3f}mm", f"{y:.3f}mm", "Top" if row["Side"] == "top" else "Bottom"]
            offset = JLCPCB_ROTATION.get(designators[reference], 0)
            rotation = offset + float(row["Rot"]) if row["Side"] == "top" else offset - float(row["Rot"])
            jlcpcb.writerow([*position, f"{rotation % 360:g}"])
            placed.add(reference)
    raw.unlink()
    return placed


def main():
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    gerbers()
    designators = bom()
    placed = placement(designators)
    missing = set(designators) - placed
    if missing:
        sys.exit(f"In the BOM but not in the placement file: {', '.join(sorted(missing))}")
    print(f"Wrote {OUT}: {len(designators)} parts placed")


if __name__ == "__main__":
    main()
