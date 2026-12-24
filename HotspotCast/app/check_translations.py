"""Checks that every text in the Swift code is translated into every language and vice versa."""
import json, re, subprocess, sys
from pathlib import Path

app = Path(__file__).resolve().parent


def read(path):
    return json.loads(subprocess.run(["plutil", "-convert", "json", "-o", "-", path],
                                     check=True, capture_output=True).stdout)


def placeholders(text):
    return re.findall(r"%[@d%]", text)


used = {key for file in app.glob("*.swift") if file.name != "Localization.swift"
        for key in re.findall(r'\bL\("((?:[^"\\]|\\.)*)"', file.read_text())}
permissions = read(app / "en.lproj/InfoPlist.strings").keys()
problems, languages = [], []
for folder in sorted(app.glob("*.lproj")):
    language = folder.stem
    if read(folder / "InfoPlist.strings").keys() != permissions:
        problems.append(f"{language}: InfoPlist.strings is incomplete")
    if language == "en":
        continue  # the texts in the code
    languages.append(language)
    strings = read(folder / "Localizable.strings")
    problems += [f"{language}: missing: {k}" for k in sorted(used - strings.keys())]
    problems += [f"{language}: unused: {k}" for k in sorted(strings.keys() - used)]
    problems += [f"{language}: different placeholders: {k}" for k, v in strings.items()
                 if placeholders(k) != placeholders(v)]
print("\n".join(problems) or f"{len(used)} texts, translations ok: {', '.join(languages)}")
sys.exit(bool(problems))
