/*
 * slogscope-probe — QNX 8.0 native slog2 event source for slogscope.
 *
 * Registers a slog2 buffer and emits a deterministic health scenario:
 * steady heartbeats, a warning, an error burst, a real heartbeat gap
 * (watchdog stall), then recovery. The captured slog2info export is
 * what slogscope (host tool) analyses.
 *
 * Build (SDP 8.0):
 *   qcc -Vgcc_ntox86_64 -O2 -Wall -o slogscope-probe slogscope-probe.c -lslog2
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <time.h>
#include <sys/slog2.h>

static slog2_buffer_t buf;

static void msleep(int ms)
{
    struct timespec ts;
    ts.tv_sec = ms / 1000;
    ts.tv_nsec = (long)(ms % 1000) * 1000000L;
    nanosleep(&ts, NULL);
}

static void emit(int severity, const char *msg)
{
    slog2c(buf, 0, severity, msg);
    printf("[probe sev=%d] %s\n", severity, msg);
    fflush(stdout);
}

int main(void)
{
    slog2_buffer_set_config_t cfg;
    memset(&cfg, 0, sizeof(cfg));
    cfg.buffer_set_name = "slogscope-probe";
    cfg.num_buffers = 1;
    cfg.verbosity_level = SLOG2_DEBUG2;
    cfg.buffer_config[0].buffer_name = "health";
    cfg.buffer_config[0].num_pages = 8;

    /* slogger2 may still be starting; retry for up to ~5 s. */
    int rc = -1;
    for (int i = 0; i < 50 && rc != 0; i++) {
        rc = slog2_register(&cfg, &buf, 0);
        if (rc != 0)
            msleep(100);
    }
    if (rc != 0) {
        fprintf(stderr, "slog2_register failed: %d\n", rc);
        return 1;
    }
    slog2_set_default_buffer(buf);

    char line[160];
    emit(SLOG2_NOTICE, "slogscope-probe starting on QNX 8.0 target");

    for (int seq = 1; seq <= 5; seq++) {
        snprintf(line, sizeof(line), "heartbeat seq=%d ok", seq);
        emit(SLOG2_INFO, line);
        msleep(500);
    }

    emit(SLOG2_WARNING, "sensor channel 3 drift above threshold");

    for (int i = 1; i <= 6; i++) {
        snprintf(line, sizeof(line),
                 "i2c-master: NACK from device 0x48 (attempt %d)", i);
        emit(SLOG2_ERROR, line);
        msleep(150);
    }

    /* Real silence: the watchdog gap slogscope should flag. */
    emit(SLOG2_CRITICAL, "watchdog: heartbeat lost, sensor-hub unresponsive");
    msleep(6000);

    emit(SLOG2_NOTICE, "sensor-hub restarted, heartbeat resumed");
    for (int seq = 6; seq <= 8; seq++) {
        snprintf(line, sizeof(line), "heartbeat seq=%d ok", seq);
        emit(SLOG2_INFO, line);
        msleep(500);
    }

    emit(SLOG2_NOTICE, "slogscope-probe scenario complete");
    return 0;
}
