# CardioRecorder

Measures and records ECG with a BrainAccess headset (for example the EXG8), connected over Bluetooth. In English, Slovak, German and Spanish.

- **Android app** for tablets and phones, in Kotlin and Jetpack Compose: this page. On a phone the panels stack
  and each tab scrolls; CI runs the UI tests on a tablet and a phone emulator.
- **Desktop app** for Linux and Windows, in Python: [desktop/README.md](desktop/README.md).

Both write the same recordings.

> **Informative only.** CardioRecorder is not a medical device and must not be used for diagnosis or treatment decisions. The methods have been tested with synthetic signals only, not yet on people. All limits are placeholders to be agreed with clinicians.

## What the app does

| Tab | What |
|---|---|
| **Devices** | Finds headsets over Bluetooth, shows the live signal, checks electrode impedance and sets the sample rate |
| **ECG** | One lead or 12 leads: live traces, heart rate, beat types, measurements every 10 s (PR, QRS, QT, ST, axis), rhythm and heart rate variability, and findings for a qualified person to review. **ⓘ Electrode placement** shows where the electrodes go |
| **Recordings** | List, viewer, analysis of a whole recording and sharing. Two synthetic examples are included |

**● Record** saves the raw signal and event markers to an XDF file, also with the screen off. XDF files open in pyxdf, MNE and EEGLAB.

12 leads need eight channels: LA, LL and V1–V6. The headset's REF electrode goes on the right arm and bias on the right leg.

## Build

You need JDK 21 or newer and the Android SDK; Android Studio brings both. Open this folder in Android Studio, or use the command line:

```bash
./gradlew :core:test                      # unit tests, no Android needed
./gradlew :app:lintDebug                  # Android lint
./gradlew :app:assembleDebug              # APK in app/build/outputs/apk/debug/
./gradlew :app:connectedDebugAndroidTest  # UI test on an emulator, tablet or phone
```

The UI test uninstalls the app afterwards, which deletes its recordings and settings on that device.

### BrainAccess SDK

Without the SDK the app builds and runs but can't connect to headsets. Unpack BrainAccessKit into `app/libs/`, so that `app/libs/BrainAccessKit-<version>/libs/` exists. The bottom line of the app then shows `BrainAccess SDK: ✓`.

**Never commit the SDK.** Its licence allows sharing it only as part of the app, so the folder is ignored by git. Before giving an APK with the SDK to anyone, add end-user terms that forbid reverse engineering of the SDK and exclude its vendor's liability.

### Try it without a headset

A debug build can use synthetic ECG:

```bash
adb shell am start -S -n io.github.kubascikmichal.cardiorecorder.debug/io.github.kubascikmichal.cardiorecorder.MainActivity --ez demo true
```

### Release signing

Put `storeFile`, `storePassword`, `keyAlias` and `keyPassword` in `keystore.properties` (ignored by git), then run `./gradlew :app:assembleRelease`. Keep a backup of the key: without it, installed apps can't be updated. The version is `appVersion` in `app/build.gradle.kts`.

## Code

| Path | Content |
|---|---|
| `desktop/` | The desktop app |
| `core/` | Pure Kotlin: filters, beat detection, leads, measurements, findings, recording, analysis |
| `app/src/main/.../infrastructure` | Bluetooth, storage and the recording service |
| `app/src/main/.../presentation` | Screens and view models |
| `app/src/brainaccess`, `app/src/nosdk` | Headset connection, and its placeholder when the SDK is missing |

The ECG code started as a copy of the one in NeuroRehab. The two are now separate: a fix in one has to be copied to the other by hand. Recordings keep the same format, so both apps' files can be read the same way.

## Licence

CardioRecorder is released under the [MIT licence](LICENSE). The BrainAccess SDKs aren't part of this repository and have their own licence from Neurotechnology.
