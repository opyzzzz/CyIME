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
    """Prefer pinned ModelScope mirrors across current and legacy model packers."""
    path = ROOT / "scripts/prepare-bundled-models.py"
    source = read(path)
    marker = "# OPYIME: prefer ModelScope mirrors when available."
    if marker in source:
        print(f"Already patched: {path.relative_to(ROOT)} (ModelScope-first)")
        return

    # Current packer already exposes a URL/mirrors candidate loop.
    anchor = "    for candidate in dict.fromkeys([url, *mirrors]):"
    if source.count(anchor) == 1:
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
        return

    # Legacy packer (e.g. tag 1.16.12) discarded ModelFile.mirrors and had
    # a single-source download(). Wrap its catalog/download functions rather
    # than depending on the newer packer's implementation details.
    legacy_download = "def download(url, target, sha):"
    legacy_call = "                download(info['url'], cached, info['sha256'])"
    main_guard = "if __name__ == '__main__':"
    if (source.count(legacy_download) != 1
            or source.count(legacy_call) != 1
            or source.count(main_guard) != 1):
        raise SystemExit(
            "::error::Unsupported bundled-model packer layout; "
            "review prepare-bundled-models.py before updating this compatibility patch."
        )

    legacy_patch = r'''
# OPYIME: prefer ModelScope mirrors when available.
from urllib.parse import urlsplit

_original_catalog = catalog
_original_download = download


def _opyime_model_file_mirrors(model_id, file_name):
    catalog_paths = (
        ROOT / "app/src/main/java/com/kingzcheung/xime/model/BuiltinModelCatalog.kt",
        ROOT / "app/src/main/java/com/kingzcheung/xime/speech/SpeechModelCatalog.kt",
    )
    mirror_constants_path = ROOT / "app/src/main/java/com/kingzcheung/xime/model/DownloadMirrors.kt"
    mirror_constants_source = mirror_constants_path.read_text(encoding="utf-8")
    match = re.search(r'const val CYIME_MODELSCOPE = "([^"]+)"', mirror_constants_source)
    modelscope_base = match.group(1) if match else None

    for catalog_path in catalog_paths:
        if not catalog_path.is_file():
            continue
        catalog_source = catalog_path.read_text(encoding="utf-8")
        constants = dict(re.findall(r'const val (\w+) = "([^"]+)"', catalog_source))
        for model_block in catalog_source.split("ModelInfo(")[1:]:
            model_literal = re.match(r'"([^"]+)"', model_block)
            model_constants = dict(re.findall(r'const val (\w+) = "([^"]+)"', catalog_source))
            model_key = model_literal.group(1) if model_literal else ""
            if not model_key:
                key_match = re.match(r'(\w+)', model_block)
                model_key = constants.get(key_match.group(1), "") if key_match else ""
            if model_key != model_id:
                continue
            model_block = "ModelVersion(".join(model_block.split("ModelVersion(")[:2])
            needle = 'ModelFile("' + file_name + '"'
            position = model_block.find(needle)
            if position < 0:
                return []
            opening = model_block.find("(", position)
            depth = 0
            in_string = False
            escaped = False
            closing = None
            for index in range(opening, len(model_block)):
                char = model_block[index]
                if in_string:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == '"':
                        in_string = False
                    continue
                if char == '"':
                    in_string = True
                elif char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                    if depth == 0:
                        closing = index
                        break
            if closing is None:
                return []
            constructor = model_block[position:closing + 1]
            mirrors_match = re.search(r'\bmirrors\s*=\s*listOf\((.*?)\)', constructor, re.S)
            if not mirrors_match:
                return []
            mirrors = []
            for prefix, value in re.findall(
                    r'(?:(DownloadMirrors\.CYIME_MODELSCOPE|[A-Za-z_]\w*)\s*\+\s*)?"([^"]+)"',
                    mirrors_match.group(1)):
                if prefix == "DownloadMirrors.CYIME_MODELSCOPE":
                    base = modelscope_base
                else:
                    base = constants.get(prefix, "") if prefix else ""
                candidate = base + value
                if candidate:
                    mirrors.append(candidate)
            return mirrors
    return []


def catalog():
    models = _original_catalog()
    for model in models:
        for info in model["files"]:
            info["mirrors"] = _opyime_model_file_mirrors(model["id"], info["name"])
    return models


def download(url, target, sha, mirrors=()):
    if target.is_file() and digest(target) == sha:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_suffix(target.suffix + ".part")
    unique = dict.fromkeys([url, *mirrors])
    candidates = sorted(
        unique,
        key=lambda candidate: not (
            (urlsplit(candidate).hostname or "").lower() == "modelscope.cn"
            or (urlsplit(candidate).hostname or "").lower().endswith(".modelscope.cn")
        ),
    )
    failures = []
    for candidate in candidates:
        try:
            print(f"Downloading {target.name} from {urlsplit(candidate).hostname}", flush=True)
            with urllib.request.urlopen(candidate, timeout=180) as src, temporary.open("wb") as dst:
                shutil.copyfileobj(src, dst)
            if digest(temporary) != sha:
                raise ValueError(f"Checksum mismatch: {target.name} from {urlsplit(candidate).hostname}")
            temporary.replace(target)
            return
        except Exception as error:
            failures.append(f"{candidate}: {error}")
            temporary.unlink(missing_ok=True)
            print(f"Download source failed; trying next mirror: {error}", flush=True)
    raise ValueError("All download sources failed for " + target.name + ": " + " | ".join(failures))


'''
    patched = source.replace(main_guard, legacy_patch + main_guard, 1)
    patched = patched.replace(legacy_call, "                download(info['url'], cached, info['sha256'], info.get('mirrors', ()))", 1)
    write_if_changed(path, source, patched)

patch_offline_model_download()

print("OPYIME patch applied. InstallIntegrity.kt and OFFICIAL_CERTS were not modified.")
