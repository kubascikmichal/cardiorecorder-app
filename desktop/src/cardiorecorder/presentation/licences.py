"""Third-party software in this app."""

LICENCES = """\
CardioRecorder is released under the MIT licence. It uses this third-party software:

Python - PSF License
Qt 6 and PySide6 - GNU LGPL v3
NumPy, SciPy, pyzmq - BSD 3-Clause
libzmq - Mozilla Public License 2.0
pyqtgraph, pydantic - MIT
msgpack - Apache License 2.0
BrainAccess SDK - Copyright (c) 2023-2026 Neurotechnology, proprietary licence

Qt and PySide6 are linked dynamically; their libraries in the program folder can be replaced
by other compatible versions. Source code: https://code.qt.io

The BrainAccess SDK may be used and passed on only as a part of this app. It must not be reverse
engineered, decompiled or disassembled. Neurotechnology provides it without any warranty and is
not liable for damage from its use.

The ECG methods follow published algorithms (Pan-Tompkins 1985; Dash et al. 2009).
"""
