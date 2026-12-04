

#include "esp_err.h"
#include "esp_log.h"
#include "nvs_flash.h"
#include "esp_netif.h"
#include "esp_event.h"

#include "wifi_manager.h"
#include "udp_server.h"
git status

static const char *TAG = "MAIN";


static void system_init(void)
{
    
    // TODO 1: Initialize NVS
    // TODO 2: Handle recoverable NVS errors
    // TODO 3: Check final NVS initialization result
    esp_err_t ret = nvs_flash_init();
    if (ret == ESP_ERR_NVS_NO_FREE_PAGES || ret == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        ret = nvs_flash_init();
    }
    ESP_ERROR_CHECK( ret );

    // TODO 4: Initialize ESP-NETIF
    ESP_ERROR_CHECK(esp_netif_init());
   
    // TODO 5: Create default event loop
    ESP_ERROR_CHECK(esp_event_loop_create_default());  

    // TODO 6: Log initialization success
    ESP_LOGI(TAG, "initialization success");

}

void app_main(void)
{
    ESP_LOGI(TAG, "Wi-Fi Link Quality Monitor starting");

    // TODO 7: Initialize system
    system_init();

    // Wi-Fi Manager (next step)
    wifi_manager_init();

    // UDP Server (future step)

    udp_server_start();

    ESP_LOGI(TAG, "System initialization completed");


}
