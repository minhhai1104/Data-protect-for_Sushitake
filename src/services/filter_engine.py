"""Smart Filter Engine for file inclusion/exclusion evaluation.

Evaluates FilterRule configurations:
- Glob patterns (Windows/Office temp files: *.tmp, ~$*, Thumbs.db, desktop.ini, *.part.*).
- Hidden and build directories (.git, node_modules, __pycache__).
- Extension allow-list (case-insensitive).
- File age threshold (older_than_days: only process files with mtime older than N days).
- File size bounds (min_size_bytes, max_size_bytes).
Strictly conforms to docs/ARCHITECTURE_CONTRACT.md section 1 & 2.2.
"""

import fnmatch
from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.domain.models import FilterRule


class FilterEngine:
    """Evaluates files and directories against a configured FilterRule."""

    @staticmethod
    def is_directory_excluded(
        dir_name_or_path: str | Path,
        rule: FilterRule,
    ) -> bool:
        """Check if a directory name or path matches any exclude patterns.

        Used to prune traversal into heavy metadata directories (.git, node_modules, __pycache__).

        Args:
            dir_name_or_path: Directory name (e.g. 'node_modules') or Path.
            rule: FilterRule containing exclude_patterns.

        Returns:
            True if directory should be skipped completely; False otherwise.
        """
        raw_name = Path(dir_name_or_path).name.lower()
        parts = [p.lower() for p in Path(dir_name_or_path).parts]

        for pattern in rule.exclude_patterns:
            pat_lower = pattern.lower().rstrip("/\\")
            # Exact or glob match on the directory name
            if fnmatch.fnmatch(raw_name, pat_lower):
                return True
            # Match against any path part
            for part in parts:
                if fnmatch.fnmatch(part, pat_lower):
                    return True

        return False

    @staticmethod
    def should_backup_file(
        file_path: str | Path,
        size_bytes: int,
        mtime_epoch: float,
        rule: FilterRule,
        reference_time: datetime | None = None,
    ) -> tuple[bool, str]:
        """Determine whether a file should be included in the backup or filtered out.

        Args:
            file_path: Absolute or relative path of the file.
            size_bytes: Size of the file in bytes.
            mtime_epoch: File modification timestamp in epoch seconds.
            rule: FilterRule specifying exclusion patterns, allowed extensions, and age thresholds.
            reference_time: Optional datetime reference (defaults to UTC now).

        Returns:
            Tuple of (include_flag, reason_string).
            If include_flag is True, reason is "INCLUDED".
            If include_flag is False, reason describes which rule filtered the file.
        """
        path_obj = Path(file_path)
        file_name = path_obj.name
        file_name_lower = file_name.lower()

        # 1. Evaluate directory-level exclusions in file's path parts
        for part in path_obj.parts[:-1]:
            part_lower = part.lower()
            for pattern in rule.exclude_patterns:
                pat_lower = pattern.lower().rstrip("/\\")
                if fnmatch.fnmatch(part_lower, pat_lower):
                    return False, f"Directory part '{part}' matches exclude pattern '{pattern}'"

        # 2. Evaluate file-level exclude patterns (*.tmp, ~$*, Thumbs.db, *.part.*)
        for pattern in rule.exclude_patterns:
            pat_lower = pattern.lower()
            if fnmatch.fnmatch(file_name_lower, pat_lower):
                return False, f"Filename matches exclude pattern '{pattern}'"

        # 3. Evaluate include_extensions whitelist (if configured)
        if rule.include_extensions:
            # Normalize extensions (e.g. ".pdf" or "pdf" -> ".pdf")
            normalized_whitelist = {
                ext.lower() if ext.startswith(".") else f".{ext.lower()}"
                for ext in rule.include_extensions
                if ext.strip()
            }
            if normalized_whitelist:
                file_ext = path_obj.suffix.lower()
                if file_ext not in normalized_whitelist:
                    return (
                        False,
                        f"Extension '{file_ext}' not in allowed extensions list {sorted(normalized_whitelist)}",
                    )

        # 4. Evaluate older_than_days threshold
        if rule.older_than_days is not None and rule.older_than_days > 0:
            ref_dt = reference_time or datetime.now(UTC)
            cutoff_dt = ref_dt - timedelta(days=rule.older_than_days)
            file_dt = datetime.fromtimestamp(mtime_epoch, tz=UTC)

            # If file was modified more recently than cutoff, exclude it
            if file_dt > cutoff_dt:
                age_days = (ref_dt - file_dt).total_seconds() / 86400.0
                return (
                    False,
                    f"File modified {age_days:.1f} days ago (newer than {rule.older_than_days} days threshold)",
                )

        # 5. Evaluate min_size_bytes bound
        if rule.min_size_bytes is not None and size_bytes < rule.min_size_bytes:
            return (
                False,
                f"File size {size_bytes} B is below min_size_bytes ({rule.min_size_bytes} B)",
            )

        # 6. Evaluate max_size_bytes bound
        if rule.max_size_bytes is not None and size_bytes > rule.max_size_bytes:
            return (
                False,
                f"File size {size_bytes} B exceeds max_size_bytes ({rule.max_size_bytes} B)",
            )

        return True, "INCLUDED"
