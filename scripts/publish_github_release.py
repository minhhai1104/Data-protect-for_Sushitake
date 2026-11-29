"""One-click GitHub Release publisher for DATA PROTECT.

Prepares and publishes release binaries to GitHub Releases:
Repository: minhhai1104/Data-protect-for_Sushitake
Files:
- dist/DataProtect_Setup_v<version>.exe
- dist/DataProtect_v<version>.zip
- dist/SHA256SUMS.txt

SAFETY NOTICE:
- Dry-run by default. Pass `--publish` to execute actual release publication.
- Strictly requires confirmation before pushing tags or creating releases.
"""

from __future__ import annotations

import argparse
import re
import shutil
import subprocess
import sys
from pathlib import Path

DEFAULT_REPO = "minhhai1104/Data-protect-for_Sushitake"
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))


def get_version() -> str:
    """Read version string from src/__init__.py."""
    init_file = ROOT_DIR / "src" / "__init__.py"
    if init_file.is_file():
        match = re.search(r'__version__\s*=\s*["\']([^"\']+)["\']', init_file.read_text(encoding="utf-8"))
        if match:
            return match.group(1).strip()
    return "3.1.0"


def extract_changelog_section(version: str) -> str:
    """Extract release notes for given version from CHANGELOG.md."""
    changelog = ROOT_DIR / "CHANGELOG.md"
    if not changelog.is_file():
        return f"DATA PROTECT v{version} Release"

    text = changelog.read_text(encoding="utf-8")
    pattern = rf"##\s*\[{re.escape(version)}\][^\n]*\n(.*?)(?=\n##\s*\[|\Z)"
    match = re.search(pattern, text, re.DOTALL)
    if match:
        return match.group(1).strip()
    return f"DATA PROTECT v{version} — Zero-Touch Config Sync & OTA Updates"


def check_gh_installed() -> bool:
    """Verify GitHub CLI is available and authenticated."""
    if not shutil.which("gh"):
        print("[ERROR] GitHub CLI (gh) is not installed or not in PATH.")
        return False

    auth_res = subprocess.run(["gh", "auth", "status"], capture_output=True, text=True, check=False)
    if auth_res.returncode != 0 and "Logged in" not in auth_res.stderr and "Logged in" not in auth_res.stdout:
        print("[ERROR] GitHub CLI is not logged in. Run 'gh auth login' first.")
        print(auth_res.stderr or auth_res.stdout)
        return False
    return True


def ensure_sha256sums(dist_dir: Path, version: str) -> Path:
    """Ensure dist/SHA256SUMS.txt exists and only contains current version hashes."""
    from build_package import generate_sha256sums

    return generate_sha256sums(dist_dir, version=version)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish DATA PROTECT release to GitHub via gh CLI.")
    parser.add_argument("--repo", default=DEFAULT_REPO, help=f"Target GitHub repository (default: {DEFAULT_REPO})")
    parser.add_argument("--tag", default="", help="Release tag name (default: v<version>)")
    parser.add_argument(
        "--publish",
        action="store_true",
        help="Execute actual publication (default: dry-run mode for safety).",
    )
    args = parser.parse_args(argv)

    version = get_version()
    tag = args.tag.strip() or f"v{version}"
    title = f"DATA PROTECT v{version}"
    notes = extract_changelog_section(version)

    print("=" * 65)
    print(f"DATA PROTECT Release Publisher: {tag}")
    print(f"Target Repository: {args.repo}")
    print("=" * 65)

    if not check_gh_installed():
        return 1

    dist_dir = ROOT_DIR / "dist"
    if not dist_dir.is_dir():
        print(f"[ERROR] Distribution folder '{dist_dir}' not found. Run 'build_package.py' first.")
        return 1

    # 1. Collect release artifacts strictly matching current version
    artifacts: list[Path] = []
    setup_candidates = [
        p for p in dist_dir.glob(f"DataProtect_Setup_v{version}*.exe")
        if p.is_file() and not p.name.endswith(".part")
    ]
    if setup_candidates:
        artifacts.append(setup_candidates[0])
    else:
        print(f"[ERROR] Required installer DataProtect_Setup_v{version}*.exe not found in dist/.")
        return 1

    zip_candidates = [
        p for p in dist_dir.glob(f"DataProtect_v{version}*.zip")
        if p.is_file() and not p.name.endswith(".part")
    ]
    if zip_candidates:
        artifacts.append(zip_candidates[0])

    # 2. Update SHA256SUMS.txt strictly scoped to current version
    sums_file = ensure_sha256sums(dist_dir, version)
    artifacts.append(sums_file)

    print("\nArtifacts to upload:")
    for art in artifacts:
        size_mb = art.stat().st_size / (1024 * 1024)
        print(f"  ● {art.name:<35} ({size_mb:6.2f} MB)")

    print("\nRelease Notes preview:")
    preview_lines = notes.splitlines()[:6]
    for pl in preview_lines:
        print(f"  | {pl}")
    if len(notes.splitlines()) > 6:
        print("  | ... (truncated)")

    cmd = [
        "gh",
        "release",
        "create",
        tag,
        *[str(a) for a in artifacts],
        "--repo",
        args.repo,
        "--title",
        title,
        "--notes",
        notes,
    ]

    print("\nPrepared Command:")
    print(" ".join(cmd[:6]) + f" ... ({len(artifacts)} files)")

    if not args.publish:
        print("\n[DRY RUN] Mode is DRY RUN. No network call was made.")
        print("To actually publish, run with: python scripts/publish_github_release.py --publish")
        return 0

    print(f"\n[PUBLISHING] Executing GitHub Release creation to {args.repo}...")
    res = subprocess.run(cmd, check=False)
    if res.returncode == 0:
        print(f"\n[SUCCESS] Release {tag} published successfully to https://github.com/{args.repo}/releases/tag/{tag}")
        return 0
    print(f"\n[ERROR] gh release create exited with code {res.returncode}")
    return res.returncode


if __name__ == "__main__":
    sys.exit(main())
