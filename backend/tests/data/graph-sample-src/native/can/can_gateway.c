#include <stdio.h>
#include "log.h"

static int forward_frame(int id, const unsigned char *data, int len) {
    if (len > 8) {
        log_error("frame too long: id=0x%x len=%d", id, len);
        return -1;
    }
    log_debug("forward id=0x%x", id);
    return 0;
}

int can_gateway_rx(int id, const unsigned char *data, int len) {
    log_info("rx id=0x%x", id);
    return forward_frame(id, data, len);
}
