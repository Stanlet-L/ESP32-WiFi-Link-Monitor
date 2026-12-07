
#include <assert.h>

#include "esp_err.h"
#include "esp_log.h"
#include "esp_wifi.h"
#include "esp_wifi_default.h"
#include "esp_netif.h"
#include "esp_event.h"
#include "esp_netif_ip_addr.h"
#include "freertos/FreeRTOS.h"
#include "freertos/event_groups.h"
#include "freertos/timers.h"
#include "freertos/task.h"
#include "sdkconfig.h"
#include <stdint.h>
#include <stdbool.h>

#include "wifi_manager.h"

#define WIFI_CONNECTED_BIT BIT0
#define RETRY_DELAY_MS     10000
#define RETRY_COUNT_MAX    CONFIG_WIFI_MAXIMUM_RETRY
ESP_EVENT_DEFINE_BASE(WIFI_MANAGER_EVENT);
#define WIFI_RETRY_EVENT 0

static uint32_t s_disconnect_count = 0;
static bool s_wifi_associated = false;
static portMUX_TYPE s_count_lock =
    portMUX_INITIALIZER_UNLOCKED;

static const char *TAG = "WIFI_MANAGER";
static EventGroupHandle_t s_wifi_event_group;
static TimerHandle_t s_retry_timer;

static int s_retry_num = 0;

static void request_connection(void)
{
    esp_err_t ret = esp_wifi_connect();

    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Connect request failed: %s",
                 esp_err_to_name(ret));
        if (xTimerReset(s_retry_timer, 0) != pdPASS) {
            ESP_LOGE(TAG, "Failed to start retry timer");
        }
    }
}

static void retry_timer_callback(TimerHandle_t timer)
{
    esp_err_t ret = esp_event_post(
        WIFI_MANAGER_EVENT,
        WIFI_RETRY_EVENT,
        NULL,
        0,
        0
    );

    if (ret != ESP_OK) {
        ESP_LOGE(TAG, "Failed to post retry event");

        if (xTimerReset(timer, 0) != pdPASS) {
            ESP_LOGE(TAG, "Failed to restart retry timer");
        }
    }
}

static void wifi_event_handler(
    void *arg,
    esp_event_base_t event_base,
    int32_t event_id,
    void *event_data)
{
    if (event_base == WIFI_EVENT &&
        event_id == WIFI_EVENT_STA_START) {

        ESP_LOGI(TAG, "Wi-Fi station started");

        request_connection();

    } else if (event_base == WIFI_EVENT &&
               event_id == WIFI_EVENT_STA_CONNECTED) {

        s_wifi_associated = true;
        ESP_LOGI(TAG, "Connected to AP");
        
    } else if (event_base == WIFI_EVENT &&
               event_id == WIFI_EVENT_STA_DISCONNECTED) {

        ESP_LOGW(TAG, "Wi-Fi disconnected");
        // TODO 1: Clear WIFI_CONNECTED_BIT
        xEventGroupClearBits(s_wifi_event_group, WIFI_CONNECTED_BIT);
        // TODO 2: Check whether Wi-Fi has ever obtained an IP
        if (s_retry_num < RETRY_COUNT_MAX) {
            request_connection();
            s_retry_num++;
        }else{
            if (xTimerReset(s_retry_timer, 0) != pdPASS) 
            {
                ESP_LOGE(TAG, "Failed to start retry timer");
            }
        }
        if (s_wifi_associated) {
            s_wifi_associated = false;
            taskENTER_CRITICAL(&s_count_lock);
            s_disconnect_count++;
            taskEXIT_CRITICAL(&s_count_lock);
        }
    } else if (event_base == IP_EVENT &&
               event_id == IP_EVENT_STA_GOT_IP) {

        ip_event_got_ip_t *event =
            (ip_event_got_ip_t *)event_data;
        
        s_retry_num = 0;
        xEventGroupSetBits(s_wifi_event_group, WIFI_CONNECTED_BIT);

        ESP_LOGI(TAG, "Got IP: " IPSTR,
                 IP2STR(&event->ip_info.ip));


    } else if(event_base == WIFI_MANAGER_EVENT &&
              event_id == WIFI_RETRY_EVENT){    
        
        EventBits_t bits = xEventGroupGetBits(s_wifi_event_group);
        if (!(bits & WIFI_CONNECTED_BIT)) {
            s_retry_num = 0;
            ESP_LOGI(TAG, "Retry timer expired, reconnecting...");
            request_connection();
        }
    }
}

void wifi_manager_init(void)
{
    s_wifi_event_group = xEventGroupCreate();
    assert(s_wifi_event_group != NULL);

    s_retry_timer = xTimerCreate("wifi_retry",
                                pdMS_TO_TICKS(RETRY_DELAY_MS),
                                pdFALSE,
                                NULL,
                                retry_timer_callback);
    assert(s_retry_timer != NULL);
    // Create Station interface
    esp_netif_t *sta_netif = esp_netif_create_default_wifi_sta();
    assert(sta_netif);

    // Initialize Wi-Fi driver
    wifi_init_config_t cfg = WIFI_INIT_CONFIG_DEFAULT();
    ESP_ERROR_CHECK(esp_wifi_init(&cfg));

    // TODO 5: Register Wi-Fi events
    ESP_ERROR_CHECK(esp_event_handler_instance_register(WIFI_EVENT,
                                                        ESP_EVENT_ANY_ID,
                                                        &wifi_event_handler,
                                                        NULL,
                                                        NULL));

    // TODO 6: Register IP event
    ESP_ERROR_CHECK(esp_event_handler_instance_register(IP_EVENT,
                                                        IP_EVENT_STA_GOT_IP,
                                                        &wifi_event_handler,
                                                        NULL,
                                                        NULL));
    ESP_ERROR_CHECK(esp_event_handler_instance_register(WIFI_MANAGER_EVENT,
                                                        WIFI_RETRY_EVENT,
                                                        &wifi_event_handler,
                                                        NULL,
                                                        NULL));

    // 8. Configure Wi-Fi
    wifi_config_t wifi_config = {
        .sta = {
            .ssid = CONFIG_WIFI_SSID,
            .password = CONFIG_WIFI_PASSWORD,
        },
    };

    // 9. Set Wi-Fi mode
    ESP_ERROR_CHECK(esp_wifi_set_mode(WIFI_MODE_STA));

    // 10. Apply Wi-Fi configuration
    ESP_ERROR_CHECK(esp_wifi_set_config(
        WIFI_IF_STA,
        &wifi_config
    ));

    // 11. Disable Wi-Fi power saving
    //ESP_ERROR_CHECK(esp_wifi_set_ps(WIFI_PS_NONE));

    // 12. Start Wi-Fi
    ESP_ERROR_CHECK(esp_wifi_start());

    ESP_LOGI(TAG, "Wi-Fi driver and event handlers initialized");
}


bool wifi_manager_wait_connected(TickType_t timeout)
{
    EventBits_t bits = xEventGroupWaitBits(
        s_wifi_event_group,
        WIFI_CONNECTED_BIT,
        pdFALSE,
        pdFALSE,
        timeout
    );

    return (bits & WIFI_CONNECTED_BIT) != 0;
}


uint32_t wifi_manager_get_disconnect_count(void)
{
    uint32_t count;

    taskENTER_CRITICAL(&s_count_lock);

    count = s_disconnect_count;

    taskEXIT_CRITICAL(&s_count_lock);

    return count;
}