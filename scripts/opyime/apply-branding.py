#!/usr/bin/env python3
"""Apply the small OPYIME identity patch to a freshly checked-out CyIME tag.

Safe to run repeatedly. Fails closed when upstream changes an expected anchor.
"""
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[2]
GRADLE = ROOT / "app/build.gradle.kts"
STRINGS = ROOT / "app/src/main/res/values/strings.xml"
ACTIVITY = ROOT / "app/src/main/java/com/kingzcheung/xime/MainActivity.kt"

def read(path: Path) -> str:
    if not path.is_file():
        raise SystemExit(f"::error::Missing expected source file: {path.relative_to(ROOT)}")
    return path.read_text(encoding="utf-8")

def write_if_changed(path: Path, old: str, new: str) -> None:
    if old != new:
        path.write_text(new, encoding="utf-8")
        print(f"Patched {path.relative_to(ROOT)}")
    else:
        print(f"Already patched: {path.relative_to(ROOT)}")

# Keep the Kotlin namespace and all source package paths unchanged.
gradle = read(GRADLE)
id_line = re.compile(r'(?m)^([ \t]*applicationId[ \t]*=[ \t]*)"([^"]+)"[ \t]*$')
ids = list(id_line.finditer(gradle))
if len(ids) != 1:
    raise SystemExit("::error::Expected exactly one applicationId assignment in app/build.gradle.kts")
current_id = ids[0].group(2)
if current_id not in ("com.cyletix.cyime", "com.offline.opyime"):
    raise SystemExit(f"::error::Unexpected upstream applicationId: {current_id}")
gradle_new = id_line.sub(r'\g<1>"com.offline.opyime"', gradle, count=1)

name_line = re.compile(r'(?m)^([ \t]*val appName[ \t]*=[ \t]*)"([^"]+)"[ \t]*$')
names = list(name_line.finditer(gradle_new))
if len(names) != 1:
    raise SystemExit("::error::Expected exactly one APK appName declaration in app/build.gradle.kts")
current_name = names[0].group(2)
if current_name not in ("CyIME", "OPYIME离线版"):
    raise SystemExit(f"::error::Unexpected APK appName: {current_name}")
gradle_new = name_line.sub(r'\g<1>"OPYIME离线版"', gradle_new, count=1)
write_if_changed(GRADLE, gradle, gradle_new)

STRING_FILES = [
    STRINGS,
    ROOT / "app/src/main/res/values-en/strings.xml",
    ROOT / "app/src/main/res/values-ja/strings.xml",
    ROOT / "app/src/main/res/values-b+zh+Hant/strings.xml",
]
for string_file in STRING_FILES:
    strings = read(string_file)
    if "CyIME" in strings:
        strings_new = strings.replace("CyIME", "OPYIME离线版")
    elif "OPYIME离线版" in strings:
        strings_new = strings
    else:
        raise SystemExit(f"::error::Could not find app identity strings in {string_file.relative_to(ROOT)}")
    write_if_changed(string_file, strings, strings_new)

activity = read(ACTIVITY)
warning_calls = list(re.finditer(r'(?m)^[ \t]*com\.kingzcheung\.xime\.security\.InstallIntegrityWarning\(\)[ \t]*\n?', activity))
if len(warning_calls) > 1:
    raise SystemExit("::error::Found multiple InstallIntegrityWarning calls; review upstream changes")
if warning_calls:
    start = warning_calls[0].start()
    # Remove the immediately preceding explanatory comment, if it is the known warning comment.
    prefix = activity[:start]
    comment = re.search(r'(?m)^[ \t]*// 装的不是作者签名的包就提示（每次打开设置一次）。\n$', prefix)
    if comment and comment.end() == start:
        start = comment.start()
    activity_new = activity[:start] + activity[warning_calls[0].end():]
else:
    activity_new = activity
write_if_changed(ACTIVITY, activity, activity_new)


def patch_offline_model_download() -> None:
    """Prefer pinned ModelScope mirrors without depending on upstream URL hosts."""
    path = ROOT / "scripts/prepare-bundled-models.py"
    source = read(path)
    marker = "# OPYIME: prefer ModelScope mirrors when available."
    if marker in source:
        print(f"Already patched: {path.relative_to(ROOT)} (ModelScope-first)")
        return

    anchor = "    for candidate in dict.fromkeys([url, *mirrors]):"
    if source.count(anchor) != 1:
        raise SystemExit(
            "::error::Could not uniquely locate the bundled-model download loop; "
            "review the upstream prepare-bundled-models.py before updating this patch."
        )

    replacement = """    # OPYIME: prefer ModelScope mirrors when available.
    from urllib.parse import urlsplit

    def is_modelscope(candidate):
        host = (urlsplit(candidate).hostname or "").lower()
        return host == "modelscope.cn" or host.endswith(".modelscope.cn")

    candidates = sorted(
        dict.fromkeys([url, *mirrors]),
        key=lambda candidate: not is_modelscope(candidate),
    )
    for candidate in candidates:"""
    patched = source.replace(anchor, replacement, 1)
    write_if_changed(path, source, patched)

patch_offline_model_download()

print("OPYIME patch applied. InstallIntegrity.kt and OFFICIAL_CERTS were not modified.")
