package com.miambient.companion

import android.animation.ArgbEvaluator
import android.animation.ValueAnimator
import android.content.Context
import android.content.res.ColorStateList
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.RadialGradient
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.SweepGradient
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.view.animation.AccelerateDecelerateInterpolator
import android.widget.LinearLayout
import android.widget.TextView
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.hypot
import kotlin.math.min
import kotlin.math.sin

/**
 * Handcrafted "Obsidian Aurora" visual system & custom Canvas views.
 * Zero external libraries — pure Android SDK (API 26+).
 */
object ArtPalette {
    const val BG_VOID = "#07090F"
    const val BG_DEEP = "#0C101A"
    const val GLASS_CARD = "#CC121724"
    const val GLASS_SUBTLE = "#99171E2E"
    const val GLASS_STROKE = "#2D3852"
    const val GLASS_DOCK = "#E8111622"
    const val TEXT_PRIMARY = "#F4F7FC"
    const val TEXT_SECONDARY = "#B4C0D6"
    const val TEXT_MUTED = "#7B879E"
    const val ACCENT_BLUE = "#4C82F7"
    const val ACCENT_CYAN = "#38BDF8"
    const val ACCENT_GREEN = "#22C55E"
    const val ACCENT_AMBER = "#F59E0B"
    const val ACCENT_RED = "#EF4444"
    const val ACCENT_VIOLET = "#A78BFA"

    fun dp(ctx: Context, value: Float): Int =
        (value * ctx.resources.displayMetrics.density).toInt()

    fun dpf(ctx: Context, value: Float): Float =
        value * ctx.resources.displayMetrics.density

    fun withAlpha(color: Int, alpha01: Float): Int {
        val a = (alpha01.coerceIn(0f, 1f) * 255f).toInt()
        return Color.argb(a, Color.red(color), Color.green(color), Color.blue(color))
    }

    fun mixColors(c1: Int, c2: Int, t: Float): Int {
        val k = t.coerceIn(0f, 1f)
        val r = (Color.red(c1) + (Color.red(c2) - Color.red(c1)) * k).toInt()
        val g = (Color.green(c1) + (Color.green(c2) - Color.green(c1)) * k).toInt()
        val b = (Color.blue(c1) + (Color.blue(c2) - Color.blue(c1)) * k).toInt()
        return Color.rgb(r, g, b)
    }

    /** Approximate perceptual colour for 1700 K (candle ember) .. 6500 K (crisp daylight). */
    fun kelvinToColor(kelvin: Int): Int {
        val k = kelvin.coerceIn(1700, 6500)
        return when {
            k <= 2700 -> mixColors(Color.parseColor("#FF7A26"), Color.parseColor("#FFC57A"), (k - 1700) / 1000f)
            k <= 4000 -> mixColors(Color.parseColor("#FFC57A"), Color.parseColor("#FFF0D4"), (k - 2700) / 1300f)
            k <= 5500 -> mixColors(Color.parseColor("#FFF0D4"), Color.parseColor("#EEF4FF"), (k - 4000) / 1500f)
            else -> mixColors(Color.parseColor("#EEF4FF"), Color.parseColor("#BCD9FF"), (k - 5500) / 1000f)
        }
    }

    fun glassCard(ctx: Context, radiusDp: Float = 22f, strokeHex: String = GLASS_STROKE): GradientDrawable {
        val colors = intArrayOf(Color.parseColor("#D4141A29"), Color.parseColor("#CC0F1420"))
        return GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, colors).apply {
            cornerRadius = dpf(ctx, radiusDp)
            setStroke(dp(ctx, 1f).coerceAtLeast(1), Color.parseColor(strokeHex))
        }
    }

    fun ripplePill(
        ctx: Context,
        fillColor: Int,
        radiusDp: Float = 16f,
        strokeColor: Int? = null,
        strokeWidthDp: Float = 1f,
        rippleColor: Int = Color.parseColor("#33FFFFFF"),
    ): RippleDrawable {
        val bg = GradientDrawable().apply {
            cornerRadius = dpf(ctx, radiusDp)
            setColor(fillColor)
            if (strokeColor != null) {
                setStroke(dp(ctx, strokeWidthDp).coerceAtLeast(1), strokeColor)
            }
        }
        val mask = GradientDrawable().apply {
            cornerRadius = dpf(ctx, radiusDp)
            setColor(Color.WHITE)
        }
        return RippleDrawable(ColorStateList.valueOf(rippleColor), bg, mask)
    }

    fun rippleCard(
        ctx: Context,
        fillTop: Int,
        fillBottom: Int,
        strokeColor: Int,
        radiusDp: Float = 18f,
        strokeWidthDp: Float = 1f,
        rippleColor: Int = Color.parseColor("#2AFFFFFF"),
    ): RippleDrawable {
        val bg = GradientDrawable(GradientDrawable.Orientation.TOP_BOTTOM, intArrayOf(fillTop, fillBottom)).apply {
            cornerRadius = dpf(ctx, radiusDp)
            setStroke(dp(ctx, strokeWidthDp).coerceAtLeast(1), strokeColor)
        }
        val mask = GradientDrawable().apply {
            cornerRadius = dpf(ctx, radiusDp)
            setColor(Color.WHITE)
        }
        return RippleDrawable(ColorStateList.valueOf(rippleColor), bg, mask)
    }
}

/**
 * Full-bleed dark obsidian backdrop with a soft atmospheric aurora radiating behind the top area.
 * Smoothly shifts hue to echo your bulb's current colour.
 */
class AmbientBackdropView(context: Context) : View(context) {
    private var currentGlowColor: Int = Color.parseColor("#3B82F6")
    private var currentIntensity: Float = 0.28f
    private var glowAnimator: ValueAnimator? = null
    private val bgPaint = Paint()
    private val auroraPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val bottomTintPaint = Paint(Paint.ANTI_ALIAS_FLAG)

    fun setAura(targetColor: Int, poweredOn: Boolean, brightnessPct: Int) {
        val targetIntensity = if (poweredOn) {
            0.16f + 0.30f * (brightnessPct.coerceIn(1, 100) / 100f)
        } else {
            0.06f
        }
        val startColor = currentGlowColor
        val startInt = currentIntensity
        val evaluator = ArgbEvaluator()
        glowAnimator?.cancel()
        glowAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 520L
            interpolator = AccelerateDecelerateInterpolator()
            addUpdateListener { anim ->
                val f = anim.animatedValue as Float
                currentGlowColor = evaluator.evaluate(f, startColor, targetColor) as Int
                currentIntensity = startInt + (targetIntensity - startInt) * f
                invalidate()
            }
            start()
        }
    }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        bgPaint.shader = LinearGradient(
            0f, 0f, 0f, h,
            intArrayOf(Color.parseColor("#0A0D16"), Color.parseColor("#07090F"), Color.parseColor("#06070C")),
            floatArrayOf(0f, 0.55f, 1f),
            Shader.TileMode.CLAMP,
        )
        canvas.drawRect(0f, 0f, w, h, bgPaint)

        // Primary upper atmospheric halo echoing bulb colour
        val cx = w * 0.5f
        val cy = h * 0.19f
        val radius = maxOf(w, h) * 0.62f
        auroraPaint.shader = RadialGradient(
            cx, cy, radius,
            intArrayOf(
                ArtPalette.withAlpha(currentGlowColor, currentIntensity),
                ArtPalette.withAlpha(currentGlowColor, currentIntensity * 0.34f),
                Color.TRANSPARENT,
            ),
            floatArrayOf(0f, 0.42f, 1f),
            Shader.TileMode.CLAMP,
        )
        canvas.drawCircle(cx, cy, radius, auroraPaint)

        // Subtle cool depth glow near bottom corners
        val bx = w * 0.85f
        val by = h * 0.92f
        val br = w * 0.68f
        bottomTintPaint.shader = RadialGradient(
            bx, by, br,
            intArrayOf(
                ArtPalette.withAlpha(Color.parseColor("#3B82F6"), 0.08f),
                Color.TRANSPARENT,
            ),
            null,
            Shader.TileMode.CLAMP,
        )
        canvas.drawCircle(bx, by, br, bottomTintPaint)
    }

    override fun onDetachedFromWindow() {
        glowAnimator?.cancel()
        super.onDetachedFromWindow()
    }
}

/**
 * Centerpiece interactive luminous bulb orb.
 * - Concentric radial glow layers respond smoothly to colour & brightness.
 * - Crisp circular arc rim displays live brightness percentage.
 * - Tap anywhere to toggle Power ON/OFF with tactile bounce + haptic tick.
 */
class BulbOrbView(context: Context) : View(context) {
    private var glowColor: Int = ArtPalette.kelvinToColor(4000)
    private var poweredOn: Boolean = true
    private var brightness: Int = 80
    private var breathFactor: Float = 1f
    private var sweepDisplay: Float = 80f

    private var colorAnim: ValueAnimator? = null
    private var breathAnim: ValueAnimator? = null
    private var arcAnim: ValueAnimator? = null

    private val paint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val ringTrackPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val ringFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
    }
    private val glyphPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val arcRect = RectF()
    private val bulbPath = Path()

    var onOrbClick: (() -> Unit)? = null

    init {
        isClickable = true
        isFocusable = true
        contentDescription = "Toggle bulb power"
        startBreathing()
    }

    fun updateState(targetColor: Int, isOn: Boolean, brightnessPct: Int) {
        val clampedBri = brightnessPct.coerceIn(1, 100)
        val startColor = glowColor
        val evaluator = ArgbEvaluator()
        colorAnim?.cancel()
        colorAnim = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 380L
            interpolator = AccelerateDecelerateInterpolator()
            addUpdateListener { anim ->
                val f = anim.animatedValue as Float
                glowColor = evaluator.evaluate(f, startColor, targetColor) as Int
                invalidate()
            }
            start()
        }

        val startArc = sweepDisplay
        val endArc = if (isOn) clampedBri.toFloat() else 0f
        arcAnim?.cancel()
        arcAnim = ValueAnimator.ofFloat(startArc, endArc).apply {
            duration = 320L
            interpolator = AccelerateDecelerateInterpolator()
            addUpdateListener { anim ->
                sweepDisplay = anim.animatedValue as Float
                invalidate()
            }
            start()
        }

        poweredOn = isOn
        brightness = clampedBri
        if (isOn) startBreathing() else stopBreathing()
        invalidate()
    }

    fun previewLive(color: Int, brightnessPct: Int) {
        glowColor = color
        poweredOn = true
        brightness = brightnessPct.coerceIn(1, 100)
        sweepDisplay = brightness.toFloat()
        invalidate()
    }

    private fun startBreathing() {
        if (breathAnim?.isRunning == true) return
        breathAnim = ValueAnimator.ofFloat(0.95f, 1.05f).apply {
            duration = 3400L
            repeatCount = ValueAnimator.INFINITE
            repeatMode = ValueAnimator.REVERSE
            interpolator = AccelerateDecelerateInterpolator()
            addUpdateListener { anim ->
                breathFactor = anim.animatedValue as Float
                invalidate()
            }
            start()
        }
    }

    private fun stopBreathing() {
        breathAnim?.cancel()
        breathAnim = null
        breathFactor = 1f
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.action) {
            MotionEvent.ACTION_DOWN -> {
                animate().scaleX(0.93f).scaleY(0.93f).setDuration(90L).start()
                return true
            }
            MotionEvent.ACTION_UP -> {
                animate().scaleX(1f).scaleY(1f).setDuration(180L).start()
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                performClick()
                return true
            }
            MotionEvent.ACTION_CANCEL -> {
                animate().scaleX(1f).scaleY(1f).setDuration(140L).start()
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    override fun performClick(): Boolean {
        super.performClick()
        onOrbClick?.invoke()
        return true
    }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val cx = w * 0.5f
        val cy = h * 0.5f
        val baseR = min(w, h) * 0.44f
        val briFactor = if (poweredOn) (0.35f + 0.65f * (brightness / 100f)) else 0f

        // Outer ambient feathered halo
        if (poweredOn) {
            val haloR = baseR * 1.12f * breathFactor
            paint.shader = RadialGradient(
                cx, cy, haloR,
                intArrayOf(
                    ArtPalette.withAlpha(glowColor, 0.48f * briFactor),
                    ArtPalette.withAlpha(glowColor, 0.16f * briFactor),
                    Color.TRANSPARENT,
                ),
                floatArrayOf(0f, 0.55f, 1f),
                Shader.TileMode.CLAMP,
            )
            canvas.drawCircle(cx, cy, haloR, paint)
        }

        // Precision brightness arc gauge around orb
        val ringR = baseR * 0.78f
        val strokeW = ArtPalette.dpf(context, 4.5f)
        arcRect.set(cx - ringR, cy - ringR, cx + ringR, cy + ringR)
        ringTrackPaint.strokeWidth = strokeW
        ringTrackPaint.color = Color.parseColor("#243047")
        canvas.drawCircle(cx, cy, ringR, ringTrackPaint)

        if (sweepDisplay > 0.5f) {
            ringFillPaint.strokeWidth = strokeW
            ringFillPaint.shader = null
            ringFillPaint.color = ArtPalette.mixColors(glowColor, Color.WHITE, 0.25f)
            canvas.drawArc(arcRect, -90f, 3.6f * sweepDisplay, false, ringFillPaint)
        }

        // Glass core sphere
        val coreR = baseR * 0.62f * (if (poweredOn) (0.97f + (breathFactor - 0.95f) * 0.6f) else 0.95f)
        if (poweredOn) {
            paint.shader = RadialGradient(
                cx - coreR * 0.22f, cy - coreR * 0.28f, coreR * 1.18f,
                intArrayOf(
                    ArtPalette.mixColors(glowColor, Color.WHITE, 0.68f),
                    glowColor,
                    ArtPalette.mixColors(glowColor, Color.parseColor("#0D1220"), 0.55f),
                ),
                floatArrayOf(0f, 0.48f, 1f),
                Shader.TileMode.CLAMP,
            )
        } else {
            paint.shader = RadialGradient(
                cx - coreR * 0.2f, cy - coreR * 0.24f, coreR * 1.15f,
                intArrayOf(
                    Color.parseColor("#263044"),
                    Color.parseColor("#161B29"),
                    Color.parseColor("#0C0F18"),
                ),
                floatArrayOf(0f, 0.55f, 1f),
                Shader.TileMode.CLAMP,
            )
        }
        canvas.drawCircle(cx, cy, coreR, paint)

        // Subtle glass rim outline
        ringTrackPaint.strokeWidth = ArtPalette.dpf(context, 1.2f)
        ringTrackPaint.color = if (poweredOn) {
            ArtPalette.withAlpha(Color.WHITE, 0.35f)
        } else {
            Color.parseColor("#33415C")
        }
        canvas.drawCircle(cx, cy, coreR, ringTrackPaint)

        // Specular crescent sheen
        paint.shader = RadialGradient(
            cx - coreR * 0.28f, cy - coreR * 0.38f, coreR * 0.42f,
            intArrayOf(
                ArtPalette.withAlpha(Color.WHITE, if (poweredOn) 0.42f else 0.10f),
                Color.TRANSPARENT,
            ),
            null,
            Shader.TileMode.CLAMP,
        )
        canvas.drawCircle(cx - coreR * 0.22f, cy - coreR * 0.32f, coreR * 0.42f, paint)

        // Minimalist geometric bulb glyph inside orb
        val g = coreR * 0.34f
        glyphPaint.strokeWidth = ArtPalette.dpf(context, 2.2f)
        glyphPaint.color = if (poweredOn) {
            ArtPalette.withAlpha(Color.parseColor("#0B0F18"), 0.72f)
        } else {
            Color.parseColor("#7E8DA8")
        }
        bulbPath.reset()
        val bulbRect = RectF(cx - g, cy - g * 1.15f, cx + g, cy + g * 0.72f)
        bulbPath.addArc(bulbRect, 140f, 260f)
        bulbPath.lineTo(cx + g * 0.42f, cy + g * 0.88f)
        bulbPath.lineTo(cx - g * 0.42f, cy + g * 0.88f)
        bulbPath.close()
        canvas.drawPath(bulbPath, glyphPaint)
        canvas.drawLine(cx - g * 0.34f, cy + g * 1.15f, cx + g * 0.34f, cy + g * 1.15f, glyphPaint)
    }

    override fun onDetachedFromWindow() {
        colorAnim?.cancel()
        breathAnim?.cancel()
        arcAnim?.cancel()
        super.onDetachedFromWindow()
    }
}

/**
 * Interactive 2D HSV radial colour wheel with white-to-vivid gradient and glowing puck.
 * Prevents ScrollView from intercepting drag gestures.
 */
class ColorWheelView(context: Context) : View(context) {
    private val huePaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val satPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val bezelPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val puckHaloPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val puckFillPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val puckRingPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        color = Color.WHITE
    }

    private var hue: Float = 210f
    private var sat: Float = 0.75f
    private var cx = 0f
    private var cy = 0f
    private var wheelRadius = 0f

    var onColorPreview: ((Int) -> Unit)? = null
    var onColorCommit: ((Int) -> Unit)? = null

    fun setColor(color: Int) {
        val hsv = FloatArray(3)
        Color.colorToHSV(color, hsv)
        hue = hsv[0]
        sat = hsv[1]
        invalidate()
    }

    fun currentColor(): Int = Color.HSVToColor(floatArrayOf(hue, sat, 1f))

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        cx = w * 0.5f
        cy = h * 0.5f
        wheelRadius = min(w, h) * 0.44f
        if (wheelRadius <= 0f) return

        val hueColors = intArrayOf(
            Color.RED, Color.YELLOW, Color.GREEN, Color.CYAN, Color.BLUE, Color.MAGENTA, Color.RED,
        )
        huePaint.shader = SweepGradient(cx, cy, hueColors, null)
        satPaint.shader = RadialGradient(
            cx, cy, wheelRadius,
            Color.WHITE, 0x00FFFFFF, Shader.TileMode.CLAMP,
        )
    }

    override fun onDraw(canvas: Canvas) {
        if (wheelRadius <= 0f) return

        // Soft outer dark bezel ring
        bezelPaint.strokeWidth = ArtPalette.dpf(context, 3f)
        bezelPaint.color = Color.parseColor("#2A344B")
        canvas.drawCircle(cx, cy, wheelRadius + ArtPalette.dpf(context, 4f), bezelPaint)

        // Full HSV spectrum disc
        canvas.drawCircle(cx, cy, wheelRadius, huePaint)
        canvas.drawCircle(cx, cy, wheelRadius, satPaint)

        // Subtle inner rim highlight
        bezelPaint.strokeWidth = ArtPalette.dpf(context, 1.2f)
        bezelPaint.color = ArtPalette.withAlpha(Color.WHITE, 0.25f)
        canvas.drawCircle(cx, cy, wheelRadius, bezelPaint)

        // Selector puck
        val angleRad = Math.toRadians(hue.toDouble())
        val dist = sat * wheelRadius
        val px = cx + (cos(angleRad) * dist).toFloat()
        val py = cy + (sin(angleRad) * dist).toFloat()
        val selected = currentColor()
        val puckR = ArtPalette.dpf(context, 12f)

        puckHaloPaint.color = ArtPalette.withAlpha(selected, 0.45f)
        canvas.drawCircle(px, py, puckR * 1.6f, puckHaloPaint)
        puckFillPaint.color = selected
        canvas.drawCircle(px, py, puckR, puckFillPaint)
        puckRingPaint.strokeWidth = ArtPalette.dpf(context, 4.2f)
        puckRingPaint.color = Color.parseColor("#55000000")
        canvas.drawCircle(px, py, puckR + ArtPalette.dpf(context, 1.2f), puckRingPaint)
        puckRingPaint.strokeWidth = ArtPalette.dpf(context, 2.8f)
        puckRingPaint.color = Color.WHITE
        canvas.drawCircle(px, py, puckR, puckRingPaint)
    }

    private fun updateFromTouch(x: Float, y: Float, commit: Boolean) {
        val dx = x - cx
        val dy = y - cy
        val dist = hypot(dx.toDouble(), dy.toDouble()).toFloat()
        sat = (dist / maxOf(1f, wheelRadius)).coerceIn(0f, 1f)
        var angle = Math.toDegrees(atan2(dy.toDouble(), dx.toDouble())).toFloat()
        if (angle < 0f) angle += 360f
        hue = angle
        invalidate()
        val color = currentColor()
        onColorPreview?.invoke(color)
        if (commit) onColorCommit?.invoke(color)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.action) {
            MotionEvent.ACTION_DOWN -> {
                parent?.requestDisallowInterceptTouchEvent(true)
                updateFromTouch(event.x, event.y, commit = false)
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                updateFromTouch(event.x, event.y, commit = false)
                return true
            }
            MotionEvent.ACTION_UP -> {
                parent?.requestDisallowInterceptTouchEvent(false)
                updateFromTouch(event.x, event.y, commit = true)
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                performClick()
                return true
            }
            MotionEvent.ACTION_CANCEL -> {
                parent?.requestDisallowInterceptTouchEvent(false)
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }
}

/**
 * Thick, rounded pill gradient slider with glowing thumb and live preview.
 */
class SpectrumSliderView(
    context: Context,
    private val minVal: Int,
    private val maxVal: Int,
    initialVal: Int,
    private val trackColors: IntArray,
    private val fillOnlyActive: Boolean = false,
) : View(context) {

    private var value: Int = initialVal.coerceIn(minVal, maxVal)
    private var dragging: Boolean = false

    private val trackBgPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val haloPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val thumbPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val trackRect = RectF()
    private val activeRect = RectF()

    var onPreview: ((Int) -> Unit)? = null
    var onCommit: ((Int) -> Unit)? = null
    var thumbColorProvider: ((Int) -> Int)? = null

    fun setValue(newValue: Int) {
        value = newValue.coerceIn(minVal, maxVal)
        invalidate()
    }

    fun getValue(): Int = value

    private fun fraction(): Float =
        ((value - minVal).toFloat() / maxOf(1, maxVal - minVal).toFloat()).coerceIn(0f, 1f)

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        val padX = ArtPalette.dpf(context, 16f)
        val trackH = ArtPalette.dpf(context, 14f)
        val top = (h - trackH) * 0.5f
        val left = padX
        val right = w - padX
        val r = trackH * 0.5f
        trackRect.set(left, top, right, top + trackH)

        // Base track
        if (fillOnlyActive) {
            trackBgPaint.shader = null
            trackBgPaint.color = Color.parseColor("#1D2538")
            canvas.drawRoundRect(trackRect, r, r, trackBgPaint)

            val thumbX = left + (right - left) * fraction()
            activeRect.set(left, top, maxOf(left + trackH, thumbX), top + trackH)
            fillPaint.shader = LinearGradient(left, 0f, right, 0f, trackColors, null, Shader.TileMode.CLAMP)
            canvas.drawRoundRect(activeRect, r, r, fillPaint)
        } else {
            fillPaint.shader = LinearGradient(left, 0f, right, 0f, trackColors, null, Shader.TileMode.CLAMP)
            canvas.drawRoundRect(trackRect, r, r, fillPaint)
        }

        // Hairline track border
        strokePaint.strokeWidth = ArtPalette.dpf(context, 1f)
        strokePaint.color = ArtPalette.withAlpha(Color.WHITE, 0.16f)
        canvas.drawRoundRect(trackRect, r, r, strokePaint)

        // Glowing thumb
        val thumbX = left + (right - left) * fraction()
        val thumbY = h * 0.5f
        val thumbR = ArtPalette.dpf(context, if (dragging) 13.5f else 11.5f)
        val accent = thumbColorProvider?.invoke(value) ?: trackColors.last()

        haloPaint.color = ArtPalette.withAlpha(accent, if (dragging) 0.55f else 0.30f)
        canvas.drawCircle(thumbX, thumbY, thumbR * 1.6f, haloPaint)

        thumbPaint.color = Color.WHITE
        canvas.drawCircle(thumbX, thumbY, thumbR, thumbPaint)

        strokePaint.strokeWidth = ArtPalette.dpf(context, 2.5f)
        strokePaint.color = accent
        canvas.drawCircle(thumbX, thumbY, thumbR - ArtPalette.dpf(context, 1f), strokePaint)
    }

    private fun updateFromX(x: Float, commit: Boolean) {
        val padX = ArtPalette.dpf(context, 16f)
        val frac = ((x - padX) / maxOf(1f, width - padX * 2f)).coerceIn(0f, 1f)
        val next = (minVal + (maxVal - minVal) * frac).toInt().coerceIn(minVal, maxVal)
        value = next
        invalidate()
        onPreview?.invoke(next)
        if (commit) onCommit?.invoke(next)
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        when (event.action) {
            MotionEvent.ACTION_DOWN -> {
                parent?.requestDisallowInterceptTouchEvent(true)
                dragging = true
                updateFromX(event.x, commit = false)
                return true
            }
            MotionEvent.ACTION_MOVE -> {
                updateFromX(event.x, commit = false)
                return true
            }
            MotionEvent.ACTION_UP -> {
                parent?.requestDisallowInterceptTouchEvent(false)
                dragging = false
                updateFromX(event.x, commit = true)
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                performClick()
                return true
            }
            MotionEvent.ACTION_CANCEL -> {
                parent?.requestDisallowInterceptTouchEvent(false)
                dragging = false
                invalidate()
                return true
            }
        }
        return super.onTouchEvent(event)
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }
}

/** Small glowing circular orb swatch used inside scene/effect/alarm tiles. */
class MiniOrbView(
    context: Context,
    private val primaryColor: Int,
    private val secondaryColor: Int = primaryColor,
) : View(context) {
    private val p = Paint(Paint.ANTI_ALIAS_FLAG)

    override fun onDraw(canvas: Canvas) {
        val cx = width * 0.5f
        val cy = height * 0.5f
        val r = min(width, height) * 0.45f
        // Soft halo
        p.shader = RadialGradient(
            cx, cy, r * 1.15f,
            intArrayOf(ArtPalette.withAlpha(primaryColor, 0.52f), Color.TRANSPARENT),
            null, Shader.TileMode.CLAMP,
        )
        canvas.drawCircle(cx, cy, r * 1.15f, p)
        // Glossy inner gradient orb
        p.shader = LinearGradient(
            cx - r * 0.5f, cy - r * 0.5f, cx + r * 0.5f, cy + r * 0.5f,
            intArrayOf(ArtPalette.mixColors(primaryColor, Color.WHITE, 0.35f), secondaryColor),
            null, Shader.TileMode.CLAMP,
        )
        canvas.drawCircle(cx, cy, r * 0.64f, p)
    }
}

/** Boutique glassmorphic scene tile with glowing mini orb + title + subtitle. */
class SceneTileView(
    context: Context,
    title: String,
    subtitle: String,
    primaryColor: Int,
    secondaryColor: Int = primaryColor,
    onClick: () -> Unit,
) : LinearLayout(context) {
    private val baseBorder = Color.parseColor(ArtPalette.GLASS_STROKE)
    private val activeBorder = ArtPalette.withAlpha(primaryColor, 0.85f)
    private val fillTop = Color.parseColor("#D8161C2C")
    private val fillBottom = Color.parseColor("#CE101522")

    init {
        orientation = HORIZONTAL
        gravity = Gravity.CENTER_VERTICAL
        setPadding(ArtPalette.dp(context, 12f), ArtPalette.dp(context, 13f), ArtPalette.dp(context, 12f), ArtPalette.dp(context, 13f))
        isClickable = true
        isFocusable = true
        background = ArtPalette.rippleCard(context, fillTop, fillBottom, baseBorder, radiusDp = 18f)

        val orb = MiniOrbView(context, primaryColor, secondaryColor)
        val orbSize = ArtPalette.dp(context, 34f)
        addView(orb, LayoutParams(orbSize, orbSize).apply { rightMargin = ArtPalette.dp(context, 10f) })

        val col = LinearLayout(context).apply { orientation = VERTICAL }
        col.addView(TextView(context).apply {
            text = title
            textSize = 13.5f
            setTextColor(Color.parseColor(ArtPalette.TEXT_PRIMARY))
            typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
            maxLines = 1
        })
        col.addView(TextView(context).apply {
            text = subtitle
            textSize = 11f
            setTextColor(Color.parseColor(ArtPalette.TEXT_MUTED))
            maxLines = 1
        })
        addView(col, LayoutParams(0, LayoutParams.WRAP_CONTENT, 1f))

        setOnClickListener {
            performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
            animate().scaleX(0.96f).scaleY(0.96f).setDuration(80L).withEndAction {
                animate().scaleX(1f).scaleY(1f).setDuration(140L).start()
            }.start()
            onClick()
        }
    }

    fun setHighlighted(active: Boolean) {
        background = ArtPalette.rippleCard(
            context,
            if (active) Color.parseColor("#E61C2438") else fillTop,
            if (active) Color.parseColor("#DC141B2B") else fillBottom,
            if (active) activeBorder else baseBorder,
            radiusDp = 18f,
            strokeWidthDp = if (active) 1.6f else 1f,
        )
    }
}

/**
 * Floating glass pill dock navigation bar with custom vector-drawn geometric icons
 * and an animated sliding active capsule.
 */
class FloatingDockView(
    context: Context,
    private val labels: List<String>,
    private val onTabSelected: (Int) -> Unit,
) : View(context) {

    private var selectedIndex: Int = 0
    private var pillPos: Float = 0f
    private var pillAnim: ValueAnimator? = null

    private val bgPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.STROKE }
    private val pillPaint = Paint(Paint.ANTI_ALIAS_FLAG)
    private val iconPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeCap = Paint.Cap.ROUND
        strokeJoin = Paint.Join.ROUND
    }
    private val iconFill = Paint(Paint.ANTI_ALIAS_FLAG)
    private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        textAlign = Paint.Align.CENTER
        typeface = Typeface.create("sans-serif-medium", Typeface.NORMAL)
    }
    private val rect = RectF()
    private val pillRect = RectF()

    init {
        isClickable = true
        isFocusable = true
    }

    fun setSelectedTab(index: Int, animate: Boolean = true) {
        val clamped = index.coerceIn(0, labels.lastIndex)
        if (clamped == selectedIndex && !animate) {
            pillPos = clamped.toFloat()
            invalidate()
            return
        }
        selectedIndex = clamped
        pillAnim?.cancel()
        if (animate) {
            val start = pillPos
            pillAnim = ValueAnimator.ofFloat(start, clamped.toFloat()).apply {
                duration = 260L
                interpolator = AccelerateDecelerateInterpolator()
                addUpdateListener { anim ->
                    pillPos = anim.animatedValue as Float
                    invalidate()
                }
                start()
            }
        } else {
            pillPos = clamped.toFloat()
            invalidate()
        }
    }

    override fun onDraw(canvas: Canvas) {
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f || labels.isEmpty()) return

        val corner = h * 0.5f
        rect.set(ArtPalette.dpf(context, 1f), ArtPalette.dpf(context, 1f), w - ArtPalette.dpf(context, 1f), h - ArtPalette.dpf(context, 1f))
        bgPaint.color = Color.parseColor(ArtPalette.GLASS_DOCK)
        canvas.drawRoundRect(rect, corner, corner, bgPaint)

        strokePaint.strokeWidth = ArtPalette.dpf(context, 1.1f)
        strokePaint.color = Color.parseColor("#35415E")
        canvas.drawRoundRect(rect, corner, corner, strokePaint)

        val pad = ArtPalette.dpf(context, 6f)
        val segW = (w - pad * 2f) / labels.size.toFloat()
        val pillLeft = pad + segW * pillPos
        pillRect.set(pillLeft, pad, pillLeft + segW, h - pad)
        pillPaint.shader = LinearGradient(
            pillRect.left, pillRect.top, pillRect.right, pillRect.bottom,
            intArrayOf(Color.parseColor("#3A6AE0"), Color.parseColor("#2A4EA8")),
            null, Shader.TileMode.CLAMP,
        )
        canvas.drawRoundRect(pillRect, (h - pad * 2f) * 0.5f, (h - pad * 2f) * 0.5f, pillPaint)

        textPaint.textSize = ArtPalette.dpf(context, 10.5f)
        iconPaint.strokeWidth = ArtPalette.dpf(context, 1.7f)
        val iconR = ArtPalette.dpf(context, 6.2f)

        labels.forEachIndexed { i, label ->
            val cx = pad + segW * (i + 0.5f)
            val iconCy = h * 0.36f
            val active = (i == selectedIndex)
            val tint = if (active) Color.WHITE else Color.parseColor("#8A97B0")
            iconPaint.color = tint
            iconFill.color = tint
            textPaint.color = tint

            when (i) {
                0 -> { // Light orb / sun
                    canvas.drawCircle(cx, iconCy, iconR * 0.62f, iconPaint)
                    for (k in 0 until 6) {
                        val a = Math.toRadians(k * 60.0)
                        val r0 = iconR * 0.92f
                        val r1 = iconR * 1.16f
                        canvas.drawLine(
                            cx + (cos(a) * r0).toFloat(), iconCy + (sin(a) * r0).toFloat(),
                            cx + (cos(a) * r1).toFloat(), iconCy + (sin(a) * r1).toFloat(),
                            iconPaint,
                        )
                    }
                }
                1 -> { // Scenes 2x2 grid dots
                    val off = iconR * 0.56f
                    val dotR = iconR * 0.30f
                    canvas.drawCircle(cx - off, iconCy - off, dotR, iconFill)
                    canvas.drawCircle(cx + off, iconCy - off, dotR, iconFill)
                    canvas.drawCircle(cx - off, iconCy + off, dotR, iconFill)
                    canvas.drawCircle(cx + off, iconCy + off, dotR, iconFill)
                }
                2 -> { // Alarm bell ring
                    canvas.drawCircle(cx, iconCy + iconR * 0.08f, iconR * 0.78f, iconPaint)
                    canvas.drawLine(cx, iconCy + iconR * 0.08f, cx, iconCy - iconR * 0.34f, iconPaint)
                    canvas.drawLine(cx, iconCy + iconR * 0.08f, cx + iconR * 0.32f, iconCy + iconR * 0.24f, iconPaint)
                    canvas.drawLine(cx - iconR * 0.85f, iconCy - iconR * 0.55f, cx - iconR * 0.52f, iconCy - iconR * 0.85f, iconPaint)
                    canvas.drawLine(cx + iconR * 0.85f, iconCy - iconR * 0.55f, cx + iconR * 0.52f, iconCy - iconR * 0.85f, iconPaint)
                }
                else -> { // Setup sliders
                    val half = iconR * 0.9f
                    val y0 = iconCy - iconR * 0.45f
                    val y1 = iconCy + iconR * 0.45f
                    canvas.drawLine(cx - half, y0, cx + half, y0, iconPaint)
                    canvas.drawLine(cx - half, y1, cx + half, y1, iconPaint)
                    canvas.drawCircle(cx - half * 0.28f, y0, iconR * 0.28f, iconFill)
                    canvas.drawCircle(cx + half * 0.35f, y1, iconR * 0.28f, iconFill)
                }
            }

            canvas.drawText(label, cx, h * 0.76f, textPaint)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (event.action == MotionEvent.ACTION_UP && labels.isNotEmpty()) {
            val pad = ArtPalette.dpf(context, 6f)
            val segW = (width - pad * 2f) / labels.size.toFloat()
            val idx = ((event.x - pad) / maxOf(1f, segW)).toInt().coerceIn(0, labels.lastIndex)
            if (idx != selectedIndex) {
                setSelectedTab(idx, animate = true)
                performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                onTabSelected(idx)
            }
            performClick()
            return true
        }
        if (event.action == MotionEvent.ACTION_DOWN) return true
        return super.onTouchEvent(event)
    }

    override fun performClick(): Boolean {
        super.performClick()
        return true
    }

    override fun onDetachedFromWindow() {
        pillAnim?.cancel()
        super.onDetachedFromWindow()
    }
}
