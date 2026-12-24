#!/bin/zsh
# Doppelklick startet die Übertragung, Ctrl-C oder Fenster schließen beendet sie.
cd "${0:A:h}" && exec .venv/bin/python macton.py "$@"
