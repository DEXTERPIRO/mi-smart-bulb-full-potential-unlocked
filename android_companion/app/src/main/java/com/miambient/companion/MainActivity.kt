package com.miambient.companion

import android.app.Activity
import android.content.ClipData
import android.content.ClipboardManager
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.os.Build
import android.os.Bundle
import android.provider.Settings
import android.text.InputType
import android.view.Gravity
import android.view.View
import android.view.ViewGroup.LayoutParams.MATCH_PARENT
import android.view.ViewGroup.LayoutParams.WRAP_CONTENT
import android.view.WindowInsets
import android.widget.Button
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast

/**
 * "Obsidian Aurora" — standalone PC-free Mi Ambient controller for Pixel 10.
 * Zero ads, zero analytics, zero third-party SDKs (pure Android SDK + Kotlin stdlib).
 *
 * 4 serene tabs floating over a living atmospheric aurora backdrop:
 * - Light:  Living hero bulb orb, ON/OFF, Brightness & Kelvin spectrum sliders, HSV colour wheel
 * - Scenes: 8 luminous Preset tiles & 6 safe on-bulb Effect flow tiles
 * - Alarm:  Google Clock listener status, 5 selectable bright alarm styles (<= 2/sec), Test/Stop
 * - Setup:  Direct bulb LAN IP, connection probe, collapsible Google Clock debug log
 */
class MainActivity : Activity() {

    private val bulbClient = YeelightLanClient()

    // Live UI state reflected in the hero orb & aurora backdrop
    private var bulbOn: Boolean = true
    private var bulbBrightness: Int = 80
    private var bulbColorTemp: Int = 4000
    private var bulbRgb: Int = Color.parseColor("#4C82F7")
    private var bulbIsRgbMode: Boolean = false

    private lateinit var backdrop: AmbientBackdropView
    private lateinit var headerSubtitle: TextView
    private lateinit var connBadge: TextView
    private lateinit var scrollView: ScrollView
    private lateinit var contentContainer: LinearLayout
    private lateinit var dock: FloatingDockView
    private val tabViews = mutableListOf<View>()
    private var currentTab = 0

    // Light tab refs
    private lateinit var heroOrb: BulbOrbView
    private lateinit var heroCaption: TextView
    private lateinit var briValueText: TextView
    private lateinit var briSlider: SpectrumSliderView
    private lateinit var ctValueText: TextView
    private lateinit var ctSlider: SpectrumSliderView
    private lateinit var colorWheel: ColorWheelView

    // Scenes tab refs
    private val presetTiles = mutableMapOf<String, SceneTileView>()
    private val effectTiles = mutableMapOf<String, SceneTileView>()

    // Alarm tab refs
    private lateinit var accessBadge: TextView
    private lateinit var lastEventText: TextView
    private val alarmStyleTiles = mutableMapOf<String, SceneTileView>()

    // Setup tab refs
    private lateinit var bulbIpInput: EditText
    private lateinit var setupStatusText: TextView
    private lateinit var debugCard: LinearLayout
    private lateinit var debugToggleBtn: Button
    private lateinit var debugLogText: TextView

    private val prefsListener: () -> Unit = {
        runOnUiThread { refreshStatusAndLog() }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val rootFrame = FrameLayout(this)
        backdrop = AmbientBackdropView(this)
        rootFrame.addView(backdrop, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))

        scrollView = ScrollView(this).apply {
            isVerticalScrollBarEnabled = false
            clipToPadding = false
        }
        contentContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(18), dp(22), dp(18), dp(112))
        }
        scrollView.addView(contentContainer, FrameLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT))
        rootFrame.addView(scrollView, FrameLayout.LayoutParams(MATCH_PARENT, MATCH_PARENT))

        // --- Header ---
        contentContainer.addView(buildHeader())

        // --- 4 Tabs ---
        val lightTab = buildLightTab()
        val scenesTab = buildScenesTab()
        val alarmTab = buildAlarmTab()
        val setupTab = buildSetupTab()
        tabViews.addAll(listOf(lightTab, scenesTab, alarmTab, setupTab))
        tabViews.forEachIndexed { idx, view ->
            view.visibility = if (idx == 0) View.VISIBLE else View.GONE
            contentContainer.addView(view)
        }

        // --- Floating bottom pill dock ---
        dock = FloatingDockView(this, listOf("Light", "Scenes", "Alarm", "Setup")) { index ->
            switchTab(index)
        }
        val dockLp = FrameLayout.LayoutParams(MATCH_PARENT, dp(66)).apply {
            gravity = Gravity.BOTTOM
            leftMargin = dp(20)
            rightMargin = dp(20)
            bottomMargin = dp(18)
        }
        rootFrame.addView(dock, dockLp)

        // Respect Pixel 10 / Android 15 edge-to-edge system bars cleanly
        rootFrame.setOnApplyWindowInsetsListener { _, insets ->
            val (topInset, bottomInset) = if (Build.VERSION.SDK_INT >= 30) {
                val bars = insets.getInsets(WindowInsets.Type.systemBars())
                bars.top to bars.bottom
            } else {
                @Suppress("DEPRECATION")
                insets.systemWindowInsetTop to insets.systemWindowInsetBottom
            }
            contentContainer.setPadding(
                dp(18),
                topInset + dp(14),
                dp(18),
                bottomInset + dp(104),
            )
            val lp = dock.layoutParams as FrameLayout.LayoutParams
            lp.bottomMargin = bottomInset + dp(14)
            dock.layoutParams = lp
            insets
        }

        setContentView(rootFrame)
        syncVisuals(animate = false)
        refreshAlarmStyleTiles()
        syncFromRealBulbIfConfigured()
    }

    override fun onResume() {
        super.onResume()
        AppPrefs.addListener(prefsListener)
        refreshStatusAndLog()
    }

    override fun onPause() {
        AppPrefs.removeListener(prefsListener)
        super.onPause()
    }

    private fun switchTab(index: Int) {
        if (index == currentTab || index !in tabViews.indices) return
        val outgoing = tabViews[currentTab]
        val incoming = tabViews[index]
        currentTab = index
        headerSubtitle.text = when (index) {
            0 -> "Direct LAN · PC-Free"
            1 -> "Presets & On-Bulb Flows"
            2 -> "Google Clock Wake-Up"
            else -> "Connection & Diagnostics"
        }
        outgoing.animate().alpha(0f).setDuration(120L).withEndAction {
            outgoing.visibility = View.GONE
            outgoing.alpha = 1f
            incoming.alpha = 0f
            incoming.visibility = View.VISIBLE
            incoming.animate().alpha(1f).setDuration(180L).start()
            scrollView.scrollTo(0, 0)
        }.start()
    }

    private fun buildHeader(): View {
        val row = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(2), 0, dp(2), dp(10))
        }
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }
        col.addView(TextView(this).apply {
            text = "Mi Ambient"
            textSize = 26f
            letterSpacing = -0.02f
            setTextColor(Color.parseColor(ArtPalette.TEXT_PRIMARY))
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        })
        headerSubtitle = TextView(this).apply {
            text = "Direct LAN · PC-Free"
            textSize = 12f
            setTextColor(Color.parseColor(ArtPalette.TEXT_MUTED))
        }
        col.addView(headerSubtitle)
        row.addView(col, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))

        connBadge = makeBadge("READY", "#202739", ArtPalette.TEXT_MUTED)
        connBadge.setOnClickListener {
            dock.setSelectedTab(3, animate = true)
            switchTab(3)
        }
        row.addView(connBadge)
        return row
    }

    // ==================== TAB 0: LIGHT ====================
    private fun buildLightTab(): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        // Hero luminous bulb orb
        heroOrb = BulbOrbView(this).apply {
            onOrbClick = {
                val target = !bulbOn
                bulbOn = target
                syncVisuals(animate = true)
                clearTileHighlights()
                sendBulb(if (target) "Turned ON" else "Turned OFF") { ip ->
                    bulbClient.stopFlow(ip)
                    bulbClient.setPower(ip, target)
                }
            }
        }
        col.addView(heroOrb, LinearLayout.LayoutParams(MATCH_PARENT, dp(216)))

        heroCaption = TextView(this).apply {
            gravity = Gravity.CENTER
            textSize = 13f
            letterSpacing = 0.04f
            setTextColor(Color.parseColor(ArtPalette.TEXT_SECONDARY))
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            setPadding(0, dp(2), 0, dp(12))
        }
        col.addView(heroCaption)

        // Power pill pair
        col.addView(pillRow(
            makePill("Turn ON", Color.parseColor("#183E2B"), Color.parseColor("#7CF0AA"), Color.parseColor("#22C55E")) {
                bulbOn = true
                syncVisuals(animate = true)
                sendBulb("Turned ON") { ip -> bulbClient.stopFlow(ip); bulbClient.setPower(ip, true) }
            },
            makePill("Turn OFF", Color.parseColor("#1A2030"), Color.parseColor(ArtPalette.TEXT_SECONDARY), Color.parseColor(ArtPalette.GLASS_STROKE)) {
                bulbOn = false
                syncVisuals(animate = true)
                clearTileHighlights()
                sendBulb("Turned OFF") { ip -> bulbClient.stopFlow(ip); bulbClient.setPower(ip, false) }
            },
        ).apply {
            setPadding(0, 0, 0, dp(14))
        })

        // Brightness & Colour Temp glass card
        val slidersCard = makeCard("INTENSITY & WHITE BALANCE", ArtPalette.ACCENT_CYAN)

        val briHeader = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(4), 0, dp(4), dp(2))
        }
        briHeader.addView(TextView(this).apply {
            text = "Brightness"
            textSize = 13f
            setTextColor(Color.parseColor(ArtPalette.TEXT_PRIMARY))
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        briValueText = TextView(this).apply {
            text = "$bulbBrightness%"
            textSize = 13f
            setTextColor(Color.parseColor(ArtPalette.ACCENT_CYAN))
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        }
        briHeader.addView(briValueText)
        slidersCard.addView(briHeader)

        briSlider = SpectrumSliderView(
            this, 1, 100, bulbBrightness,
            intArrayOf(Color.parseColor("#3B82F6"), Color.parseColor("#67E8F9"), Color.WHITE),
            fillOnlyActive = true,
        ).apply {
            thumbColorProvider = { pct ->
                ArtPalette.mixColors(Color.parseColor("#4C82F7"), Color.WHITE, pct / 100f)
            }
            onPreview = { valPct ->
                bulbBrightness = valPct
                bulbOn = true
                briValueText.text = "$valPct%"
                heroOrb.previewLive(currentDisplayColor(), valPct)
                heroCaption.text = formatHeroCaption()
            }
            onCommit = { valPct ->
                bulbBrightness = valPct
                bulbOn = true
                syncVisuals(animate = true)
                sendBulb("Brightness $valPct%") { ip ->
                    bulbClient.setBrightness(ip, valPct)
                }
            }
        }
        slidersCard.addView(briSlider, LinearLayout.LayoutParams(MATCH_PARENT, dp(40)).apply {
            bottomMargin = dp(10)
        })

        val ctHeader = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(4), 0, dp(4), dp(2))
        }
        ctHeader.addView(TextView(this).apply {
            text = "Colour Temperature"
            textSize = 13f
            setTextColor(Color.parseColor(ArtPalette.TEXT_PRIMARY))
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        }, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f))
        ctValueText = TextView(this).apply {
            text = "$bulbColorTemp K"
            textSize = 13f
            setTextColor(Color.parseColor(ArtPalette.ACCENT_AMBER))
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        }
        ctHeader.addView(ctValueText)
        slidersCard.addView(ctHeader)

        ctSlider = SpectrumSliderView(
            this, 1700, 6500, bulbColorTemp,
            intArrayOf(
                Color.parseColor("#FF7A26"),
                Color.parseColor("#FFC57A"),
                Color.parseColor("#FFF0D4"),
                Color.parseColor("#BCD9FF"),
            ),
            fillOnlyActive = false,
        ).apply {
            thumbColorProvider = { k -> ArtPalette.kelvinToColor(k) }
            onPreview = { k ->
                bulbColorTemp = k
                bulbIsRgbMode = false
                bulbOn = true
                ctValueText.text = "$k K"
                heroOrb.previewLive(ArtPalette.kelvinToColor(k), bulbBrightness)
                heroCaption.text = formatHeroCaption()
            }
            onCommit = { k ->
                bulbColorTemp = k
                bulbIsRgbMode = false
                bulbOn = true
                clearTileHighlights()
                syncVisuals(animate = true)
                sendBulb("White $k K") { ip ->
                    bulbClient.stopFlow(ip)
                    bulbClient.setPower(ip, true)
                    bulbClient.setColorTemp(ip, k)
                }
            }
        }
        slidersCard.addView(ctSlider, LinearLayout.LayoutParams(MATCH_PARENT, dp(40)))
        col.addView(slidersCard)

        // Interactive HSV Colour Wheel card
        val wheelCard = makeCard("SPECTRUM COLOUR WHEEL", ArtPalette.ACCENT_VIOLET)
        colorWheel = ColorWheelView(this).apply {
            setColor(bulbRgb)
            onColorPreview = { color ->
                bulbRgb = color
                bulbIsRgbMode = true
                bulbOn = true
                heroOrb.previewLive(color, bulbBrightness)
                heroCaption.text = formatHeroCaption()
            }
            onColorCommit = { color ->
                bulbRgb = color
                bulbIsRgbMode = true
                bulbOn = true
                clearTileHighlights()
                syncVisuals(animate = true)
                val r = Color.red(color)
                val g = Color.green(color)
                val b = Color.blue(color)
                sendBulb(String.format("Colour #%02X%02X%02X", r, g, b)) { ip ->
                    bulbClient.stopFlow(ip)
                    bulbClient.setPower(ip, true)
                    bulbClient.setRgb(ip, r, g, b)
                }
            }
        }
        wheelCard.addView(colorWheel, LinearLayout.LayoutParams(MATCH_PARENT, dp(224)).apply {
            bottomMargin = dp(10)
        })

        // 7 quick colour dots
        val dotColors = listOf("#FF3B30", "#FF9500", "#FFD60A", "#30D158", "#0A84FF", "#BF5AF2", "#FFFFFF")
        val dotRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setPadding(dp(2), dp(2), dp(2), dp(2))
        }
        dotColors.forEachIndexed { idx, hex ->
            val parsed = Color.parseColor(hex)
            val orb = MiniOrbView(this, parsed, parsed).apply {
                isClickable = true
                setOnClickListener {
                    performHapticFeedback(android.view.HapticFeedbackConstants.CLOCK_TICK)
                    animate().scaleX(0.82f).scaleY(0.82f).setDuration(80L).withEndAction {
                        animate().scaleX(1f).scaleY(1f).setDuration(140L).start()
                    }.start()
                    bulbRgb = parsed
                    bulbIsRgbMode = true
                    bulbOn = true
                    colorWheel.setColor(parsed)
                    clearTileHighlights()
                    syncVisuals(animate = true)
                    sendBulb("Colour $hex") { ip ->
                        bulbClient.stopFlow(ip)
                        bulbClient.setPower(ip, true)
                        bulbClient.setRgb(ip, Color.red(parsed), Color.green(parsed), Color.blue(parsed))
                    }
                }
            }
            val lp = LinearLayout.LayoutParams(0, dp(38), 1f).apply {
                if (idx > 0) leftMargin = dp(4)
            }
            dotRow.addView(orb, lp)
        }
        wheelCard.addView(dotRow)
        col.addView(wheelCard)

        return col
    }

    // ==================== TAB 1: SCENES ====================
    private fun buildScenesTab(): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        val presetsCard = makeCard("LIGHTING PRESETS", ArtPalette.ACCENT_VIOLET)
        BulbPresets.PRESETS.chunked(2).forEach { pair ->
            val tiles = pair.map { preset ->
                val c = if (preset.isRgb) {
                    Color.rgb(preset.r, preset.g, preset.b)
                } else {
                    ArtPalette.kelvinToColor(preset.colorTemp)
                }
                val sub = if (preset.isRgb) {
                    String.format("#%02X%02X%02X · %d%%", preset.r, preset.g, preset.b, preset.brightness)
                } else {
                    "${preset.colorTemp} K · ${preset.brightness}%"
                }
                val tile = SceneTileView(this, preset.name, sub, c, c) {
                    bulbOn = true
                    bulbBrightness = preset.brightness
                    if (preset.isRgb) {
                        bulbIsRgbMode = true
                        bulbRgb = c
                        colorWheel.setColor(c)
                    } else {
                        bulbIsRgbMode = false
                        bulbColorTemp = preset.colorTemp
                        ctSlider.setValue(preset.colorTemp)
                        ctValueText.text = "${preset.colorTemp} K"
                    }
                    briSlider.setValue(preset.brightness)
                    briValueText.text = "${preset.brightness}%"
                    clearTileHighlights()
                    presetTiles[preset.name]?.setHighlighted(true)
                    syncVisuals(animate = true)
                    sendBulb("Preset: ${preset.name}") { ip ->
                        bulbClient.stopFlow(ip)
                        bulbClient.setPower(ip, true)
                        bulbClient.setBrightness(ip, preset.brightness)
                        if (preset.isRgb) {
                            bulbClient.setRgb(ip, preset.r, preset.g, preset.b)
                        } else {
                            bulbClient.setColorTemp(ip, preset.colorTemp)
                        }
                    }
                }
                presetTiles[preset.name] = tile
                tile
            }
            presetsCard.addView(tileRow(tiles))
        }
        col.addView(presetsCard)

        val fxCard = makeCard("ON-BULB FLOW EFFECTS", ArtPalette.ACCENT_CYAN)
        val fxPalette = mapOf(
            "Breathing" to Pair("#64AFFF", "#2563EB"),
            "Candlelight" to Pair("#FFB347", "#FF6E1A"),
            "Rainbow" to Pair("#FF4D8D", "#38BDF8"),
            "Sunset Fade" to Pair("#FF8A4C", "#9333EA"),
            "Ocean Pulse" to Pair("#06B6D4", "#1D4ED8"),
            "Slow Alert" to Pair("#FF3B30", "#FFA500"),
        )
        val fxSubs = mapOf(
            "Breathing" to "Calm blue wave",
            "Candlelight" to "Warm flicker",
            "Rainbow" to "Full spectrum",
            "Sunset Fade" to "Golden twilight",
            "Ocean Pulse" to "Deep sea drift",
            "Slow Alert" to "Pulse ≤ 2/sec",
        )
        BulbPresets.EFFECTS.chunked(2).forEach { pair ->
            val tiles = pair.map { effect ->
                val colors = fxPalette[effect.name] ?: Pair("#4C82F7", "#A78BFA")
                val c1 = Color.parseColor(colors.first)
                val c2 = Color.parseColor(colors.second)
                val tile = SceneTileView(this, effect.name, fxSubs[effect.name] ?: "On-bulb flow", c1, c2) {
                    bulbOn = true
                    bulbIsRgbMode = true
                    bulbRgb = c1
                    clearTileHighlights()
                    effectTiles[effect.name]?.setHighlighted(true)
                    syncVisuals(animate = true)
                    sendBulb("Effect: ${effect.name}") { ip ->
                        bulbClient.startFlow(ip, 0, effect.flowExpression)
                    }
                }
                effectTiles[effect.name] = tile
                tile
            }
            fxCard.addView(tileRow(tiles))
        }

        fxCard.addView(makePill("Stop Effect", Color.parseColor("#3D1B22"), Color.parseColor("#FCA5A5"), Color.parseColor("#7F1D2D")) {
            clearTileHighlights()
            sendBulb("Effect stopped") { ip -> bulbClient.stopFlow(ip) }
        }.apply {
            layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply { topMargin = dp(8) }
        })
        col.addView(fxCard)

        return col
    }

    // ==================== TAB 2: ALARM ====================
    private fun buildAlarmTab(): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        // Listener status card
        val statusCard = makeCard("GOOGLE CLOCK SYNC", ArtPalette.ACCENT_GREEN)
        val statusRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
        }
        accessBadge = makeBadge("CHECKING", "#202739", ArtPalette.TEXT_MUTED)
        statusRow.addView(accessBadge)
        statusRow.addView(View(this), LinearLayout.LayoutParams(0, 1, 1f))
        statusRow.addView(makePill(
            "Grant Access",
            Color.parseColor("#1D2538"),
            Color.parseColor(ArtPalette.TEXT_PRIMARY),
            Color.parseColor(ArtPalette.GLASS_STROKE),
        ) {
            startActivity(Intent(Settings.ACTION_NOTIFICATION_LISTENER_SETTINGS))
        }.apply {
            textSize = 12f
            setPadding(dp(14), dp(8), dp(14), dp(8))
        })
        statusCard.addView(statusRow)
        statusCard.addView(TextView(this).apply {
            text = "Triggers directly over Wi-Fi when Google Clock rings — stops on Snooze or Dismiss, even with your PC turned off."
            textSize = 12f
            setTextColor(Color.parseColor(ArtPalette.TEXT_MUTED))
            setPadding(dp(2), dp(10), dp(2), 0)
        })
        col.addView(statusCard)

        // Alarm styles card
        val styleCard = makeCard("WAKE-UP STYLE · BRIGHT 100% PEAK", ArtPalette.ACCENT_AMBER)
        val styleMeta = mapOf(
            "white_flash" to Triple("#FFFFFF", "#B8D9FF", "5000 K · bright flash"),
            "red_alert" to Triple("#FF3B30", "#991B1B", "Vivid red flash"),
            "sunrise" to Triple("#FFB454", "#FF6E1A", "No flash · 1700→5500 K"),
            "warm_pulse" to Triple("#FFD28A", "#F59E0B", "Soft breathing ramp"),
            "rainbow" to Triple("#FF4D8D", "#38BDF8", "Colour flash ≤ 2/sec"),
        )
        BulbAlarmRunner.AlarmStyle.entries.chunked(2).forEach { pair ->
            val tiles = pair.map { style ->
                val meta = styleMeta[style.id] ?: Triple("#FFFFFF", "#4C82F7", "100% peak")
                val tile = SceneTileView(
                    this,
                    style.label,
                    meta.third,
                    Color.parseColor(meta.first),
                    Color.parseColor(meta.second),
                ) {
                    AppPrefs.saveAlarmStyle(this, style.id)
                    refreshAlarmStyleTiles()
                    Toast.makeText(this, "Alarm style: ${style.label}", Toast.LENGTH_SHORT).show()
                }
                alarmStyleTiles[style.id] = tile
                tile
            }
            styleCard.addView(tileRow(tiles))
        }

        styleCard.addView(pillRow(
            makePill("Test Alarm", Color.parseColor(ArtPalette.ACCENT_BLUE), Color.WHITE, Color.parseColor("#7AA7FF")) {
                saveBulbIp()
                bulbOn = true
                bulbIsRgbMode = false
                bulbColorTemp = 5000
                bulbBrightness = 100
                syncVisuals(animate = true)
                BulbAlarmRunner.start(this, "manual test")
            },
            makePill("Stop Alarm", Color.parseColor("#471A21"), Color.parseColor("#FCA5A5"), Color.parseColor("#8E2B37")) {
                BulbAlarmRunner.stop(this, settleWarmWhite = true)
            },
        ).apply {
            setPadding(0, dp(10), 0, 0)
        })
        col.addView(styleCard)

        // Last event card
        val eventCard = makeCard("RECENT ACTIVITY", ArtPalette.TEXT_MUTED)
        lastEventText = TextView(this).apply {
            textSize = 13f
            setTextColor(Color.parseColor(ArtPalette.TEXT_SECONDARY))
        }
        eventCard.addView(lastEventText)
        col.addView(eventCard)

        return col
    }

    // ==================== TAB 3: SETUP ====================
    private fun buildSetupTab(): View {
        val col = LinearLayout(this).apply { orientation = LinearLayout.VERTICAL }

        val connCard = makeCard("DIRECT BULB CONNECTION", ArtPalette.ACCENT_GREEN)
        connCard.addView(TextView(this).apply {
            text = "Mi Bulb Local IPv4 (Yeelight LAN TCP 55443)"
            textSize = 12f
            setTextColor(Color.parseColor(ArtPalette.TEXT_MUTED))
            setPadding(dp(2), 0, dp(2), dp(6))
        })

        bulbIpInput = EditText(this).apply {
            hint = "e.g. 192.168.0.55"
            setTextColor(Color.parseColor(ArtPalette.TEXT_PRIMARY))
            setHintTextColor(Color.parseColor("#5B6780"))
            background = ArtPalette.glassCard(context, radiusDp = 14f, strokeHex = ArtPalette.GLASS_STROKE)
            setPadding(dp(14), dp(12), dp(14), dp(12))
            inputType = InputType.TYPE_CLASS_TEXT or InputType.TYPE_TEXT_VARIATION_URI
            setText(AppPrefs.getBulbIp(this@MainActivity))
        }
        connCard.addView(bulbIpInput, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply {
            bottomMargin = dp(10)
        })

        connCard.addView(pillRow(
            makePill("Save IP", Color.parseColor("#1D2538"), Color.parseColor(ArtPalette.TEXT_PRIMARY), Color.parseColor(ArtPalette.GLASS_STROKE)) {
                saveBulbIp()
                Toast.makeText(this, "Bulb IP saved", Toast.LENGTH_SHORT).show()
            },
            makePill("Test & Sync", Color.parseColor(ArtPalette.ACCENT_BLUE), Color.WHITE, Color.parseColor("#7AA7FF")) {
                testBulbConnection()
            },
        ))

        setupStatusText = TextView(this).apply {
            text = "Enter your bulb IP and tap Test & Sync."
            textSize = 12.5f
            setTextColor(Color.parseColor(ArtPalette.TEXT_MUTED))
            setPadding(dp(2), dp(10), dp(2), 0)
        }
        connCard.addView(setupStatusText)
        col.addView(connCard)

        // Overnight tip card (concise, useful)
        val tipCard = makeCard("RELIABILITY TIP", ArtPalette.ACCENT_AMBER)
        tipCard.addView(TextView(this).apply {
            text = "For overnight Google Clock alarms, set Settings → Apps → Mi Ambient Alarm → App battery usage → Unrestricted and leave Wi-Fi on."
            textSize = 12.5f
            setTextColor(Color.parseColor(ArtPalette.TEXT_SECONDARY))
            setLineSpacing(dp(3).toFloat(), 1f)
        })
        col.addView(tipCard)

        // Collapsible debug log
        debugToggleBtn = makePill("Show Debug Log", Color.parseColor("#141926"), Color.parseColor(ArtPalette.TEXT_MUTED), Color.parseColor(ArtPalette.GLASS_STROKE)) {
            val show = debugCard.visibility != View.VISIBLE
            debugCard.visibility = if (show) View.VISIBLE else View.GONE
            debugToggleBtn.text = if (show) "Hide Debug Log" else "Show Debug Log"
        }
        col.addView(debugToggleBtn, LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply {
            bottomMargin = dp(10)
        })

        debugCard = makeCard("GOOGLE CLOCK DEBUG LOG", ArtPalette.TEXT_MUTED).apply {
            visibility = View.GONE
        }
        debugCard.addView(pillRow(
            makePill("Copy Log", Color.parseColor("#1D2538"), Color.parseColor(ArtPalette.TEXT_PRIMARY), Color.parseColor(ArtPalette.GLASS_STROKE)) { copyDebugLog() },
            makePill("Clear Log", Color.parseColor("#1D2538"), Color.parseColor(ArtPalette.TEXT_PRIMARY), Color.parseColor(ArtPalette.GLASS_STROKE)) {
                AppPrefs.clearDebugLog(this@MainActivity)
            },
        ))
        debugLogText = TextView(this).apply {
            textSize = 10.5f
            typeface = Typeface.MONOSPACE
            setTextColor(Color.parseColor(ArtPalette.TEXT_MUTED))
            setTextIsSelectable(true)
            setPadding(dp(4), dp(10), dp(4), dp(2))
        }
        debugCard.addView(debugLogText)
        col.addView(debugCard)

        return col
    }

    // ==================== STATE & NETWORK ====================
    private fun currentDisplayColor(): Int =
        if (bulbIsRgbMode) bulbRgb else ArtPalette.kelvinToColor(bulbColorTemp)

    private fun formatHeroCaption(): String {
        if (!bulbOn) return "Bulb is off · tap orb to turn on"
        return if (bulbIsRgbMode) {
            String.format(
                "%d%% · #%02X%02X%02X",
                bulbBrightness, Color.red(bulbRgb), Color.green(bulbRgb), Color.blue(bulbRgb),
            )
        } else {
            "$bulbBrightness% · $bulbColorTemp K"
        }
    }

    private fun syncVisuals(animate: Boolean) {
        val c = currentDisplayColor()
        if (animate) {
            heroOrb.updateState(c, bulbOn, bulbBrightness)
        } else {
            heroOrb.previewLive(c, bulbBrightness)
            if (!bulbOn) heroOrb.updateState(c, false, bulbBrightness)
        }
        backdrop.setAura(c, bulbOn, bulbBrightness)
        heroCaption.text = formatHeroCaption()
        briValueText.text = "$bulbBrightness%"
        ctValueText.text = "$bulbColorTemp K"
    }

    private fun clearTileHighlights() {
        presetTiles.values.forEach { it.setHighlighted(false) }
        effectTiles.values.forEach { it.setHighlighted(false) }
    }

    private fun refreshAlarmStyleTiles() {
        val selected = AppPrefs.getAlarmStyle(this)
        alarmStyleTiles.forEach { (id, tile) ->
            tile.setHighlighted(id == selected)
        }
    }

    private fun saveBulbIp(): String {
        val ip = bulbIpInput.text.toString().trim()
        AppPrefs.saveBulbIp(this, ip)
        return ip
    }

    private fun syncFromRealBulbIfConfigured() {
        val ip = AppPrefs.getBulbIp(this)
        if (ip.isEmpty()) return
        setBadge(connBadge, "SYNCING", "#2A2417", ArtPalette.ACCENT_AMBER)
        Thread {
            val snap = bulbClient.readState(ip)
            runOnUiThread {
                if (snap != null) {
                    applySnapshot(snap, ip)
                } else {
                    setBadge(connBadge, "OFFLINE", "#381A20", ArtPalette.ACCENT_RED)
                }
            }
        }.start()
    }

    private fun testBulbConnection() {
        val ip = saveBulbIp()
        if (ip.isEmpty()) {
            setupStatusText.text = "Please enter your bulb IP first."
            return
        }
        setupStatusText.text = "Connecting to $ip:55443 ..."
        setBadge(connBadge, "SYNCING", "#2A2417", ArtPalette.ACCENT_AMBER)
        Thread {
            val snap = bulbClient.readState(ip)
            runOnUiThread {
                if (snap != null) {
                    applySnapshot(snap, ip)
                    setupStatusText.text = "Online · $ip:55443 (${if (snap.powerOn) "ON" else "OFF"}, ${snap.brightness}%)"
                    AppPrefs.setLastEvent(this, "Bulb online ($ip)")
                } else {
                    val res = bulbClient.testConnection(ip)
                    setupStatusText.text = "Error: ${res.message}"
                    setBadge(connBadge, "OFFLINE", "#381A20", ArtPalette.ACCENT_RED)
                    AppPrefs.setLastEvent(this, "Bulb check failed: ${res.message}")
                }
            }
        }.start()
    }

    private fun applySnapshot(snap: BulbSnapshot, ip: String) {
        bulbOn = snap.powerOn
        bulbBrightness = snap.brightness
        bulbColorTemp = snap.colorTemp
        bulbRgb = snap.rgb
        bulbIsRgbMode = (snap.colorMode == 1)
        briSlider.setValue(snap.brightness)
        ctSlider.setValue(snap.colorTemp)
        colorWheel.setColor(snap.rgb)
        syncVisuals(animate = true)
        setBadge(connBadge, "ONLINE", "#143524", ArtPalette.ACCENT_GREEN)
        setupStatusText.text = "Online · $ip:55443"
    }

    private fun sendBulb(label: String, action: (String) -> BulbResult) {
        val ip = AppPrefs.getBulbIp(this)
        if (ip.isEmpty()) {
            Toast.makeText(this, "Enter your bulb IP in Setup first", Toast.LENGTH_SHORT).show()
            dock.setSelectedTab(3, animate = true)
            switchTab(3)
            return
        }
        Thread {
            val res = action(ip)
            runOnUiThread {
                if (res.ok) {
                    setupStatusText.text = "Sent: $label"
                    setBadge(connBadge, "ONLINE", "#143524", ArtPalette.ACCENT_GREEN)
                } else {
                    setupStatusText.text = "Error ($label): ${res.message}"
                    setBadge(connBadge, "OFFLINE", "#381A20", ArtPalette.ACCENT_RED)
                }
            }
        }.start()
    }

    private fun copyDebugLog() {
        val log = AppPrefs.getDebugLog(this)
        if (log.isEmpty()) {
            Toast.makeText(this, "Debug log is empty", Toast.LENGTH_SHORT).show()
            return
        }
        val cm = getSystemService(Context.CLIPBOARD_SERVICE) as ClipboardManager
        cm.setPrimaryClip(ClipData.newPlainText("Clock Debug Log", log))
        Toast.makeText(this, "Debug log copied", Toast.LENGTH_SHORT).show()
    }

    private fun refreshStatusAndLog() {
        val granted = isNotificationAccessGranted()
        if (granted) {
            setBadge(accessBadge, "ACCESS GRANTED", "#143524", ArtPalette.ACCENT_GREEN)
        } else {
            setBadge(accessBadge, "ACCESS NEEDED", "#381A20", ArtPalette.ACCENT_RED)
        }
        lastEventText.text = AppPrefs.getLastEvent(this)
        val log = AppPrefs.getDebugLog(this)
        debugLogText.text = if (log.isEmpty()) "(No Google Clock notifications logged yet)" else log
    }

    private fun isNotificationAccessGranted(): Boolean {
        val flat = Settings.Secure.getString(contentResolver, "enabled_notification_listeners") ?: return false
        val target = ComponentName(this, ClockNotificationListenerService::class.java).flattenToString()
        return flat.split(":").any { it.equals(target, ignoreCase = true) }
    }

    // ==================== UI BUILDER HELPERS ====================
    private fun makeCard(title: String, accentHex: String): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.VERTICAL
        background = ArtPalette.glassCard(context, radiusDp = 22f)
        setPadding(dp(16), dp(16), dp(16), dp(16))
        layoutParams = LinearLayout.LayoutParams(MATCH_PARENT, WRAP_CONTENT).apply {
            bottomMargin = dp(14)
        }
        addView(TextView(this@MainActivity).apply {
            text = title
            textSize = 10.5f
            letterSpacing = 0.12f
            setTextColor(Color.parseColor(accentHex))
            typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
            setPadding(dp(2), 0, dp(2), dp(12))
        })
    }

    private fun makeBadge(text: String, bgHex: String, textHex: String): TextView = TextView(this).apply {
        this.text = text
        textSize = 10f
        letterSpacing = 0.08f
        typeface = Typeface.create("sans-serif-medium", Typeface.BOLD)
        setTextColor(Color.parseColor(textHex))
        background = ArtPalette.ripplePill(context, Color.parseColor(bgHex), radiusDp = 20f, strokeColor = ArtPalette.withAlpha(Color.parseColor(textHex), 0.35f))
        setPadding(dp(11), dp(5), dp(11), dp(5))
    }

    private fun setBadge(badge: TextView, text: String, bgHex: String, textHex: String) {
        badge.text = text
        badge.setTextColor(Color.parseColor(textHex))
        badge.background = ArtPalette.ripplePill(this, Color.parseColor(bgHex), radiusDp = 20f, strokeColor = ArtPalette.withAlpha(Color.parseColor(textHex), 0.35f))
    }

    private fun makePill(
        text: String,
        fillColor: Int,
        textColor: Int,
        strokeColor: Int,
        onClick: () -> Unit,
    ): Button = Button(this).apply {
        this.text = text
        textSize = 13.5f
        isAllCaps = false
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
        setTextColor(textColor)
        background = ArtPalette.ripplePill(context, fillColor, radiusDp = 16f, strokeColor = strokeColor)
        setPadding(dp(16), dp(11), dp(16), dp(11))
        stateListAnimator = null
        setOnClickListener { onClick() }
    }

    private fun pillRow(a: Button, b: Button): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        addView(a, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { rightMargin = dp(5) })
        addView(b, LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply { leftMargin = dp(5) })
    }

    private fun tileRow(tiles: List<SceneTileView>): LinearLayout = LinearLayout(this).apply {
        orientation = LinearLayout.HORIZONTAL
        setPadding(0, 0, 0, dp(8))
        tiles.forEachIndexed { idx, tile ->
            val lp = LinearLayout.LayoutParams(0, WRAP_CONTENT, 1f).apply {
                if (idx == 0 && tiles.size > 1) rightMargin = dp(4)
                if (idx > 0) leftMargin = dp(4)
            }
            addView(tile, lp)
        }
        if (tiles.size == 1) {
            addView(View(this@MainActivity), LinearLayout.LayoutParams(0, 1, 1f).apply { leftMargin = dp(4) })
        }
    }

    private fun dp(value: Int): Int = ArtPalette.dp(this, value.toFloat())
}
