
#include <errno.h>
#include <unistd.h>
#include <stdint.h>
#include <stdbool.h>
#include <fcntl.h>
#include <sys/select.h>

#include "esp_err.h"
#include "esp_log.h"
#include "esp_event.h"
#include "esp_wifi.h"
#include "esp_vfs_eventfd.h"

#include "lwip/sockets.h"
#include "lwip/inet.h"
#include "sdkconfig.h"

#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

#include "udp_server.h"
#include "wifi_manager.h"

#define RX_BUFFER_SIZE       128
#define UDP_TASK_STACK_SIZE  4096
#define UDP_TASK_PRIORITY    5
#define SOCKET_RETRY_MS      200

static const char *TAG = "UDP_SERVER";

static int s_disconnect_fd = -1;


/* =========================================
 * 1. Wi-Fi disconnection notification
 * ========================================= */

static void udp_disconnect_handler(
    void *arg,
    esp_event_base_t event_base,
    int32_t event_id,
    void *event_data)
{
    uint64_t value = 1;

    ssize_t ret = write(
        s_disconnect_fd,
        &value,
        sizeof(value)
    );

    if (ret != sizeof(value)) {
        ESP_LOGE(TAG,
                 "Disconnect notification failed: errno %d",
                 errno);
    }
}


/* =========================================
 * 2. Clear stale disconnect notifications
 * ========================================= */

static bool clear_pending_disconnect(void)
{
    fd_set read_fds;

    FD_ZERO(&read_fds);
    FD_SET(s_disconnect_fd, &read_fds);

    struct timeval no_wait = {0};

    int ret = select(
        s_disconnect_fd + 1,
        &read_fds,
        NULL,
        NULL,
        &no_wait
    );

    if (ret < 0) {
        ESP_LOGE(TAG,
                 "Event FD check failed: errno %d",
                 errno);
        return false;
    }

    if (ret > 0 &&
        FD_ISSET(s_disconnect_fd, &read_fds)) {

        uint64_t value;

        if (read(s_disconnect_fd,
                 &value,
                 sizeof(value)) != sizeof(value)) {
            ESP_LOGE(TAG, "Failed to clear Event FD");
            return false;
        }
    }

    return true;
}


/* =========================================
 * 3. Manage one UDP socket lifecycle
 * ========================================= */

static void udp_server_run(void)
{
    struct sockaddr_in server_addr = {
        .sin_family = AF_INET,
        .sin_port = htons(CONFIG_UDP_PORT),
        .sin_addr.s_addr = htonl(INADDR_ANY),
    };

    int sock = socket(
        AF_INET,
        SOCK_DGRAM,
        IPPROTO_UDP
    );

    if (sock < 0) {
        ESP_LOGE(TAG,
                 "Socket creation failed: errno %d",
                 errno);
        return;
    }

    int ret = bind(
        sock,
        (struct sockaddr *)&server_addr,
        sizeof(server_addr)
    );

    if (ret < 0) {
        ESP_LOGE(TAG,
                 "Bind failed: errno %d",
                 errno);

        close(sock);
        return;
    }

    // Set non-blocking socket, let select() handle blocking.
    if (fcntl(sock, F_SETFL, O_NONBLOCK) < 0) {
        ESP_LOGE(TAG,
                 "Failed to configure non-blocking socket");

        close(sock);
        return;
    }

    ESP_LOGI(TAG,
             "Socket bound to port %d",
             CONFIG_UDP_PORT);

    uint8_t rx_buffer[RX_BUFFER_SIZE];

    int max_fd = (sock > s_disconnect_fd) ? sock : s_disconnect_fd;

    while (wifi_manager_wait_connected(0)) {

        fd_set read_fds;
        fd_set error_fds;

        FD_ZERO(&read_fds);
        FD_ZERO(&error_fds);

        FD_SET(sock, &read_fds);
        FD_SET(s_disconnect_fd, &read_fds);

        FD_SET(sock, &error_fds);

        // Block until data, disconnection or error.
        int ready = select(
            max_fd + 1, 
            &read_fds,
            NULL,
            &error_fds,
            NULL
        );
        /*
            int ready = select(
                max_fd + 1,      => nfds, checking range of fd numbers
                &read_fds,       => readfds, monitor readable
                NULL,            => writefds, null
                &error_fds,      => exceptfds, monitor exception
                NULL             => timeout, forever
            );
        */

        if (ready < 0) {

            if (errno == EINTR) {
                continue;
            }

            ESP_LOGE(TAG,
                     "select failed: errno %d",
                     errno);
            break;
        }

        // Give disconnection the highest priority.
        if (FD_ISSET(s_disconnect_fd, &read_fds)) {

            uint64_t value;

            if (read(s_disconnect_fd,
                     &value,
                     sizeof(value)) != sizeof(value)) {

                ESP_LOGE(TAG,
                         "Failed to read disconnect event");
            }

            ESP_LOGW(TAG,
                     "Wi-Fi disconnected, closing socket");

            break;
        }

        // Check socket exception.
        if (FD_ISSET(sock, &error_fds)) {

            ESP_LOGE(TAG, "Socket exception detected");
            break;
        }

        // Handle received UDP datagram.
        if (FD_ISSET(sock, &read_fds)) {

            struct sockaddr_in source_addr = {0};

            socklen_t addr_len = sizeof(source_addr);


            // TODO 1:
            // Receive UDP datagram using recvfrom().
            // Store the received length in len.
            ssize_t  len = recvfrom(sock, 
                                rx_buffer, 
                               sizeof(rx_buffer), 
                               0, 
                               (struct sockaddr *)&source_addr, 
                               &addr_len);


            // TODO 2:
            // Check receive result.
            // EAGAIN / EWOULDBLOCK: continue.
            // Other errors: log and break.
            if (len < 0) {
                if (errno == EAGAIN ||
                    errno == EWOULDBLOCK ||
                    errno == EINTR) {
                continue;}
                ESP_LOGE(TAG, "recvfrom failed: errno %d", errno);
                break;
            }
            ESP_LOGI(TAG, "Received %zd bytes", len);

            // TODO 3:
            // Check Wi-Fi connection again.
            // Break if disconnected.
            if (!wifi_manager_wait_connected(0)) {
                break;
            }


            // TODO 4:
            // Echo the received data using sendto().
            // Store the sent length in sent.
            ssize_t sent = sendto(
                sock,
                rx_buffer,
                len,
                0,
                (struct sockaddr *)&source_addr,
                addr_len
            );


            // TODO 5:
            // Check send result.
            // Temporary send errors: continue.
            // Other socket errors: log and break.
            // Verify sent == len.
            if (sent < 0) {

                if (errno == EAGAIN ||
                    errno == EWOULDBLOCK ||
                    errno == ENOBUFS ||
                    errno == ENOMEM ||
                    errno == EINTR) {

                    ESP_LOGW(TAG, "Temporary send failure");
                    continue;
                }

                ESP_LOGE(TAG,"sendto failed: errno %d", errno);
                break;
            }

            if (sent != len) {
                ESP_LOGE(TAG, "Unexpected send length");
                break;
            }
            ESP_LOGI(TAG, "Echoed %zd bytes", sent);
        }
    }

    close(sock);

    ESP_LOGI(TAG, "Socket closed");
}


/* =========================================
 * 4. Manage UDP task lifecycle
 * ========================================= */

static void udp_server_task(void *arg)
{
    while (1) {

        ESP_LOGI(TAG, "Waiting for Wi-Fi");

        // Wait indefinitely for a usable network.
        if (!wifi_manager_wait_connected(portMAX_DELAY)) {
            continue;
        }

        // Remove old notifications before creating
        // a new socket.
        if (!clear_pending_disconnect()) {
            vTaskDelay(pdMS_TO_TICKS(SOCKET_RETRY_MS));
            continue;
        }

        // Verify connection after clearing events.
        if (!wifi_manager_wait_connected(0)) {
            continue;
        }

        // Run one socket lifecycle.
        udp_server_run();

        // Avoid rapid retries on socket errors.
        vTaskDelay(pdMS_TO_TICKS(SOCKET_RETRY_MS));
    }
}


/* =========================================
 * 5. Initialize and start UDP server
 * ========================================= */

void udp_server_start(void)
{
    // Register Event FD VFS driver.
    esp_vfs_eventfd_config_t config = {
        .max_fds = 1
    };

    ESP_ERROR_CHECK(
        esp_vfs_eventfd_register(&config)
    );

    // Create disconnect event descriptor.
    s_disconnect_fd = eventfd(0, 0);

    if (s_disconnect_fd < 0) {
        ESP_LOGE(TAG,
                 "Event FD creation failed: errno %d",
                 errno);

        ESP_ERROR_CHECK(ESP_FAIL);
    }

    // Register Wi-Fi disconnect event handler.
    ESP_ERROR_CHECK(
        esp_event_handler_register(
            WIFI_EVENT,
            WIFI_EVENT_STA_DISCONNECTED,
            udp_disconnect_handler,
            NULL
        )
    );

    // Create UDP server task.
    BaseType_t ret = xTaskCreate(
        udp_server_task,
        "udp_server",
        UDP_TASK_STACK_SIZE,
        NULL,
        UDP_TASK_PRIORITY,
        NULL
    );

    if (ret != pdPASS) {
        ESP_LOGE(TAG, "Failed to create UDP task");

        ESP_ERROR_CHECK(ESP_ERR_NO_MEM);
    }

    ESP_LOGI(TAG, "UDP server task created");
}
