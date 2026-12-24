"""Checks that every text in the Swift code has a German translation and vice versa."""
import json, re, subprocess, sys
from pathlib import Path

app = Path(__file__).resolve().parent
used = {key for file in app.glob("*.swift") if file.name != "Localization.swift"
        for key in re.findall(r'\bL\("((?:[^"\\]|\\.)*)"', file.read_text())}
strings = json.loads(subprocess.run(["plutil", "-convert", "json", "-o", "-", app / "de.lproj/Localizable.strings"],
                                    check=True, capture_output=True).stdout)
problems = [f"missing: {k}" for k in sorted(used - strings.keys())]
problems += [f"unused: {k}" for k in sorted(strings.keys() - used)]
problems += [f"different placeholders: {k}" for k, v in strings.items()
             if re.findall(r"%[@d%]", k) != re.findall(r"%[@d%]", v)]
print("\n".join(problems) or f"{len(used)} translations ok")
sys.exit(bool(problems))
