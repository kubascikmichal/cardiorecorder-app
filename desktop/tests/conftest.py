import os

# Headless Qt for CI and local test runs.
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
