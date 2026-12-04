#ifndef WIFI_MANAGER_H
#define WIFI_MANAGER_H

#include <stdbool.h>
#include "freertos/FreeRTOS.h"

void wifi_manager_init(void);

bool wifi_manager_wait_connected(TickType_t timeout);

#endif