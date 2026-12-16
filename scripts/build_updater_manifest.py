#!/usr/bin/env python3
"""Collect per-platform Tauri v2 updater artifacts and merge into a unified latest.json.

Why this exists:
    Running ``tauri-apps/tauri-action`` across 3 parallel matrix jobs (macOS arm64,
    macOS Intel x64, Windows x64) with ``includeUpdaterJson: true`` causes parallel
    jobs to race on and overwrite ``latest.json`` (and risks macOS ``.app.tar.gz``
    filename collisions).

    Instead, each build job runs ``collect`` to normalize its signed updater bundle
    and signature into a platform-unique asset name, and the final sequential
    ``publish-release`` job runs ``merge`` to emit a single validated Tauri v2
    ``latest.json`` covering all platforms.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import shutil
import sys
from urllib.parse import quote

SUPPORTED_PLATFORMS = ("darwin-aarch64", "darwin-x86_64", "windows-x86_64")

PLATFORM_ARCH_SUFFIX = {
    "darwin-aarch64": "aarch64",
    "darwin-x86_64": "x64",
    "windows-x86_64": "x64",
}


def normalize_version(version_or_tag: str) -> str:
    return version_or_tag.strip().lstrip("vV")


def _find_signed_pair(bundle_dir: Path, platform: str) -> tuple[Path, Path, str]:
    """Locate ``(bundle_path, sig_path, kind)`` for a Tauri v2 target bundle directory."""
    if platform in ("darwin-aarch64", "darwin-x86_64"):
        macos_dir = bundle_dir / "macos"
        if macos_dir.is_dir():
            for sig in sorted(macos_dir.glob("*.app.tar.gz.sig")):
                artifact = sig.with_suffix("")
                if artifact.is_file():
                    return artifact, sig, "macos-tar"
        raise FileNotFoundError(
            f"No signed macOS updater bundle (*.app.tar.gz + .sig) found under {macos_dir}"
        )

    if platform == "windows-x86_64":
        # Prefer NSIS (-setup.exe) because tauri.conf.json configures NSIS currentUser installs;
        # fall back to MSI if NSIS is unavailable.
        nsis_dir = bundle_dir / "nsis"
        if nsis_dir.is_dir():
            for sig in sorted(nsis_dir.glob("*-setup.exe.sig")):
                artifact = sig.with_suffix("")
                if artifact.is_file():
                    return artifact, sig, "windows-nsis"
            for sig in sorted(nsis_dir.glob("*.exe.sig")):
                artifact = sig.with_suffix("")
                if artifact.is_file():
                    return artifact, sig, "windows-nsis"

        msi_dir = bundle_dir / "msi"
        if msi_dir.is_dir():
            for sig in sorted(msi_dir.glob("*.msi.sig")):
                artifact = sig.with_suffix("")
                if artifact.is_file():
                    return artifact, sig, "windows-msi"

        raise FileNotFoundError(
            f"No signed Windows updater bundle (nsis/*.exe.sig or msi/*.msi.sig) found under {bundle_dir}"
        )

    raise ValueError(f"Unsupported updater platform: {platform}")


def canonical_asset_name(product_prefix: str, version: str, platform: str, kind: str) -> str:
    clean_ver = normalize_version(version)
    arch = PLATFORM_ARCH_SUFFIX[platform]
    if kind == "macos-tar":
        return f"{product_prefix}_{clean_ver}_{arch}.app.tar.gz"
    if kind == "windows-nsis":
        return f"{product_prefix}_{clean_ver}_{arch}-setup.exe"
    if kind == "windows-msi":
        return f"{product_prefix}_{clean_ver}_{arch}.msi"
    raise ValueError(f"Unsupported updater artifact kind: {kind}")


def collect_platform_artifact(
    *,
    bundle_dir: Path,
    platform: str,
    version: str,
    out_dir: Path,
    product_prefix: str = "OpenReview.Tracker",
) -> dict[str, str]:
    """Copy a platform's signed updater artifact + .sig with canonical names and emit metadata."""
    artifact_src, sig_src, kind = _find_signed_pair(bundle_dir, platform)
    signature = sig_src.read_text(encoding="utf-8").strip()
    if not signature:
        raise ValueError(f"Signature file is empty: {sig_src}")

    asset_name = canonical_asset_name(product_prefix, version, platform, kind)
    out_dir.mkdir(parents=True, exist_ok=True)

    artifact_dst = out_dir / asset_name
    sig_dst = out_dir / f"{asset_name}.sig"
    shutil.copy2(artifact_src, artifact_dst)
    sig_dst.write_text(signature + "\n", encoding="utf-8")

    meta = {
        "platform": platform,
        "asset_name": asset_name,
        "signature": signature,
        "kind": kind,
        "version": normalize_version(version),
    }
    meta_path = out_dir / f"updater-meta-{platform}.json"
    meta_path.write_text(json.dumps(meta, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return meta


def build_release_download_url(repo: str, tag: str, asset_name: str) -> str:
    clean_repo = repo.strip().strip("/")
    clean_tag = tag.strip()
    encoded_tag = quote(clean_tag, safe="")
    encoded_asset = quote(asset_name, safe="._-")
    return f"https://github.com/{clean_repo}/releases/download/{encoded_tag}/{encoded_asset}"


def merge_updater_manifest(
    *,
    input_dir: Path,
    version: str,
    tag: str,
    repo: str,
    notes: str = "",
    pub_date: str | None = None,
    require_platforms: list[str] | None = None,
) -> dict[str, object]:
    """Merge all ``updater-meta-*.json`` files under ``input_dir`` into a Tauri v2 manifest."""
    meta_files = sorted(input_dir.rglob("updater-meta-*.json"))
    if not meta_files:
        raise FileNotFoundError(f"No updater-meta-*.json files found under {input_dir}")

    platforms: dict[str, dict[str, str]] = {}
    for meta_file in meta_files:
        data = json.loads(meta_file.read_text(encoding="utf-8"))
        platform = str(data.get("platform", "")).strip()
        asset_name = str(data.get("asset_name", "")).strip()
        signature = str(data.get("signature", "")).strip()
        if not platform or not asset_name or not signature:
            raise ValueError(f"Malformed updater metadata in {meta_file}")
        if platform in platforms:
            raise ValueError(f"Duplicate updater metadata for platform '{platform}'")
        platforms[platform] = {
            "signature": signature,
            "url": build_release_download_url(repo, tag, asset_name),
        }

    if require_platforms:
        missing = [p for p in require_platforms if p not in platforms]
        if missing:
            raise ValueError(
                f"Updater manifest missing required platform(s): {', '.join(missing)} "
                f"(found: {', '.join(sorted(platforms))})"
            )

    timestamp = (
        pub_date.strip()
        if pub_date and pub_date.strip()
        else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    )
    clean_notes = notes.strip() or f"OpenReview Tracker {tag.strip()} is now available."

    return {
        "version": normalize_version(version),
        "notes": clean_notes,
        "pub_date": timestamp,
        "platforms": dict(sorted(platforms.items())),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build multi-platform Tauri v2 updater latest.json")
    sub = parser.add_subparsers(dest="command", required=True)

    p_collect = sub.add_parser("collect", help="Collect one platform's signed updater artifact")
    p_collect.add_argument("--bundle-dir", required=True, help="Path to target/<triple>/release/bundle")
    p_collect.add_argument("--platform", required=True, choices=SUPPORTED_PLATFORMS)
    p_collect.add_argument("--version", required=True, help="Release version or tag (e.g. 0.1.2 or v0.1.2)")
    p_collect.add_argument("--out-dir", required=True, help="Directory to store normalized artifact + metadata")
    p_collect.add_argument("--product-prefix", default="OpenReview.Tracker")

    p_merge = sub.add_parser("merge", help="Merge collected platform metadata into latest.json")
    p_merge.add_argument("--input-dir", required=True, help="Directory containing downloaded updater artifacts")
    p_merge.add_argument("--version", required=True, help="Release version or tag (e.g. 0.1.2 or v0.1.2)")
    p_merge.add_argument("--tag", required=True, help="GitHub Release tag (e.g. v0.1.2)")
    p_merge.add_argument("--repo", required=True, help="GitHub repository slug (owner/name)")
    p_merge.add_argument("--notes-file", default="", help="Optional file containing updater release notes")
    p_merge.add_argument("--pub-date", default="", help="Optional ISO-8601 UTC pub_date override")
    p_merge.add_argument(
        "--require-platforms",
        default="",
        help="Comma-separated platform keys that must be present (e.g. darwin-aarch64,darwin-x86_64,windows-x86_64)",
    )
    p_merge.add_argument("--output", required=True, help="Destination path for latest.json")

    args = parser.parse_args(argv)

    if args.command == "collect":
        meta = collect_platform_artifact(
            bundle_dir=Path(args.bundle_dir),
            platform=args.platform,
            version=args.version,
            out_dir=Path(args.out_dir),
            product_prefix=args.product_prefix,
        )
        print(f"Collected {meta['platform']} -> {meta['asset_name']}")
        return 0

    if args.command == "merge":
        notes = ""
        if args.notes_file:
            nf = Path(args.notes_file)
            if nf.is_file():
                notes = nf.read_text(encoding="utf-8")
        req = [p.strip() for p in args.require_platforms.split(",") if p.strip()]
        manifest = merge_updater_manifest(
            input_dir=Path(args.input_dir),
            version=args.version,
            tag=args.tag,
            repo=args.repo,
            notes=notes,
            pub_date=args.pub_date or None,
            require_platforms=req or None,
        )
        out_path = Path(args.output)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(
            f"Wrote {out_path} for v{manifest['version']} with platforms: "
            + ", ".join(manifest["platforms"].keys())
        )
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
