// SPDX-License-Identifier: MIT
/*
 * Read or set the battery charge limit (SMC key BCLM) on Intel MacBooks.
 *
 * From https://github.com/jtbrough/macbook-charge-limit. Local changes: the
 * BFCL key is not used (reading it fails on MacBookPro13,2), new limits are
 * 50 to 100, output is only the number, and a lock and retries were added.
 * The code that talks to the SMC is unchanged.
 *
 * Run as root.
 *
 * MIT License
 *
 * Copyright (c) 2026 Jordan Brough
 *
 * Permission is hereby granted, free of charge, to any person obtaining a copy
 * of this software and associated documentation files (the "Software"), to deal
 * in the Software without restriction, including without limitation the rights
 * to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
 * copies of the Software, and to permit persons to whom the Software is
 * furnished to do so, subject to the following conditions:
 *
 * The above copyright notice and this permission notice shall be included in all
 * copies or substantial portions of the Software.
 *
 * THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
 * IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
 * FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
 * AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
 * LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
 * OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
 * SOFTWARE.
 */

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/io.h>
#include <unistd.h>

#define APPLESMC_DATA_PORT 0x300
#define APPLESMC_CMD_PORT 0x304
#define APPLESMC_NR_PORTS 32

#define SMC_STATUS_AWAITING_DATA 0x01
#define SMC_STATUS_IB_CLOSED 0x02
#define SMC_STATUS_BUSY 0x04

#define APPLESMC_MIN_WAIT_US 8
#define APPLESMC_READ_CMD 0x10
#define APPLESMC_WRITE_CMD 0x11

static int read_first_line(const char *path, char *buf, size_t len)
{
    FILE *file;
    size_t used;

    if (len == 0)
        return -EINVAL;

    file = fopen(path, "r");
    if (!file)
        return -errno;

    if (!fgets(buf, len, file)) {
        int ret = ferror(file) ? -errno : -ENODATA;
        fclose(file);
        return ret;
    }

    fclose(file);

    used = strcspn(buf, "\r\n");
    buf[used] = '\0';
    return 0;
}

static int starts_with(const char *value, const char *prefix)
{
    return strncmp(value, prefix, strlen(prefix)) == 0;
}

static int check_supported_machine(void)
{
    char vendor[128];
    char product[128];
    int ret;

    ret = read_first_line("/sys/class/dmi/id/sys_vendor", vendor, sizeof(vendor));
    if (ret) {
        fprintf(stderr, "Failed to read DMI system vendor: %s\n", strerror(-ret));
        return ret;
    }

    ret = read_first_line("/sys/class/dmi/id/product_name", product, sizeof(product));
    if (ret) {
        fprintf(stderr, "Failed to read DMI product name: %s\n", strerror(-ret));
        return ret;
    }

    if (strcmp(vendor, "Apple Inc.") != 0 || !starts_with(product, "MacBook")) {
        fprintf(stderr,
                "Refusing to access Apple SMC ports on unsupported hardware: "
                "vendor=\"%s\" product=\"%s\"\n",
                vendor, product);
        return -ENODEV;
    }

    return 0;
}

static int wait_status(uint8_t val, uint8_t mask)
{
    int us = APPLESMC_MIN_WAIT_US;

    for (int i = 0; i < 24; i++) {
        uint8_t status = inb(APPLESMC_CMD_PORT);
        if ((status & mask) == val)
            return 0;

        usleep(us);
        if (i > 9)
            us <<= 1;
    }

    return -EIO;
}

static int send_byte(uint8_t byte, uint16_t port)
{
    int ret = wait_status(0, SMC_STATUS_IB_CLOSED);
    if (ret)
        return ret;

    ret = wait_status(SMC_STATUS_BUSY, SMC_STATUS_BUSY);
    if (ret)
        return ret;

    outb(byte, port);
    return 0;
}

static int send_command(uint8_t cmd)
{
    int ret = wait_status(0, SMC_STATUS_IB_CLOSED);
    if (ret)
        return ret;

    outb(cmd, APPLESMC_CMD_PORT);
    return 0;
}

static int smc_sane(void)
{
    int ret = wait_status(0, SMC_STATUS_BUSY);
    if (!ret)
        return 0;

    ret = send_command(APPLESMC_READ_CMD);
    if (ret)
        return ret;

    return wait_status(0, SMC_STATUS_BUSY);
}

static int send_key(const char *key)
{
    for (int i = 0; i < 4; i++) {
        int ret = send_byte((uint8_t)key[i], APPLESMC_DATA_PORT);
        if (ret)
            return ret;
    }

    return 0;
}

static int smc_read_ui8(const char *key, uint8_t *value)
{
    int ret = smc_sane();
    if (ret)
        return ret;

    ret = send_command(APPLESMC_READ_CMD);
    if (ret)
        return ret;

    ret = send_key(key);
    if (ret)
        return ret;

    ret = send_byte(1, APPLESMC_DATA_PORT);
    if (ret)
        return ret;

    ret = wait_status(SMC_STATUS_AWAITING_DATA | SMC_STATUS_BUSY,
                      SMC_STATUS_AWAITING_DATA | SMC_STATUS_BUSY);
    if (ret)
        return ret;

    *value = inb(APPLESMC_DATA_PORT);

    for (int i = 0; i < 16; i++) {
        usleep(APPLESMC_MIN_WAIT_US);
        if (!(inb(APPLESMC_CMD_PORT) & SMC_STATUS_AWAITING_DATA))
            break;
        (void)inb(APPLESMC_DATA_PORT);
    }

    return wait_status(0, SMC_STATUS_BUSY);
}

static int smc_write_ui8(const char *key, uint8_t value)
{
    int ret = smc_sane();
    if (ret)
        return ret;

    ret = send_command(APPLESMC_WRITE_CMD);
    if (ret)
        return ret;

    ret = send_key(key);
    if (ret)
        return ret;

    ret = send_byte(1, APPLESMC_DATA_PORT);
    if (ret)
        return ret;

    ret = send_byte(value, APPLESMC_DATA_PORT);
    if (ret)
        return ret;

    return wait_status(0, SMC_STATUS_BUSY);
}

#define LOCK_PATH "/run/t1-touchbar-settings-smc.lock"
#define ATTEMPTS 3
#define RETRY_PAUSE_US 100000

/* Only whole numbers from 50 to 100; returns -1 for anything else. */
static int parse_percent(const char *arg)
{
    size_t len = strlen(arg);

    if (len < 2 || len > 3 || strspn(arg, "0123456789") != len)
        return -1;

    int value = atoi(arg);
    return value >= 50 && value <= 100 ? value : -1;
}

/* The lock keeps two copies of this program apart. The kernel's applesmc
 * driver uses the same ports and does not know about it, hence the retries. */
static int acquire_io(void)
{
    if (check_supported_machine())
        return -1;

    int fd = open(LOCK_PATH, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd < 0 || flock(fd, LOCK_EX) != 0) {
        perror(LOCK_PATH);
        return -1;
    }

    if (ioperm(APPLESMC_DATA_PORT, APPLESMC_NR_PORTS, 1) != 0) {
        perror("ioperm");
        return -1;
    }

    return 0; /* the lock is released when the program exits */
}

static int read_limit(uint8_t *value)
{
    int ret = -EIO;

    for (int i = 0; i < ATTEMPTS; i++) {
        if (i)
            usleep(RETRY_PAUSE_US);
        ret = smc_read_ui8("BCLM", value);
        /* A garbled reply must not be shown as the limit. */
        if (!ret && (*value < 1 || *value > 100))
            ret = -ERANGE;
        if (!ret)
            return 0;
    }

    fprintf(stderr, "Failed to read BCLM: %s\n", strerror(-ret));
    return ret;
}

static int set_limit(uint8_t percent, uint8_t *value)
{
    int ret = read_limit(value);

    for (int i = 0; i < ATTEMPTS; i++) {
        if (ret)
            return ret;
        if (*value == percent)
            return 0;
        if (i)
            usleep(RETRY_PAUSE_US);
        /* The read-back decides whether the write worked. */
        (void)smc_write_ui8("BCLM", percent);
        ret = read_limit(value);
    }

    if (!ret && *value == percent)
        return 0;
    fprintf(stderr, "BCLM did not change: wanted %u, got %u\n", percent, *value);
    return ret ? ret : -EIO;
}

int main(int argc, char **argv)
{
    uint8_t value = 0;
    int percent = 0;
    int set = argc == 3 && strcmp(argv[1], "set") == 0;

    if (set)
        percent = parse_percent(argv[2]);
    if (percent < 0 || (!set && !(argc == 2 && strcmp(argv[1], "read") == 0))) {
        fprintf(stderr, "Usage: smc-charge-limit read | set <50-100>\n");
        return 2;
    }

    if (acquire_io() != 0)
        return 1;
    if (set ? set_limit((uint8_t)percent, &value) : read_limit(&value))
        return 1;

    printf("%u\n", value);
    return 0;
}
