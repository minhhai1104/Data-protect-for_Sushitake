"""Automated packaging and deployment script for DATA PROTECT v3.2.0.

Builds the PyInstaller onedir package in local `%TEMP%` to avoid Google Drive
virtual filesystem locks and sync latency, mirrors output cleanly to
`dist/DataProtect`, auto-generates `dist/SHA256SUMS.txt` for GitHub Releases,
and optionally deploys to `C:\\DataProtect` (`--deploy`).
Always preserves/generates `assets/icon.ico` directly from `assets/logo.png`
(never overwrites with generic NAS artwork).
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

APP_VERSION = "3.2.0"
DEFAULT_DEPLOY_DIR = Path(r"C:\DataProtect")


def ensure_app_icon_from_logo(logo_path: Path, output_path: Path, force: bool = False) -> Path:
    """Build multi-resolution (.ico) Windows icon strictly from `assets/logo.png`."""
    if output_path.exists() and not force:
        print(f"[ICON] Using existing icon: {output_path.resolve()}")
        return output_path

    if not logo_path.is_file():
        print(f"[ICON WARNING] Logo not found at {logo_path}; keeping existing icon.")
        return output_path

    try:
        from PIL import Image
    except ImportError:
        print("[ICON WARNING] Pillow is not installed; skipping icon conversion.")
        return output_path

    output_path.parent.mkdir(parents=True, exist_ok=True)
    src = Image.open(logo_path).convert("RGBA")
    # Pad cleanly to square if aspect ratio differs slightly (e.g. 553x554)
    side = max(src.width, src.height)
    square = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    square.paste(src, ((side - src.width) // 2, (side - src.height) // 2))
    master_256 = square.resize((256, 256), Image.Resampling.LANCZOS)

    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master_256.save(str(output_path), format="ICO", sizes=ico_sizes)
    print(f"[ICON] Generated multi-size icon from {logo_path.name}: {output_path.resolve()}")
    return output_path


def find_iscc() -> Path | None:
    """Find Inno Setup 6 compiler (ISCC.exe) on the host system."""
    candidates = [
        Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe"),
        Path(r"C:\Program Files\Inno Setup 6\ISCC.exe"),
    ]
    for cand in candidates:
        if cand.is_file():
            return cand
    which_path = shutil.which("ISCC.exe") or shutil.which("ISCC")
    if which_path:
        return Path(which_path)
    return None


def generate_sha256sums(
    dist_dir: Path,
    artifacts: list[Path] | None = None,
    version: str = APP_VERSION,
) -> Path:
    """Generate or update dist/SHA256SUMS.txt with format '<sha256_lower>  <filename>'.

    Strictly scopes targets to current version artifacts to avoid leaking stale release hashes.
    """
    sums_file = dist_dir / "SHA256SUMS.txt"
    entries: dict[str, str] = {}

    targets: list[Path] = []
    if artifacts:
        targets.extend(artifacts)
    else:
        for pattern in (f"*v{version}*.exe", f"*_{version}_*.exe", f"*v{version}*.zip"):
            for p in dist_dir.glob(pattern):
                if p.is_file() and p.name != "SHA256SUMS.txt":
                    targets.append(p)

    for target in targets:
        if not target.is_file() or target.name == "SHA256SUMS.txt":
            continue
        h = hashlib.sha256(target.read_bytes()).hexdigest().lower()
        entries[target.name] = h
        print(f"[SHA256] {h}  {target.name}")

    dist_dir.mkdir(parents=True, exist_ok=True)
    lines = [f"{entries[name]}  {name}" for name in sorted(entries.keys())]
    sums_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"[SHA256SUMS] Written {len(lines)} entries to {sums_file}")
    return sums_file


def build_inno_setup_installer(root_dir: Path, output_desktop: bool = True) -> Path | None:
    """Compile standard Windows Setup installer with Inno Setup 6."""
    iss_file = root_dir / "installer" / "DataProtect_Setup.iss"
    if not iss_file.is_file():
        print(f"[INSTALLER WARNING] Inno script not found at {iss_file}")
        return None

    iscc_path = find_iscc()
    if not iscc_path:
        print("[INSTALLER WARNING] Inno Setup compiler (ISCC.exe) not found on system.")
        return None

    print(f"\n[INSTALLER] Compiling Windows Setup with Inno Setup: {iscc_path}")
    print(f"[INSTALLER] Script: {iss_file}")

    result = subprocess.run([str(iscc_path), str(iss_file)], check=False)
    if result.returncode != 0:
        print(f"[INSTALLER ERROR] Inno Setup compilation failed with code {result.returncode}")
        return None

    setup_exe = root_dir / "dist" / f"DataProtect_Setup_v{APP_VERSION}.exe"
    if not setup_exe.is_file():
        # Fallback check if previous name exists
        candidates = list((root_dir / "dist").glob("DataProtect_Setup_v*.exe"))
        if candidates:
            setup_exe = max(candidates, key=lambda p: p.stat().st_mtime)
        else:
            print(f"[INSTALLER ERROR] Output installer not found at {setup_exe}")
            return None

    setup_size_mb = setup_exe.stat().st_size / (1024 * 1024)
    print(f"[INSTALLER SUCCESS] Created: {setup_exe} ({setup_size_mb:.2f} MB)")

    if output_desktop:
        desktop_dir = Path(os.environ.get("USERPROFILE", "")) / "Desktop"
        if desktop_dir.is_dir():
            desktop_setup = desktop_dir / setup_exe.name
            shutil.copy2(setup_exe, desktop_setup)
            print(f"[INSTALLER DESKTOP] Copied installer to Desktop: {desktop_setup}")

    return setup_exe


def _copy_and_normalize_script(source: Path, destination: Path) -> None:
    """Copy helper script ensuring proper line endings and encodings on Windows."""
    if not source.exists():
        return
    suffix = source.suffix.lower()
    if suffix in (".bat", ".cmd"):
        raw = source.read_text(encoding="utf-8", errors="replace")
        crlf = raw.replace("\r\n", "\n").replace("\n", "\r\n")
        destination.write_bytes(crlf.encode("ascii", errors="replace"))
    elif suffix == ".ps1":
        raw = source.read_text(encoding="utf-8", errors="replace")
        crlf = raw.replace("\r\n", "\n").replace("\n", "\r\n")
        destination.write_bytes(crlf.encode("utf-8-sig"))
    else:
        raw = source.read_text(encoding="utf-8", errors="replace")
        crlf = raw.replace("\r\n", "\n").replace("\n", "\r\n")
        destination.write_bytes(crlf.encode("utf-8"))


def _mirror_directory(source: Path, destination: Path) -> int:
    """Mirror `source` to `destination` cleanly using robocopy /MIR (removes stale files)."""
    destination.parent.mkdir(parents=True, exist_ok=True)
    robocopy_cmd = [
        "robocopy",
        str(source),
        str(destination),
        "/MIR",
        "/XF",
        "desktop.ini",
        "/R:3",
        "/W:1",
        "/NP",
    ]
    return subprocess.run(robocopy_cmd, check=False).returncode


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build and optionally deploy DataProtect.exe from root DataProtect.spec."
    )
    parser.add_argument(
        "--deploy",
        action="store_true",
        help="Mirror built package cleanly to --deploy-dir (default: C:\\DataProtect).",
    )
    parser.add_argument(
        "--deploy-dir",
        type=Path,
        default=DEFAULT_DEPLOY_DIR,
        help="Target deployment folder when --deploy is enabled (default: C:\\DataProtect).",
    )
    parser.add_argument(
        "--regen-icon",
        action="store_true",
        help="Rebuild assets/icon.ico strictly from assets/logo.png before building.",
    )
    parser.add_argument(
        "--skip-build",
        action="store_true",
        help="Validate spec/icon generation without invoking PyInstaller.",
    )
    parser.add_argument(
        "--zip",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=f"Create a ready-to-distribute DataProtect_v{APP_VERSION}.zip archive (default: --zip, disable with --no-zip).",
    )
    parser.add_argument(
        "--onefile",
        action="store_true",
        help=f"Also build a standalone single-file executable (DataProtect_{APP_VERSION}_Standalone.exe).",
    )
    parser.add_argument(
        "--installer",
        action=argparse.BooleanOptionalAction,
        default=True,
        help=f"Compile Inno Setup Windows installer DataProtect_Setup_v{APP_VERSION}.exe (default: --installer).",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    root_dir = Path(__file__).resolve().parent
    spec_file = root_dir / "DataProtect.spec"
    logo_file = root_dir / "assets" / "logo.png"
    icon_file = root_dir / "assets" / "icon.ico"
    target_dist = root_dir / "dist" / "DataProtect"

    if not spec_file.exists():
        print(f"Error: Spec file not found at {spec_file}")
        return 1

    if args.regen_icon or not icon_file.exists():
        ensure_app_icon_from_logo(logo_file, icon_file, force=args.regen_icon)

    if args.skip_build:
        print(f"[SKIP] Validation passed. Spec: {spec_file}")
        return 0

    temp_base = Path(os.environ.get("TEMP", tempfile.gettempdir())) / "dataprotect_build"
    if temp_base.exists():
        shutil.rmtree(temp_base, ignore_errors=True)
    temp_base.mkdir(parents=True, exist_ok=True)

    work_path = temp_base / "work"
    dist_path = temp_base / "dist"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--workpath",
        str(work_path),
        "--distpath",
        str(dist_path),
        str(spec_file),
    ]

    print(f"Executing PyInstaller build in: {temp_base}")
    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        print(f"PyInstaller build failed with exit code {result.returncode}")
        return result.returncode

    built_app = dist_path / "DataProtect"
    if not built_app.exists():
        print(f"Error: Output folder not found at {built_app}")
        return 1

    print(f"Mirroring built package to: {target_dist} via robocopy /MIR...")
    rc = _mirror_directory(built_app, target_dist)
    if rc >= 8:
        print(f"Robocopy to dist failed with return code {rc}")
        return 1

    # Copy utility and helper scripts into target_dist
    distrib_files = ("CaiDat.bat", "uninstall.bat", "uninstall.ps1", "HuongDan-SuDung.txt")
    for script_name in distrib_files:
        script_src = root_dir / script_name
        if script_src.exists():
            _copy_and_normalize_script(script_src, target_dist / script_name)
            print(f"[PACKAGE] Copied and normalized {script_name} to {target_dist}")

    exe_path = target_dist / "DataProtect.exe"
    if not exe_path.exists():
        print("Error: DataProtect.exe was not created in output directory.")
        return 1

    size_mb = exe_path.stat().st_size / (1024 * 1024)
    print("=" * 60)
    print("BUILD SUCCESSFUL!")
    print(f"Executable: {exe_path}")
    print(f"Size:       {size_mb:.2f} MB")
    print("=" * 60)

    # Create versioned distribution folder: dist/DataProtect_v3.1.0
    version_dist = root_dir / "dist" / f"DataProtect_v{APP_VERSION}"
    print(f"Creating versioned distribution folder: {version_dist}...")
    _mirror_directory(target_dist, version_dist)
    for script_name in distrib_files:
        script_src = root_dir / script_name
        if script_src.exists():
            _copy_and_normalize_script(script_src, version_dist / script_name)

    # Create distributable zip: dist/DataProtect_v3.1.0.zip
    if args.zip:
        zip_path = root_dir / "dist" / f"DataProtect_v{APP_VERSION}.zip"
        print(f"Compressing distribution package to: {zip_path}...")
        with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as zf:
            for file_path in version_dist.rglob("*"):
                if file_path.is_file():
                    arcname = file_path.relative_to(version_dist.parent)
                    zf.write(file_path, arcname)
        zip_size_mb = zip_path.stat().st_size / (1024 * 1024)
        print(f"[ZIP] Created {zip_path.name} ({zip_size_mb:.2f} MB)")

    # Optional: Build standalone single-file executable if requested
    if args.onefile:
        onefile_spec = root_dir / "DataProtect_onefile.spec"
        if onefile_spec.exists():
            print("\nExecuting PyInstaller standalone OneFile build...")
            onefile_dist = temp_base / "dist_onefile"
            onefile_cmd = [
                sys.executable,
                "-m",
                "PyInstaller",
                "--noconfirm",
                "--workpath",
                str(work_path),
                "--distpath",
                str(onefile_dist),
                str(onefile_spec),
            ]
            of_result = subprocess.run(onefile_cmd, check=False)
            if of_result.returncode == 0:
                of_built = onefile_dist / f"DataProtect_{APP_VERSION}_Standalone.exe"
                if not of_built.exists():
                    # Fallback to any built Standalone exe
                    candidates = list(onefile_dist.glob("*Standalone.exe"))
                    if candidates:
                        of_built = candidates[0]
                if of_built.exists():
                    target_of = root_dir / "dist" / f"DataProtect_{APP_VERSION}_Standalone.exe"
                    shutil.copy2(of_built, target_of)
                    of_size_mb = target_of.stat().st_size / (1024 * 1024)
                    print(f"[ONEFILE] Built standalone executable: {target_of} ({of_size_mb:.2f} MB)")

    if args.deploy:
        deploy_dir = Path(args.deploy_dir)
        print(f"Deploying clean package to: {deploy_dir} via robocopy /MIR...")
        deploy_rc = _mirror_directory(target_dist, deploy_dir)
        if deploy_rc >= 8:
            print(
                f"Deploy robocopy failed with return code {deploy_rc}. "
                "Ensure DataProtect.exe is not currently running in the target folder."
            )
            return 1
        print(f"DEPLOY SUCCESSFUL: {deploy_dir / 'DataProtect.exe'}")
        for script_name in distrib_files:
            script_src = root_dir / script_name
            if script_src.exists():
                _copy_and_normalize_script(script_src, deploy_dir / script_name)

    if args.installer:
        build_inno_setup_installer(root_dir, output_desktop=True)

    # Auto-generate / update dist/SHA256SUMS.txt for all built release artifacts
    dist_dir = root_dir / "dist"
    if dist_dir.is_dir():
        generate_sha256sums(dist_dir)

    return 0


if __name__ == "__main__":
    sys.exit(main())
