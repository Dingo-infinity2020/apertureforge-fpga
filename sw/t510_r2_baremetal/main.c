#include <stdio.h>
#include <stdint.h>
#include "xil_io.h"
#include "xil_printf.h"
#include "xil_cache.h"
#include "sleep.h"
#include "xrfdc.h"
#include "platform_drivers.h"
#include "lmk04828.h"

#define ENG_BASE        0x80080000U
#define ENG_CTRL        (ENG_BASE + 0x00U)
#define ENG_STATUS      (ENG_BASE + 0x04U)
#define ENG_RFCLK       (ENG_BASE + 0x08U)
#define ENG_VERSION     (ENG_BASE + 0x0CU)

#define MB_BASE         0xFFFC0000U
#define MB_STATE        (MB_BASE + 0x00U)
#define MB_LMK_STAT     (MB_BASE + 0x04U)
#define MB_RFCLK        (MB_BASE + 0x08U)
#define MB_ENG_VER      (MB_BASE + 0x0CU)
#define MB_ADC_T0_ST    (MB_BASE + 0x10U)
#define MB_DAC_T0_ST    (MB_BASE + 0x14U)
#define MB_ADC_T1_ST    (MB_BASE + 0x18U)
#define MB_DAC_T2_ST    (MB_BASE + 0x1CU)
#define MB_CMD_REQ      (MB_BASE + 0x20U)
#define MB_CMD_ARG0     (MB_BASE + 0x24U)
#define MB_CMD_RET      (MB_BASE + 0x28U)

static XRFdc RFdcInst;

static void update_status_regs(void) {
    XRFdc_IPStatus ip_stat;
    XRFdc_GetIPStatus(&RFdcInst, &ip_stat);
    Xil_Out32(MB_RFCLK,     Xil_In32(ENG_RFCLK));
    Xil_Out32(MB_ENG_VER,   Xil_In32(ENG_VERSION));
    Xil_Out32(MB_ADC_T0_ST, ip_stat.ADCTileStatus[0].TileState);
    Xil_Out32(MB_DAC_T0_ST, ip_stat.DACTileStatus[0].TileState);
    Xil_Out32(MB_ADC_T1_ST, ip_stat.ADCTileStatus[1].TileState);
    Xil_Out32(MB_DAC_T2_ST, ip_stat.DACTileStatus[2].TileState);
    Xil_DCacheFlushRange(MB_BASE, 64);
}

int main(void) {
    struct metal_init_params init_param = METAL_INIT_DEFAULTS;
    XRFdc_Config *cfg;
    XRFdc_DSA_Settings dsa;
    uint32_t st;

    Xil_DCacheDisable();
    Xil_Out32(MB_STATE,   0x52320000U);
    Xil_Out32(MB_CMD_REQ, 0U);
    Xil_Out32(MB_CMD_RET, 0U);

    xil_printf("\r\n=== T510 Stage R2 RFDC Baremetal Init (AF510002) ===\r\n");

    if (platform_init() != SUCCESS) {
        xil_printf("ERROR: platform_init failed\r\n");
        Xil_Out32(MB_STATE, 0x5232E001U);
        while (1) {}
    }

    gpio_set_value(LMK_RESET, 1);
    mdelay(100);
    gpio_set_value(LMK_RESET, 0);
    mdelay(100);
    gpio_set_value(LMK_SYNC, 0);

    xil_printf("Configuring LMK04828 @ 245.76 MHz...\r\n");
    lmk04828_config(&lmk04828_spi, 245760000U);
    lmk04828_set_sysref_req_mode(&lmk04828_spi);

    {
        uint32_t p1 = (lmk04828_spi_read(&lmk04828_spi, 0x182) >> 1) & 1U;
        uint32_t p2 = (lmk04828_spi_read(&lmk04828_spi, 0x183) >> 1) & 1U;
        uint32_t r6 = (uint32_t)(lmk04828_spi_read(&lmk04828_spi, 0x006) & 0xFF);
        Xil_Out32(MB_LMK_STAT, (r6 << 8) | (p2 << 1) | p1);
        xil_printf("LMK04828 locked: PLL1=%u PLL2=%u reg6=0x%02x\r\n", p1, p2, r6);
    }
    Xil_Out32(MB_STATE, 0x52320001U);

    if (metal_init(&init_param)) {
        xil_printf("ERROR: metal_init failed\r\n");
        Xil_Out32(MB_STATE, 0x5232E002U);
        while (1) {}
    }

#ifdef SDT
    cfg = XRFdc_LookupConfig(T510_RFDC_BASEADDR);
#else
    cfg = XRFdc_LookupConfig(XPAR_XRFDC_0_DEVICE_ID);
#endif
    if (!cfg) {
        xil_printf("ERROR: XRFdc_LookupConfig failed\r\n");
        Xil_Out32(MB_STATE, 0x5232E003U);
        while (1) {}
    }

#ifndef SDT
    {
        struct metal_device *dev = NULL;
        XRFdc_RegisterMetal(&RFdcInst, XPAR_XRFDC_0_DEVICE_ID, &dev);
    }
#endif
    st = XRFdc_CfgInitialize(&RFdcInst, cfg);
    if (st != XRFDC_SUCCESS) {
        xil_printf("ERROR: XRFdc_CfgInitialize failed (%u)\r\n", st);
        Xil_Out32(MB_STATE, 0x5232E004U);
        while (1) {}
    }

    // Reset clock-source tiles first, then active data tiles
    XRFdc_Reset(&RFdcInst, XRFDC_DAC_TILE, 2);
    XRFdc_Reset(&RFdcInst, XRFDC_DAC_TILE, 1);
    XRFdc_Reset(&RFdcInst, XRFDC_DAC_TILE, 0);
    XRFdc_Reset(&RFdcInst, XRFDC_ADC_TILE, 1);
    XRFdc_Reset(&RFdcInst, XRFDC_ADC_TILE, 0);
    mdelay(200);

    // Configure ADC Tile 0 enabled blocks: Nyquist Zone 2 (1.536-3.072 GHz), DSA=0 dB, Dither=1
    dsa.DisableRTS  = 1;
    dsa.Attenuation = 0.0f;
    for (uint32_t b = 0; b < 4; b++) {
        if (XRFdc_IsADCBlockEnabled(&RFdcInst, 0, b)) {
            XRFdc_SetNyquistZone(&RFdcInst, XRFDC_ADC_TILE, 0, b, XRFDC_EVEN_NYQUIST_ZONE);
            XRFdc_SetDSA(&RFdcInst, 0, b, &dsa);
            XRFdc_SetDither(&RFdcInst, 0, b, 1);
            xil_printf("ADC T0 B%u: NZ2, DSA=0dB, Dither=1\r\n", b);
        }
    }

    // Configure DAC Tile 0 enabled blocks: Nyquist Zone 1 (0-3.072 GHz), VOP=20000 uA
    for (uint32_t b = 0; b < 4; b++) {
        if (XRFdc_IsDACBlockEnabled(&RFdcInst, 0, b)) {
            XRFdc_SetNyquistZone(&RFdcInst, XRFDC_DAC_TILE, 0, b, XRFDC_ODD_NYQUIST_ZONE);
            XRFdc_SetDACVOP(&RFdcInst, 0, b, 20000U);
            xil_printf("DAC T0 B%u: NZ1, VOP=20000uA\r\n", b);
        }
    }

    mdelay(300);
    update_status_regs();
    Xil_Out32(MB_STATE, 0x52320003U);
    xil_printf("READY! ENG_VER=0x%08x RFCLK=%u ADC_T0=%u DAC_T0=%u\r\n",
               Xil_In32(MB_ENG_VER), Xil_In32(MB_RFCLK),
               Xil_In32(MB_ADC_T0_ST), Xil_In32(MB_DAC_T0_ST));

    // Mailbox loop for live VOP / DSA / NCO tuning via XSDB
    while (1) {
        uint32_t cmd = Xil_In32(MB_CMD_REQ);
        if (cmd != 0U) {
            uint32_t arg0 = Xil_In32(MB_CMD_ARG0);
            uint32_t ret  = 0U;
            if (cmd == 1U) { // Set DAC0/1 VOP (uA, 2250..40500)
                for (uint32_t b = 0; b < 4; b++) {
                    if (XRFdc_IsDACBlockEnabled(&RFdcInst, 0, b))
                        ret |= XRFdc_SetDACVOP(&RFdcInst, 0, b, arg0);
                }
            } else if (cmd == 2U) { // Set ADC0/1 DSA (tenths of dB, e.g. 60 = 6.0 dB)
                dsa.DisableRTS  = 1;
                dsa.Attenuation = ((float)arg0) / 10.0f;
                for (uint32_t b = 0; b < 4; b++) {
                    if (XRFdc_IsADCBlockEnabled(&RFdcInst, 0, b))
                        ret |= XRFdc_SetDSA(&RFdcInst, 0, b, &dsa);
                }
            } else if (cmd == 3U) { // Set DAC0/1 NCO freq (kHz, e.g. 2304000 = 2304.0 MHz)
                XRFdc_Mixer_Settings ms;
                for (uint32_t b = 0; b < 4; b++) {
                    if (XRFdc_IsDACBlockEnabled(&RFdcInst, 0, b)) {
                        ret |= XRFdc_GetMixerSettings(&RFdcInst, XRFDC_DAC_TILE, 0, b, &ms);
                        ms.EventSource = XRFDC_EVNT_SRC_TILE;
                        ms.Freq = ((double)arg0) / 1000.0;
                        ret |= XRFdc_SetMixerSettings(&RFdcInst, XRFDC_DAC_TILE, 0, b, &ms);
                        ret |= XRFdc_ResetNCOPhase(&RFdcInst, XRFDC_DAC_TILE, 0, b);
                        ret |= XRFdc_UpdateEvent(&RFdcInst, XRFDC_DAC_TILE, 0, b, XRFDC_EVENT_MIXER);
                    }
                }
            } else if (cmd == 4U) {
                update_status_regs();
            }
            Xil_Out32(MB_CMD_RET, ret);
            Xil_Out32(MB_CMD_REQ, 0U);
        }
        mdelay(5);
    }
    return 0;
}
