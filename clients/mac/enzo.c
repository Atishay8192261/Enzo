/* Enzo.app: starts Enzo and stays its parent. macOS then lists Enzo itself under Screen Recording and
 * Accessibility, not the terminal or the Python it runs on (ADR 0134). Never change this file
 * without need: macOS ties the user's switches to the exact bytes it is built into. */
#include <errno.h>
#include <signal.h>
#include <spawn.h>
#include <sys/wait.h>
#include <unistd.h>

extern char **environ;
static volatile sig_atomic_t child;

static void pass_on(int sig) {
  if (child > 0) kill((pid_t)child, sig);
}

int main(int argc, char **argv) {
  if (argc < 2) return 64;
  sigset_t held, before;
  sigemptyset(&held);
  sigaddset(&held, SIGTERM);
  sigaddset(&held, SIGINT);
  sigprocmask(SIG_BLOCK, &held, &before); /* a stop that comes during the start is not lost */

  posix_spawnattr_t attr;
  posix_spawnattr_init(&attr);
  posix_spawnattr_setsigmask(&attr, &before);
  posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGMASK);
  pid_t pid;
  int failed = posix_spawn(&pid, argv[1], NULL, &attr, argv + 1, environ);
  if (failed == ENOENT) return 0; /* Enzo was removed: launchd does not start it again */
  if (failed) return 71;

  child = pid;
  signal(SIGTERM, pass_on);
  signal(SIGINT, pass_on);
  sigprocmask(SIG_SETMASK, &before, NULL);
  int status;
  while (waitpid(pid, &status, 0) < 0)
    if (errno != EINTR) return 71;
  return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}
