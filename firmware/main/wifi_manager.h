#ifndef WIFI_MANAGER_H
#define WIFI_MANAGER_H

#include <stdbool.h>
#include "freertos/FreeRTOS.h"
#include <stdint.h>


void wifi_manager_init(void);

uint32_t wifi_manager_get_disconnect_count(void);

bool wifi_manager_wait_connected(TickType_t timeout);

#endif