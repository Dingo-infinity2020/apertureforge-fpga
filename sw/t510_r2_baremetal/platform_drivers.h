#ifndef PLATFORM_DRIVERS_H_
#define PLATFORM_DRIVERS_H_

#include <stdint.h>
#include <stdio.h>
#include "sleep.h"
#include "xparameters.h"
#include "xil_io.h"
#include "xspips.h"
#include "xgpiops.h"

#define GPIO_OFFSET      78
#define LMK_SYNC         (GPIO_OFFSET + 0)
#define LMK_RESET        29
#define LMK_REF_SELECT1  34
#define LMK_REF_SELECT0  33

#define SUCCESS          0
#define FAILURE          -1
#define ARRAY_SIZE(ar)   (sizeof(ar)/sizeof((ar)[0]))

#ifdef SDT
#define T510_SPI_BASEADDR   XPAR_XSPIPS_0_BASEADDR
#define T510_GPIO_BASEADDR  XPAR_XGPIOPS_0_BASEADDR
#define T510_RFDC_BASEADDR  XPAR_XRFDC_0_BASEADDR
#else
#define T510_SPI_BASEADDR   XPAR_PSU_SPI_1_BASEADDR
#define T510_GPIO_BASEADDR  XPAR_PSU_GPIO_0_BASEADDR
#define T510_RFDC_BASEADDR  XPAR_XRFDC_0_BASEADDR
#endif

typedef struct {
    uint32_t base_address;
    uint32_t device_id;
    uint8_t  chip_select;
    uint32_t cpha;
    uint32_t cpol;
    uint8_t  id_no;
} spi_device;

extern spi_device lmk04828_spi;

int32_t platform_init(void);
int32_t spi_write_and_read(spi_device *dev, uint8_t *data, uint8_t bytes_number);
int32_t gpio_direction_output(uint8_t gpio, uint8_t value);
int32_t gpio_set_value(uint8_t gpio, uint8_t value);
void udelay(uint32_t usecs);
void mdelay(uint32_t msecs);

#endif
