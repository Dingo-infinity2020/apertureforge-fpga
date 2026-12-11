#include "platform_drivers.h"

spi_device lmk04828_spi = {
    T510_SPI_BASEADDR,
    0,
    1,
    0,
    0,
    0
};

static XGpioPs gpio_instance;
static XSpiPs  spi_instance;

int32_t platform_init(void) {
    XGpioPs_Config *gcfg;
    XSpiPs_Config  *scfg;

#ifdef SDT
    gcfg = XGpioPs_LookupConfig(T510_GPIO_BASEADDR);
#else
    gcfg = XGpioPs_LookupConfig(XPAR_PSU_GPIO_0_DEVICE_ID);
#endif
    if (!gcfg) return FAILURE;
    if (XGpioPs_CfgInitialize(&gpio_instance, gcfg, gcfg->BaseAddr) != XST_SUCCESS)
        return FAILURE;

#ifdef SDT
    scfg = XSpiPs_LookupConfig(T510_SPI_BASEADDR);
#else
    scfg = XSpiPs_LookupConfig(XPAR_XSPIPS_0_DEVICE_ID);
#endif
    if (!scfg) return FAILURE;
    if (XSpiPs_CfgInitialize(&spi_instance, scfg, scfg->BaseAddress) != XST_SUCCESS)
        return FAILURE;

    gpio_direction_output(LMK_REF_SELECT0, 0); // Onboard 10 MHz TCXO
    gpio_direction_output(LMK_REF_SELECT1, 1);
    gpio_direction_output(LMK_SYNC, 0);
    gpio_direction_output(LMK_RESET, 1);
    return SUCCESS;
}

int32_t spi_write_and_read(spi_device *dev, uint8_t *data, uint8_t bytes_number) {
    uint32_t initss = XSpiPs_ReadReg(dev->base_address, XSPIPS_CR_OFFSET);
    initss = (initss & (uint32_t)(~XSPIPS_CR_SSCTRL_MASK)) | (0x7U << XSPIPS_CR_SSCTRL_SHIFT);
    XSpiPs_WriteReg(dev->base_address, XSPIPS_CR_OFFSET, initss);

    XSpiPs_SetOptions(&spi_instance,
        XSPIPS_MASTER_OPTION |
        XSPIPS_DECODE_SSELECT_OPTION |
        XSPIPS_FORCE_SSELECT_OPTION |
        ((dev->cpol == 1) ? XSPIPS_CLK_ACTIVE_LOW_OPTION : 0) |
        ((dev->cpha == 1) ? XSPIPS_CLK_PHASE_1_OPTION : 0));
    XSpiPs_SetSlaveSelect(&spi_instance, (uint8_t)0x7);
    XSpiPs_SetClkPrescaler(&spi_instance, XSPIPS_CLK_PRESCALE_64);
    XSpiPs_SetSlaveSelect(&spi_instance, (uint8_t)(0xFU & ~dev->chip_select));
    XSpiPs_PolledTransfer(&spi_instance, data, data, bytes_number);
    XSpiPs_SetSlaveSelect(&spi_instance, (uint8_t)0x7);
    return SUCCESS;
}

int32_t gpio_direction_output(uint8_t gpio, uint8_t value) {
    XGpioPs_SetDirectionPin(&gpio_instance, gpio, 1);
    XGpioPs_SetOutputEnablePin(&gpio_instance, gpio, 1);
    XGpioPs_WritePin(&gpio_instance, gpio, value);
    return SUCCESS;
}

int32_t gpio_set_value(uint8_t gpio, uint8_t value) {
    XGpioPs_WritePin(&gpio_instance, gpio, value);
    return SUCCESS;
}

void udelay(uint32_t usecs) { usleep(usecs); }
void mdelay(uint32_t msecs) { usleep(msecs * 1000U); }
