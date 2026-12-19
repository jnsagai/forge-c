#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mount.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

static void halt(void)
{
    fflush(NULL);
    for (;;) pause();
}

static void require(bool condition, const char *description)
{
    if (!condition) {
        fprintf(stderr, "QUAL_ERROR %s errno=%d\n", description, errno);
        halt();
    }
}

static long long nanos(clockid_t clock)
{
    struct timespec value;
    require(clock_gettime(clock, &value) == 0, "clock_gettime");
    return (long long)value.tv_sec * 1000000000 + value.tv_nsec;
}

static void write_text(const char *path, const char *value)
{
    int handle = open(path, O_WRONLY);
    require(handle >= 0, path);
    ssize_t count = write(handle, value, strlen(value));
    require(count >= 0 && (size_t)count == strlen(value), path);
    require(close(handle) == 0, path);
}

static bool contains(const char *path, const char *value)
{
    char content[4096] = {0};
    int handle = open(path, O_RDONLY);
    require(handle >= 0, path);
    ssize_t count = read(handle, content, sizeof(content) - 1);
    close(handle);
    require(count > 0, path);
    return strstr(content, value) != NULL;
}

static pid_t stopped_until(clockid_t clock, long long cutoff)
{
    pid_t child = fork();
    require(child >= 0, "fork timer target");
    if (child == 0) {
        timer_t timer;
        const struct sigevent notification = {.sigev_notify = SIGEV_SIGNAL, .sigev_signo = SIGKILL};
        const struct itimerspec expiry = {.it_value = {cutoff / 1000000000, cutoff % 1000000000}};
        struct sigevent spec = notification;
        if (timer_create(clock, &spec, &timer) || timer_settime(timer, TIMER_ABSTIME, &expiry, NULL)) _exit(80);
        raise(SIGSTOP);
        dprintf(STDOUT_FILENO, "QUAL_ERROR fixture reentered after stop\n");
        _exit(81);
    }
    int status;
    require(waitpid(child, &status, WUNTRACED) == child && WIFSTOPPED(status) && WSTOPSIG(status) == SIGSTOP,
            "wait for armed and stopped child");
    return child;
}

static long long observe_kill(pid_t child, clockid_t clock, long long cutoff)
{
    long long wait_cutoff = nanos(CLOCK_MONOTONIC) + 600000000;
    do {
        int status = 0;
        pid_t observed = waitpid(child, &status, WNOHANG);
        if (observed == child) {
            require(WIFSIGNALED(status) && WTERMSIG(status) == SIGKILL, "expected timer signal");
            return nanos(clock) - cutoff;
        }
        require(observed == 0, "waitpid timer observation");
        usleep(1000);
    } while (nanos(CLOCK_MONOTONIC) < wait_cutoff);
    require(false, "timer did not terminate fixture");
    return -1;
}

static void adjust_wall(int seconds)
{
    struct timespec wall;
    require(clock_gettime(CLOCK_REALTIME, &wall) == 0, "read guest clock");
    wall.tv_sec += seconds;
    require(clock_settime(CLOCK_REALTIME, &wall) == 0, "adjust guest clock");
}

int main(void)
{
    // This program is the sole init of a disposable VM and issues guest-only power actions.
    if (getpid() != 1) return 86;
    require(mount("proc", "/proc", "proc", 0, "") == 0, "mount guest proc");
    require(mount("sysfs", "/sys", "sysfs", 0, "") == 0, "mount guest sysfs");
    require(contains("/proc/cmdline", "forge_qualification_guest=1"), "guest boot marker");
    require(contains("/sys/class/dmi/id/sys_vendor", "QEMU"), "QEMU machine");
    require(contains("/sys/power/state", "mem"), "guest power suspension");
    if (contains("/sys/power/mem_sleep", "deep")) write_text("/sys/power/mem_sleep", "deep");
    write_text("/sys/class/rtc/rtc0/device/power/wakeup", "enabled");

    pid_t peer = fork();
    require(peer >= 0, "create independent peer");
    if (peer == 0) for (;;) pause();
    int peer_status;
    require(kill(peer, SIGSTOP) == 0 && waitpid(peer, &peer_status, WUNTRACED) == peer
            && WIFSTOPPED(peer_status), "hold no-timer comparison in SIGSTOP");

    long long cutoff = nanos(CLOCK_BOOTTIME) + 2200000000;
    pid_t child = stopped_until(CLOCK_BOOTTIME, cutoff);
    long long boot_start = nanos(CLOCK_BOOTTIME), mono_start = nanos(CLOCK_MONOTONIC);
    write_text("/sys/class/rtc/rtc0/wakealarm", "+6");
    write_text("/sys/power/state", "mem");
    long long resumed = nanos(CLOCK_MONOTONIC);
    long long boot_elapsed = nanos(CLOCK_BOOTTIME) - boot_start;
    long long mono_elapsed = nanos(CLOCK_MONOTONIC) - mono_start;
    require(boot_elapsed - mono_elapsed > 2000000000, "guest time actually suspended");
    long long observed = observe_kill(child, CLOCK_BOOTTIME, cutoff);
    require(observed >= 0 && waitpid(peer, &peer_status, WNOHANG) == 0, "boot deadline and live stopped peer");
    printf("QUAL_SUSPEND boot_ns=%lld mono_ns=%lld late_ns=%lld resume_to_reap_ns=%lld signal=%d stopped_peer_alive=1\n",
           boot_elapsed, mono_elapsed, observed, nanos(CLOCK_MONOTONIC) - resumed, SIGKILL);
    fflush(stdout);

    cutoff = nanos(CLOCK_REALTIME) + 10000000000;
    child = stopped_until(CLOCK_REALTIME, cutoff);
    long long before = nanos(CLOCK_BOOTTIME);
    adjust_wall(60);
    observed = observe_kill(child, CLOCK_REALTIME, cutoff);
    require(observed >= 0 && nanos(CLOCK_BOOTTIME) - before < 1000000000, "forward UTC timer took effect");
    printf("QUAL_UTC_FORWARD boot_ns=%lld late_wall_ns=%lld signal=%d\n",
           nanos(CLOCK_BOOTTIME) - before, observed, SIGKILL);
    fflush(stdout);

    cutoff = nanos(CLOCK_BOOTTIME) + 1200000000;
    child = stopped_until(CLOCK_BOOTTIME, cutoff);
    adjust_wall(-120);
    struct timespec expiry = {cutoff / 1000000000, cutoff % 1000000000};
    require(clock_nanosleep(CLOCK_BOOTTIME, TIMER_ABSTIME, &expiry, NULL) == 0, "await boot cutoff");
    observed = observe_kill(child, CLOCK_BOOTTIME, cutoff);
    require(observed >= 0 && kill(peer, 0) == 0, "backward UTC boot deadline and live peer");
    printf("QUAL_UTC_BACKWARD late_boot_ns=%lld signal=%d peer_alive=1\n", observed, SIGKILL);
    kill(peer, SIGKILL);
    waitpid(peer, NULL, 0);
    puts("QUAL_PASS");
    halt();
    return 0;
}
