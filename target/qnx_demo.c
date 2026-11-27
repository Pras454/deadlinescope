/*
 * DeadlineScope QNX 8.0 demo target.
 *
 * Runs three SCHED_FIFO threads on QNX 8.0 and emits a structured trace
 * (CSV on stdout) that the DeadlineScope host tool analyzes:
 *
 *   ctrl      priority 40, periodic 5 ms control job
 *   telemetry priority 20, periodic 10 ms job
 *   logger    priority 10, holds the "bus" mutex for a long stretch
 *
 * The logger deliberately holds the mutex without priority inheritance
 * long enough to make ctrl miss a deadline, so the host tool has a real
 * fault to find. Build with qcc for QNX 8.0 (see Makefile); the same
 * source also builds on Linux for smoke tests.
 */
#include <pthread.h>
#include <sched.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>

static pthread_mutex_t bus_mutex = PTHREAD_MUTEX_INITIALIZER;
static struct timespec t0;

static long long now_ns(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)(ts.tv_sec - t0.tv_sec) * 1000000000LL +
           (ts.tv_nsec - t0.tv_nsec);
}

static void emit(const char *thread, int prio, const char *event,
                 const char *detail)
{
    printf("%lld,%s,%d,%s,%s\n", now_ns(), thread, prio, event,
           detail ? detail : "");
    fflush(stdout);
}

static void busy_ms(int ms)
{
    struct timespec end;
    clock_gettime(CLOCK_MONOTONIC, &end);
    end.tv_nsec += ms * 1000000L;
    while (end.tv_nsec >= 1000000000L) {
        end.tv_nsec -= 1000000000L;
        end.tv_sec++;
    }
    while (1) {
        struct timespec ts;
        clock_gettime(CLOCK_MONOTONIC, &ts);
        if (ts.tv_sec > end.tv_sec ||
            (ts.tv_sec == end.tv_sec && ts.tv_nsec >= end.tv_nsec))
            break;
    }
}

static void set_fifo(int prio)
{
    struct sched_param param;
    memset(&param, 0, sizeof(param));
    param.sched_priority = prio;
    pthread_setschedparam(pthread_self(), SCHED_FIFO, &param);
}

static void *ctrl_thread(void *arg)
{
    (void)arg;
    set_fifo(40);
    for (int i = 0; i < 6; i++) {
        emit("ctrl", 40, "release", "period_ns=5000000");
        if (pthread_mutex_trylock(&bus_mutex) != 0) {
            emit("ctrl", 40, "lock_block", "resource=bus");
            pthread_mutex_lock(&bus_mutex);
        }
        emit("ctrl", 40, "lock_acquire", "resource=bus");
        busy_ms(1);
        pthread_mutex_unlock(&bus_mutex);
        emit("ctrl", 40, "lock_release", "resource=bus");
        emit("ctrl", 40, "complete", "");
        usleep(4000);
    }
    return NULL;
}

static void *telemetry_thread(void *arg)
{
    (void)arg;
    set_fifo(20);
    for (int i = 0; i < 4; i++) {
        emit("telemetry", 20, "release", "period_ns=10000000");
        emit("telemetry", 20, "run", "");
        busy_ms(2);
        emit("telemetry", 20, "complete", "");
        usleep(8000);
    }
    return NULL;
}

static void *logger_thread(void *arg)
{
    (void)arg;
    set_fifo(10);
    usleep(2000);
    pthread_mutex_lock(&bus_mutex);
    emit("logger", 10, "lock_acquire", "resource=bus");
    busy_ms(12); /* long critical section: creates the inversion window */
    pthread_mutex_unlock(&bus_mutex);
    emit("logger", 10, "lock_release", "resource=bus");
    return NULL;
}

int main(void)
{
    clock_gettime(CLOCK_MONOTONIC, &t0);
    printf("time_ns,thread,priority,event,detail\n");
    pthread_t ctrl, telemetry, logger;
    pthread_create(&logger, NULL, logger_thread, NULL);
    pthread_create(&telemetry, NULL, telemetry_thread, NULL);
    pthread_create(&ctrl, NULL, ctrl_thread, NULL);
    pthread_join(ctrl, NULL);
    pthread_join(telemetry, NULL);
    pthread_join(logger, NULL);
    return 0;
}
