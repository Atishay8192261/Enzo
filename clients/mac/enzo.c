/* Enzo.app: starts Enzo and stays its parent, so that macOS lists "Enzo" under Screen Recording and
 * Accessibility and keeps those switches when Enzo or its Python is updated (ADR 0134).
 *
 * It starts that one program and nothing else: it reads no argument, no environment and no file.
 * macOS ties the switches to the exact bytes this builds into. The built app is in the package
 * (server/src/enzo/deploy/enzo-app.tar.gz): a change here means that every user turns them on again. */
#include <errno.h>
#include <limits.h>
#include <pwd.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <sys/wait.h>
#include <unistd.h>

static volatile sig_atomic_t child;

static void pass_on(int sig) {
  if (child > 0) kill((pid_t)child, sig);
}

int main(void) {
  const struct passwd *me = getpwuid(getuid());
  char python[PATH_MAX], home[PATH_MAX], user[300], logname[300], tmp[PATH_MAX], tmpdir[PATH_MAX + 8];
  if (!me || !confstr(_CS_DARWIN_USER_TEMP_DIR, tmp, sizeof tmp)) return 71;
  /* A link that `enzo` keeps to its own Python: an update moves neither the link nor this path. */
  snprintf(python, sizeof python, "%s/.local/share/enzo/program/bin/python", me->pw_dir);
  snprintf(home, sizeof home, "HOME=%s", me->pw_dir);
  snprintf(user, sizeof user, "USER=%s", me->pw_name);
  snprintf(logname, sizeof logname, "LOGNAME=%s", me->pw_name);
  snprintf(tmpdir, sizeof tmpdir, "TMPDIR=%s", tmp);
  char *args[] = {python, "-I", "-m", "enzo.cli", "serve", "--service", NULL};
  char *env[] = {home, user, logname, tmpdir, "PATH=/usr/bin:/bin:/usr/sbin:/sbin", NULL};
  if (chdir("/")) return 71;

  sigset_t held, none;
  sigemptyset(&none);
  sigemptyset(&held);
  sigaddset(&held, SIGTERM);
  sigaddset(&held, SIGINT);
  sigprocmask(SIG_BLOCK, &held, NULL); /* a stop that comes during the start is not lost */

  posix_spawnattr_t attr;
  posix_spawn_file_actions_t files;
  posix_spawnattr_init(&attr);
  posix_spawnattr_setsigmask(&attr, &none);
  posix_spawnattr_setflags(&attr, POSIX_SPAWN_SETSIGMASK | POSIX_SPAWN_CLOEXEC_DEFAULT);
  posix_spawn_file_actions_init(&files);
  for (int fd = 0; fd <= 2; fd++) posix_spawn_file_actions_addinherit_np(&files, fd);
  pid_t pid;
  int failed = posix_spawn(&pid, python, &files, &attr, args, env);
  if (failed == ENOENT) return 0; /* Enzo was removed: launchd does not start it again */
  if (failed) return 71;

  child = pid;
  signal(SIGTERM, pass_on);
  signal(SIGINT, pass_on);
  sigprocmask(SIG_SETMASK, &none, NULL);
  int status;
  while (waitpid(pid, &status, 0) < 0)
    if (errno != EINTR) return 71;
  return WIFEXITED(status) ? WEXITSTATUS(status) : 128 + WTERMSIG(status);
}
