"""Starts src/dashboard.py. Services set up before 4.5.0 start this file, so it stays here."""
import os
import runpy
import sys

SRC = os.path.join(os.path.dirname(os.path.abspath(__file__)), "src")
sys.path.insert(0, SRC)
runpy.run_path(os.path.join(SRC, "dashboard.py"), run_name="__main__")
