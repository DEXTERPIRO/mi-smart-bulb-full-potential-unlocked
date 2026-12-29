package com.miambient.companion

/**
 * Built-in presets and safe on-bulb Yeelight colour flows (flashing capped at <= 2/sec).
 */
object BulbPresets {

    data class PresetItem(
        val name: String,
        val isRgb: Boolean,
        val brightness: Int,
        val colorTemp: Int,
        val r: Int,
        val g: Int,
        val b: Int,
    )

    data class EffectItem(
        val name: String,
        val flowExpression: String,
    )

    val PRESETS: List<PresetItem> = listOf(
        PresetItem("Focus Daylight", false, 100, 5500, 255, 250, 240),
        PresetItem("Warm Relax", false, 55, 2700, 255, 200, 140),
        PresetItem("Reading", false, 85, 4000, 255, 236, 200),
        PresetItem("Night Light", false, 10, 1700, 255, 130, 50),
        PresetItem("Sunset Glow", true, 65, 2700, 255, 107, 53),
        PresetItem("Ocean Calm", true, 55, 5000, 30, 136, 229),
        PresetItem("Movie Night", true, 20, 2700, 74, 20, 140),
        PresetItem("Forest", true, 60, 4000, 46, 125, 50),
    )

    // Yeelight start_cf format: duration_ms, mode(1=RGB, 2=CT), value, brightness
    // All flashing steps are >= 500 ms (<= 2 flashes/sec).
    val EFFECTS: List<EffectItem> = listOf(
        EffectItem(
            "Breathing",
            "1800,1,${YeelightLanClient.rgbInt(100, 175, 255)},70," +
                "1800,1,${YeelightLanClient.rgbInt(50, 110, 220)},15",
        ),
        EffectItem(
            "Candlelight",
            "650,2,1900,55,550,2,1700,35,800,2,2100,62,600,2,1800,42",
        ),
        EffectItem(
            "Rainbow",
            "2500,1,${YeelightLanClient.rgbInt(255, 60, 60)},75," +
                "2500,1,${YeelightLanClient.rgbInt(255, 190, 40)},75," +
                "2500,1,${YeelightLanClient.rgbInt(60, 230, 100)},75," +
                "2500,1,${YeelightLanClient.rgbInt(50, 160, 255)},75," +
                "2500,1,${YeelightLanClient.rgbInt(175, 70, 255)},75",
        ),
        EffectItem(
            "Sunset Fade",
            "3000,1,${YeelightLanClient.rgbInt(255, 175, 70)},70," +
                "3000,1,${YeelightLanClient.rgbInt(255, 95, 55)},60," +
                "3000,1,${YeelightLanClient.rgbInt(140, 60, 150)},40," +
                "3000,1,${YeelightLanClient.rgbInt(255, 120, 60)},60",
        ),
        EffectItem(
            "Ocean Pulse",
            "2600,1,${YeelightLanClient.rgbInt(20, 65, 190)},50," +
                "2600,1,${YeelightLanClient.rgbInt(0, 185, 220)},65," +
                "2600,1,${YeelightLanClient.rgbInt(30, 150, 145)},45",
        ),
        EffectItem(
            "Slow Alert",
            "600,1,${YeelightLanClient.rgbInt(255, 60, 30)},85," +
                "600,1,${YeelightLanClient.rgbInt(255, 165, 0)},35",
        ),
    )
}
