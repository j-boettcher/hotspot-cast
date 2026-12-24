#!/bin/zsh
# Double-click to start streaming in Terminal. Ctrl-C or closing the window stops it.
cd "${0:A:h}" && exec .venv/bin/python hotspotcast.py "$@"
