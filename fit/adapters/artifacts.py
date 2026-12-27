import hashlib
import json
import re

FILES = ("fit.cbm", "risk.cbm", "metrics.json", "release.json")


def verify_report(manifest: bytes, metrics: bytes) -> tuple[dict, dict]:
    info = json.loads(manifest)
    if not re.fullmatch(r"[a-f0-9]{16}", info["version"]):
        raise ValueError("version identifier")
    if hashlib.sha256(metrics).hexdigest() != info.get("metrics_sha256"):
        raise ValueError("metrics digest")
    report = json.loads(metrics)
    if any(info[k] != report[k] for k in ("version", "source")):
        raise ValueError("metrics version or source")
    return info, report


def verify_bundle(objects: dict[str, bytes]) -> dict:
    info, _ = verify_report(objects["release.json"], objects["metrics.json"])
    for name in ("fit", "risk"):
        if hashlib.sha256(objects[name + ".cbm"]).hexdigest() != info["hashes"][name]:
            raise ValueError("weights changed")
    return info
