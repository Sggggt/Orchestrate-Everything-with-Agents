"""Build the public Android update record from the tagged source and signed APK digest."""

import json
import re
from pathlib import Path


def android_manifest(version: str, digest: str) -> bytes:
    if not re.fullmatch(r"[0-9a-f]{64}", digest):
        raise ValueError("Expected the SHA-256 of the signed Android APK")
    gradle = (Path(__file__).resolve().parents[1] / "mobile/app/build.gradle").read_text(encoding="utf-8")
    package = re.search(r"""^\s*applicationId ['"]([^'"]+)['"]""", gradle, re.M)
    name = re.search(r"""^\s*versionName ['"]([^'"]+)['"]""", gradle, re.M)
    code = re.search(r"^\s*versionCode ([0-9]+)$", gradle, re.M)
    if not (package and package[1] == "org.oea.mobile" and name and name[1] == version
            and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+", version) and code and 0 < int(code[1]) <= 2100000000):
        raise ValueError("Check Android application ID, version name and version code")
    record = {"schema": 1, "package": package[1], "version": version,
              "versionCode": int(code[1]), "sha256": digest}
    return (json.dumps(record, indent=2) + "\n").encode("ascii")
