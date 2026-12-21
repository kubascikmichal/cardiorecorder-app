# CardioRecorder for the desktop

Measures and records ECG with a BrainAccess headset over Bluetooth, on Linux and Windows. Python and Qt, in English, Slovak, German and Spanish.

> **Informative only.** Not a medical device; not for diagnosis or treatment decisions. Tested with a simulated headset and synthetic signals only, not yet with a real headset or on people.

## Run

You need Python 3.12, [uv](https://docs.astral.sh/uv/) and a Bluetooth adapter.

```bash
cd desktop
uv sync
uv run python scripts/build_translations.py   # once, and after changing texts
uv run cardiorecorder
uv run cardiorecorder --demo                  # simulated headset, no hardware needed
```

On Ubuntu and Debian, Qt also needs `sudo apt install libxcb-cursor0`. Without it no window opens.

## Use

1. **Devices**: switch the headset on, press **Search again** and click the headset. It can be connected to one program only, so close BrainAccess Board and the tablet app. Set the sample rate and the channel names, and check the electrode impedance here.
2. **ECG**: choose one lead or 12 leads, set which channel holds which electrode, and press **Start**.
3. **● Record**: saves the raw signal and markers to an XDF file. If the connection drops, the recording waits and goes on when the headset is back; the gap stays visible in the time stamps.
4. **Recordings**: viewer, analysis, export. The files are the same as those of the tablet app and open in pyxdf, MNE and EEGLAB.

Recordings and settings are in `~/.local/share/cardiorecorder` (Windows: `%LOCALAPPDATA%\CardioRecorder`). `CARDIORECORDER_DATA_DIR` sets another folder.

## Develop

```bash
uv run pytest
uv run ruff check . && uv run ruff format --check .
uv run mypy && uv run lint-imports
uv run python scripts/build_translations.py --check
```

| Path in `src/cardiorecorder` | Content |
|---|---|
| `domain`, `processing` | Types and signal processing, without I/O |
| `application` | The engine, its messages and the interfaces it needs |
| `infrastructure` | Headset, storage, connection between the processes |
| `presentation` | Qt screens |
| `processes` | Start of the UI and of the engine process |

The UI starts a separate engine process, which reads the headset and writes the recording. The analysis gives the same numbers as the tablet app; `tests/test_android_parity.py` checks this against results of the Kotlin code in `core/`. If you change a method, change it in both.

The BrainAccess SDK is installed from PyPI (`brainaccess`) and has its own licence from Neurotechnology: it may be passed on only as a part of an app, so never commit its files.
