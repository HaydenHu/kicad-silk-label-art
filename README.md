# Silkscreen Label Art

A KiCad 11 action plugin that decorates **native, fully editable** silkscreen text labels and auto-generates net-name labels from selected pads — all through the KiCad 11 IPC API (`kipy`), with no legacy SWIG `pcbnew` dependency.

## Features

- **Editable text**: labels stay native KiCad text boxes / text items — double-click to edit, no baked graphics.
- **End caps**: triangle, pointed, semicircle, hex point, notch, chamfer and flat caps on both ends; cap length is adjustable.
- **Reverse video (knockout)**: KiCad's native knockout text fills the box with silk and punches the glyphs out. The decorative frame is a single polygon with a hollow middle, so the text stays legible.
- **Batch from pads**: select multiple pads (or whole footprints) and generate a label per net along the component row, with automatic overlap avoidance.
- **Per-pad layer detection**: the silkscreen side is decided strictly by each pad's own copper layer (`padstack.layers`) — front pads go to `F.SilkS`, back pads to `B.SilkS` (mirrored), and through-hole pads get a label on both sides. This is never inferred from the parent footprint.
- **Flexible placement**: auto/top/bottom/left/right direction, optional 90° rotation and 180° mirroring, configurable offset, gap and sizes.
- **Undo-friendly**: generated items are grouped and committed in one transaction.

## Installation

Copy this folder into your KiCad 11 3rdparty plugins directory:

```
<user documents>/KiCad/11.0/3rdparty/plugins/com_workbuddy_silk_label_art/
```

Then restart KiCad 11. The plugin adds a toolbar button in the PCB editor.

Dependencies are installed automatically by KiCad into the plugin's Python environment; see `requirements.txt`. Note that `kipy` is bundled with KiCad 11 and must **not** be replaced by the broken PyPI `kicad-python` 0.9.3 wheel.

## Usage

1. Open a board in the PCB editor.
2. Either select existing text boxes / text items to decorate, or select one or more pads / footprints to generate net labels.
3. Click the **Silkscreen Label Art** toolbar button.
4. Adjust the style parameters in the dialog (two columns: label style and multi-pad parameters), then apply.

While any KiCad window is the foreground application, the dialog is temporarily made topmost (WS_EX_TOPMOST) so the PCB editor can never cover it; the flag is dropped as soon as another application is foreground, so normal applications behave as usual. The dialog re-checks its real topmost style on every poll (0.4 s) and on every activation, so window round trips (e.g. through the 3D viewer) or a silently cleared flag self-heal within one interval. The status bar and preview also auto-refresh whenever the selection changes. The window title shows the plugin version (e.g. `v1.0.5`), and the dialog logs a version marker on its first line so you can confirm the loaded code version. The preview header's source description ("Text boxes", "Footprint pad nets", "Pad nets", "Selected text", "Sample") follows the selected UI language as well.

### Language / Settings

Click the **Settings** icon next to the **Refresh** icon in the status bar (hover for a tooltip) to choose the interface language:
**Follow system** (default), **简体中文**, or **English**. The choice is saved in
`settings.json` and applies immediately without restarting KiCad.

## Tests

Pure-geometry and mock-based tests need no live KiCad connection:

```bash
python -m unittest tests.test_cap_geometry tests.test_footprint_expansion tests.test_i18n -q
```

The regression tests in `test_footprint_expansion.py` build **real `kipy` Pad objects** to verify per-pad copper-layer detection — a plain mock once masked a bug where every pad was misdetected as front-side.
