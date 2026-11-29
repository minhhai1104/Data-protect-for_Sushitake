"""Windows Power Management Controller.

Provides safe PC power state manipulation (Shutdown, Hibernate, Sleep) and
shutdown abort capabilities after backup completion according to
docs/ARCHITECTURE_CONTRACT.md section 1 & 2.
"""

import ctypes
import logging
import subprocess
import sys
from collections.abc import Callable, Sequence

from src.domain.enums import PostBackupAction

logger = logging.getLogger(__name__)

CommandRunner = Callable[[Sequence[str]], subprocess.CompletedProcess | int]
SleepCaller = Callable[[], bool]


class WindowsPowerController:
    """Controller for initiating and aborting Windows system power state changes."""

    def __init__(
        self,
        command_runner: CommandRunner | None = None,
        sleep_caller: SleepCaller | None = None,
    ) -> None:
        """Initialize the power controller.

        Args:
            command_runner: Optional subprocess execution callable for dependency injection/testing.
            sleep_caller: Optional callable to invoke sleep mode for testing.
        """
        self._command_runner = command_runner or self._default_command_runner
        self._sleep_caller = sleep_caller or self._default_sleep_caller

    @staticmethod
    def _default_command_runner(cmd: Sequence[str]) -> subprocess.CompletedProcess:
        """Default system command execution with subprocess.run."""
        return subprocess.run(
            list(cmd),
            capture_output=True,
            text=True,
            check=False,
            shell=False,
        )

    @staticmethod
    def _default_sleep_caller() -> bool:
        """Default Sleep invocation using Windows powrprof API, falling back to rundll32."""
        if sys.platform == "win32":
            try:
                # SetSuspendState(bHibernate=0, bForce=1, bWakeupEventsDisabled=0)
                res = ctypes.windll.powrprof.SetSuspendState(0, 1, 0)
                if res != 0:
                    return True
            except Exception as exc:
                logger.warning("ctypes SetSuspendState failed: %s. Falling back to rundll32.", exc)

        # Fallback via rundll32
        result = subprocess.run(
            ["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"],
            capture_output=True,
            text=True,
            check=False,
        )
        return result.returncode == 0

    def execute_action(
        self,
        action: PostBackupAction | str,
        timeout_seconds: int = 0,
    ) -> bool:
        """Execute the configured post-backup power management action.

        Args:
            action: PostBackupAction (SHUTDOWN, HIBERNATE, SLEEP, NONE) or string representation.
            timeout_seconds: Optional delay in seconds before shutdown (passed to shutdown /t).

        Returns:
            True if the command succeeded or action is NONE, False otherwise.
        """
        if isinstance(action, str):
            try:
                action = PostBackupAction(action)
            except ValueError:
                logger.error("Unknown post-backup power action: %s", action)
                return False

        if action == PostBackupAction.NONE:
            logger.debug("Post-backup power action is NONE, skipping.")
            return True

        if action == PostBackupAction.SHUTDOWN:
            return self._execute_shutdown(timeout_seconds=timeout_seconds)

        if action == PostBackupAction.HIBERNATE:
            return self._execute_hibernate()

        if action == PostBackupAction.SLEEP:
            return self._execute_sleep()

        logger.warning("Unhandled PostBackupAction: %s", action)
        return False

    def _execute_shutdown(self, timeout_seconds: int = 0) -> bool:
        """Initiate PC system shutdown."""
        timeout_val = max(0, int(timeout_seconds))
        cmd = ["shutdown.exe", "/s", "/t", str(timeout_val)]
        try:
            logger.info("Executing system shutdown command: %s", cmd)
            res = self._command_runner(cmd)
            code = res.returncode if isinstance(res, subprocess.CompletedProcess) else int(res)
            if code == 0:
                return True
            stderr = res.stderr if isinstance(res, subprocess.CompletedProcess) else ""
            logger.error("Shutdown command failed with exit code %d: %s", code, stderr)
            return False
        except OSError as exc:
            logger.error("Failed to spawn shutdown.exe: %s", exc)
            return False

    def _execute_hibernate(self) -> bool:
        """Initiate PC system hibernation."""
        cmd = ["shutdown.exe", "/h"]
        try:
            logger.info("Executing system hibernation command: %s", cmd)
            res = self._command_runner(cmd)
            code = res.returncode if isinstance(res, subprocess.CompletedProcess) else int(res)
            if code == 0:
                return True
            stderr = res.stderr if isinstance(res, subprocess.CompletedProcess) else ""
            logger.error("Hibernate command failed with exit code %d: %s", code, stderr)
            return False
        except OSError as exc:
            logger.error("Failed to spawn hibernate command: %s", exc)
            return False

    def _execute_sleep(self) -> bool:
        """Initiate PC sleep state."""
        try:
            logger.info("Invoking system Sleep state...")
            return self._sleep_caller()
        except Exception as exc:
            logger.error("Failed to invoke sleep: %s", exc)
            return False

    def cancel_shutdown(self) -> bool:
        """Cancel a pending system shutdown scheduled via shutdown.exe /s /t <sec>.

        Returns:
            True if the shutdown was cancelled or if no shutdown was pending, False on error.
        """
        cmd = ["shutdown.exe", "/a"]
        try:
            logger.info("Attempting to cancel scheduled shutdown via %s", cmd)
            res = self._command_runner(cmd)
            code = res.returncode if isinstance(res, subprocess.CompletedProcess) else int(res)
            # Exit code 0: Successfully aborted
            # Exit code 1116 (ERROR_NOT_REGISTRATION_RUNNING): "Unable to abort the system shutdown because no shutdown was in progress"
            if code in (0, 1116):
                logger.info("Shutdown aborted or no pending shutdown found (code=%d).", code)
                return True
            stderr = res.stderr if isinstance(res, subprocess.CompletedProcess) else ""
            logger.warning("shutdown.exe /a returned exit code %d: %s", code, stderr)
            return False
        except OSError as exc:
            logger.error("Failed to invoke shutdown /a: %s", exc)
            return False
