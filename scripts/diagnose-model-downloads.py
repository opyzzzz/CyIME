#!/usr/bin/env python3
"""Diagnose pinned model download URLs without changing the build or catalog."""
import argparse
import hashlib
import json
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CATALOGS = [
    ROOT / "app/src/main/java/com/kingzcheung/xime/model/BuiltinModelCatalog.kt",
    ROOT / "app/src/main/java/com/kingzcheung/xime/speech/SpeechModelCatalog.kt",
]
MIRROR_SOURCE = ROOT / "app/src/main/java/com/kingzcheung/xime/model/DownloadMirrors.kt"


def kotlin_calls(source, name):
    """Yield complete name(...) expressions, respecting nested parentheses and strings."""
    token = name + "("
    pos = 0
    while True:
        start = source.find(token, pos)
        if start < 0:
            return
        i = start + len(token)
        depth, quoted, escaped = 1, False, False
        while i < len(source) and depth:
            ch = source[i]
            if quoted:
                if escaped:
                    escaped = False
                elif ch == "\\\\":
                    escaped = True
                elif ch == '"':
                    quoted = False
            else:
                if ch == '"':
                    quoted = True
                elif ch == '(':
                    depth += 1
                elif ch == ')':
                    depth -= 1
            i += 1
        if depth == 0:
            yield source[start:i]
            pos = i
        else:
            return


def split_args(text):
    parts, start, depth, quoted, escaped = [], 0, 0, False, False
    for i, ch in enumerate(text):
        if quoted:
            if escaped:
                escaped = False
            elif ch == "\\\\":
                escaped = True
            elif ch == '"':
                quoted = False
        else:
            if ch == '"':
                quoted = True
            elif ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth -= 1
            elif ch == ',' and depth == 0:
                parts.append(text[start:i].strip())
                start = i + 1
    parts.append(text[start:].strip())
    return parts


def string_value(expr, constants):
    expr = expr.strip()
    match = re.fullmatch(r'"([^"\\\\]*(?:\\\\.[^"\\\\]*)*)"', expr)
    if match:
        return bytes(match.group(1), "utf-8").decode("unicode_escape")
    match = re.fullmatch(r'(\\w+)\\s*\\+\\s*"([^"]*)"', expr)
    if match and match.group(1) in constants:
        return constants[match.group(1)] + match.group(2)
    match = re.fullmatch(r'(?:DownloadMirrors\\.)?(\\w+)', expr)
    if match and match.group(1) in constants:
        return constants[match.group(1)]
    return None


def parse_catalog():
    result = []
    mirror_text = MIRROR_SOURCE.read_text(encoding="utf-8")
    constants = dict(re.findall(r'const val (\\w+) = "([^"]+)"', mirror_text))
    for path in CATALOGS:
        source = path.read_text(encoding="utf-8")
        constants.update(dict(re.findall(r'const val (\\w+) = "([^"]+)"', source)))
        for call in kotlin_calls(source, "ModelFile"):
            args = split_args(call[len("ModelFile("):-1])
            if len(args) < 4:
                continue
            name = string_value(args[0], constants)
            primary = string_value(args[1], constants)
            sha_match = re.fullmatch(r'"([0-9a-fA-F]{64})"', args[2])
            size_match = re.fullmatch(r'(\\d+)L?', args[3])
            if not name or not sha_match or not size_match:
                continue
            mirrors = []
            for match in re.finditer(r'mirrors\\s*=\\s*listOf\\((.*?)\\)', call, re.S):
                for expr in split_args(match.group(1)):
                    url = string_value(expr, constants)
                    if url:
                        mirrors.append(url)
            result.append({
                "file": name, "primary": primary or "", "mirrors": list(dict.fromkeys(mirrors)),
                "sha256": sha_match.group(1).lower(), "size": int(size_match.group(1)),
                "catalog": path.relative_to(ROOT).as_posix(),
            })
    return result


def redact_url(url):
    from urllib.parse import urlsplit
    p = urlsplit(url)
    return p.scheme + "://" + p.netloc + p.path


def probe(url, expected_sha, expected_size, timeout):
    started = time.monotonic()
    digest = hashlib.sha256()
    size = 0
    request = urllib.request.Request(url, headers={"User-Agent": "CyIME-model-diagnostics/1.0"})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            final_url = redact_url(response.geturl())
            while True:
                chunk = response.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                digest.update(chunk)
        actual = digest.hexdigest()
        return {
            "url": redact_url(url), "final_url": final_url, "http_status": status,
            "bytes": size, "expected_bytes": expected_size, "sha256": actual,
            "expected_sha256": expected_sha, "size_match": size == expected_size,
            "sha256_match": actual == expected_sha,
            "result": "PASS" if size == expected_size and actual == expected_sha else "CONTENT_MISMATCH",
            "seconds": round(time.monotonic() - started, 2),
        }
    except urllib.error.HTTPError as exc:
        return {"url": redact_url(url), "http_status": exc.code, "result": "HTTP_ERROR",
                "error": str(exc), "seconds": round(time.monotonic() - started, 2)}
    except Exception as exc:
        return {"url": redact_url(url), "result": "NETWORK_ERROR",
                "error": f"{type(exc).__name__}: {exc}", "seconds": round(time.monotonic() - started, 2)}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--file", default="3dspeaker_speech_campplus_sv_zh-cn_16k-common.onnx",
                        help="Catalog filename to inspect; use 'all' to inspect every catalogued file")
    parser.add_argument("--timeout", type=int, default=180)
    parser.add_argument("--report", type=Path, default=Path("model-download-diagnostics.json"))
    args = parser.parse_args()

    entries = parse_catalog()
    selected = entries if args.file == "all" else [item for item in entries if item["file"] == args.file]
    if not selected:
        available = sorted({item["file"] for item in entries})
        raise SystemExit("No matching catalog file: " + args.file + "\\nAvailable files include: " + ", ".join(available[:50]))

    report = {"requested_file": args.file, "files": []}
    any_pass = False
    for item in selected:
        print(f"\\n## {item['file']} ({item['catalog']})")
        print(f"Expected: {item['size']:,} bytes | SHA-256 {item['sha256']}")
        urls = list(dict.fromkeys(([item["primary"]] if item["primary"] else []) + item["mirrors"]))
        file_report = {k: v for k, v in item.items() if k != "primary"}
        file_report["sources"] = []
        for index, url in enumerate(urls, 1):
            print(f"[{index}/{len(urls)}] {redact_url(url)}", flush=True)
            outcome = probe(url, item["sha256"], item["size"], args.timeout)
            file_report["sources"].append(outcome)
            print(json.dumps(outcome, ensure_ascii=False), flush=True)
            any_pass = any_pass or outcome["result"] == "PASS"
        file_report["overall"] = "PASS" if any(x["result"] == "PASS" for x in file_report["sources"]) else "NO_VALID_SOURCE"
        report["files"].append(file_report)

    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\\nReport written to {args.report}")
    print("At least one source passed." if any_pass else "No tested source passed checksum and size validation.")
    # A diagnostic run itself succeeds when it produced a report; mismatches are the finding.
    return 0


if __name__ == "__main__":
    sys.exit(main())
