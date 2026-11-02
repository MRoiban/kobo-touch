// kobo-input: inject touches into the Kobo's touchscreen (evdev, MT protocol B).
//
//   kobo-input info                       device name + axis ranges
//   kobo-input tap   X Y                  screen pixels (portrait 1404x1872)
//   kobo-input hold  X Y MS
//   kobo-input swipe X1 Y1 X2 Y2 MS
//   kobo-input record SECONDS             print real touches (for calibration)
//
// Mapping from screen pixels to touch axes is set with env vars:
//   KI_SWAP=1 (swap x/y)  KI_FLIPX=1  KI_FLIPY=1  KI_W=1404  KI_H=1872
// Only writes input events to the device node; touches nothing else.
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/time.h>
#include <time.h>
#include <unistd.h>

static const char *dev_path(void) {
    const char *p = getenv("KI_DEV");
    return p ? p : "/dev/input/event2";
}

static struct input_absinfo ax, ay;
static int has_pressure, has_major;
static struct input_absinfo apr;

static int env_int(const char *name, int fallback) {
    const char *v = getenv(name);
    return v ? atoi(v) : fallback;
}

static void emit(int fd, int type, int code, int value) {
    struct input_event ev;
    memset(&ev, 0, sizeof(ev));
    gettimeofday(&ev.time, NULL);
    ev.type = type;
    ev.code = code;
    ev.value = value;
    if (write(fd, &ev, sizeof(ev)) != (ssize_t)sizeof(ev)) {
        fprintf(stderr, "write: %s\n", strerror(errno));
        exit(1);
    }
}

static void syn(int fd) { emit(fd, EV_SYN, SYN_REPORT, 0); }

static void sleep_ms(int ms) {
    struct timespec ts = { ms / 1000, (ms % 1000) * 1000000L };
    nanosleep(&ts, NULL);
}

static int scale(int v, int max_in, const struct input_absinfo *a, int flip) {
    if (v < 0) v = 0;
    if (v > max_in - 1) v = max_in - 1;
    long range = (long)a->maximum - a->minimum;
    long out = a->minimum + (long)v * range / (max_in - 1);
    return flip ? (int)(a->maximum - (out - a->minimum)) : (int)out;
}

static void map(int x, int y, int *tx, int *ty) {
    int w = env_int("KI_W", 1404), h = env_int("KI_H", 1872);
    int swap = env_int("KI_SWAP", 0);
    int fx = env_int("KI_FLIPX", 0), fy = env_int("KI_FLIPY", 0);
    if (swap) {
        *tx = scale(y, h, &ax, fx);
        *ty = scale(x, w, &ay, fy);
    } else {
        *tx = scale(x, w, &ax, fx);
        *ty = scale(y, h, &ay, fy);
    }
}

static int tracking = 100;

static void down(int fd, int x, int y) {
    int tx, ty;
    map(x, y, &tx, &ty);
    emit(fd, EV_ABS, ABS_MT_SLOT, 0);
    emit(fd, EV_ABS, ABS_MT_TRACKING_ID, tracking++);
    emit(fd, EV_ABS, ABS_MT_POSITION_X, tx);
    emit(fd, EV_ABS, ABS_MT_POSITION_Y, ty);
    if (has_pressure) emit(fd, EV_ABS, ABS_MT_PRESSURE, apr.maximum / 2 ? apr.maximum / 2 : 1);
    if (has_major) emit(fd, EV_ABS, ABS_MT_TOUCH_MAJOR, 10);
    emit(fd, EV_KEY, BTN_TOUCH, 1);
    emit(fd, EV_ABS, ABS_X, tx);
    emit(fd, EV_ABS, ABS_Y, ty);
    syn(fd);
}

static void move(int fd, int x, int y) {
    int tx, ty;
    map(x, y, &tx, &ty);
    emit(fd, EV_ABS, ABS_MT_SLOT, 0);
    emit(fd, EV_ABS, ABS_MT_POSITION_X, tx);
    emit(fd, EV_ABS, ABS_MT_POSITION_Y, ty);
    emit(fd, EV_ABS, ABS_X, tx);
    emit(fd, EV_ABS, ABS_Y, ty);
    syn(fd);
}

static void up(int fd) {
    emit(fd, EV_ABS, ABS_MT_SLOT, 0);
    emit(fd, EV_ABS, ABS_MT_TRACKING_ID, -1);
    emit(fd, EV_KEY, BTN_TOUCH, 0);
    syn(fd);
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: kobo-input info|tap|hold|swipe|record ...\n");
        return 2;
    }
    int writing = strcmp(argv[1], "info") && strcmp(argv[1], "record");
    int fd = open(dev_path(), writing ? O_RDWR : O_RDONLY);
    if (fd < 0) { perror(dev_path()); return 1; }
    char name[128] = "?";
    ioctl(fd, EVIOCGNAME(sizeof(name)), name);
    if (ioctl(fd, EVIOCGABS(ABS_MT_POSITION_X), &ax) < 0 || ioctl(fd, EVIOCGABS(ABS_MT_POSITION_Y), &ay) < 0) {
        fprintf(stderr, "%s: no MT position axes\n", name);
        return 1;
    }
    has_pressure = ioctl(fd, EVIOCGABS(ABS_MT_PRESSURE), &apr) == 0 && apr.maximum > 0;
    struct input_absinfo am;
    has_major = ioctl(fd, EVIOCGABS(ABS_MT_TOUCH_MAJOR), &am) == 0 && am.maximum > 0;

    if (!strcmp(argv[1], "info")) {
        printf("device %s (%s)\nmt_x %d..%d\nmt_y %d..%d\npressure %d major %d\n",
               dev_path(), name, ax.minimum, ax.maximum, ay.minimum, ay.maximum, has_pressure, has_major);
        return 0;
    }
    if (!strcmp(argv[1], "record") && argc >= 3) {
        int seconds = atoi(argv[2]);
        time_t end = time(NULL) + seconds;
        int x = -1, y = -1, pending = -1;
        while (time(NULL) < end) {
            fd_set set; FD_ZERO(&set); FD_SET(fd, &set);
            struct timeval tv = { 0, 200000 };
            if (select(fd + 1, &set, NULL, NULL, &tv) <= 0) continue;
            struct input_event ev;
            if (read(fd, &ev, sizeof(ev)) != (ssize_t)sizeof(ev)) break;
            if (ev.type == EV_ABS && ev.code == ABS_MT_POSITION_X) x = ev.value;
            if (ev.type == EV_ABS && ev.code == ABS_MT_POSITION_Y) y = ev.value;
            if (ev.type == EV_KEY && ev.code == BTN_TOUCH) pending = ev.value;
            // Report once the frame is complete, so the coordinates belong to it.
            if (ev.type == EV_SYN && ev.code == SYN_REPORT && pending >= 0) {
                printf("touch %s at raw %d,%d\n", pending ? "down" : "up", x, y);
                fflush(stdout);
                pending = -1;
            }
        }
        return 0;
    }
    if (!strcmp(argv[1], "tap") && argc >= 4) {
        down(fd, atoi(argv[2]), atoi(argv[3]));
        sleep_ms(60);
        up(fd);
    } else if (!strcmp(argv[1], "hold") && argc >= 5) {
        down(fd, atoi(argv[2]), atoi(argv[3]));
        sleep_ms(atoi(argv[4]));
        up(fd);
    } else if (!strcmp(argv[1], "swipe") && argc >= 7) {
        int x1 = atoi(argv[2]), y1 = atoi(argv[3]), x2 = atoi(argv[4]), y2 = atoi(argv[5]), ms = atoi(argv[6]);
        int steps = ms / 16 > 2 ? ms / 16 : 2;
        down(fd, x1, y1);
        for (int i = 1; i <= steps; ++i) {
            sleep_ms(ms / steps);
            move(fd, x1 + (x2 - x1) * i / steps, y1 + (y2 - y1) * i / steps);
        }
        up(fd);
    } else {
        fprintf(stderr, "bad arguments\n");
        return 2;
    }
    return 0;
}
