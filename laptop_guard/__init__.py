"""Be Right Back: watches an unattended laptop and alerts its owner."""
import os

# Keeps MediaPipe's start-up messages off the console. Must be set before it is imported.
os.environ.setdefault("GLOG_minloglevel", "2")
os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

__version__ = "2.1.2"
