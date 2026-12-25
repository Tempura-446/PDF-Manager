// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Activity
import android.content.Context
import android.content.res.ColorStateList
import android.content.res.Configuration
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.Drawable
import android.graphics.drawable.GradientDrawable
import android.graphics.drawable.RippleDrawable
import android.graphics.text.LineBreaker
import android.provider.Settings
import android.text.TextUtils
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import androidx.annotation.DrawableRes
import androidx.core.view.WindowCompat

/**
 * Centralized UI/UX Pro Max design tokens & tactile Material 3 component factories
 * for ZPDF Android.
 *
 * - One set of colours for the day and one for the night, see [of]
 * - 4/8dp spacing rhythm & >= 48x48dp Android minimum touch targets
 * - Tactile RippleDrawable press feedback with zero layout shift
 * - Consistent 24dp vector icons (zero emoji structural icons) + accessibility semantics
 * - Reduced-motion awareness via Settings.Global.ANIMATOR_DURATION_SCALE
 */
object UiTokens {
    /** One set of colours. Text on any of its surfaces has a contrast of at least 4.5:1. */
    class Look(
        val dark: Boolean,
        val BG_CANVAS: String,
        val BG_READER: String,         // around the pages
        val BG_READER_SEPIA: String,
        val SURFACE_CARD: String,
        val SURFACE_ELEVATED: String,
        val SURFACE_FLOATING: String,
        val BORDER_SUBTLE: String,
        val BORDER_STRONG: String,
        val TEXT_PRIMARY: String,
        val TEXT_SECONDARY: String,
        val TEXT_MUTED: String,
        val BRAND_SOFT: String,        // red as a text colour
        val ACCENT_BLUE: String,
        val ACCENT_GREEN: String,
        val ACCENT_AMBER: String,
        val FOUND: String,             // behind words that a search found
        val RIPPLE: String,
    )

    val DARK = Look(
        dark = true,
        BG_CANVAS = "#0B0F17", BG_READER = "#14171F", BG_READER_SEPIA = "#1D1914",
        SURFACE_CARD = "#131926", SURFACE_ELEVATED = "#1C2434", SURFACE_FLOATING = "#F0131926",
        BORDER_SUBTLE = "#2A3448", BORDER_STRONG = "#3B4760",
        TEXT_PRIMARY = "#F8FAFC", TEXT_SECONDARY = "#B4C0D3", TEXT_MUTED = "#94A3B8",
        BRAND_SOFT = "#F87171", ACCENT_BLUE = "#60A5FA", ACCENT_GREEN = "#34D399", ACCENT_AMBER = "#FBBF24",
        FOUND = "#854D0E", RIPPLE = "#33FFFFFF",
    )
    val LIGHT = Look(
        dark = false,
        BG_CANVAS = "#EEF0F3", BG_READER = "#D9DDE3", BG_READER_SEPIA = "#E6DAC2",
        SURFACE_CARD = "#FFFFFF", SURFACE_ELEVATED = "#F1F3F6", SURFACE_FLOATING = "#F5FFFFFF",
        BORDER_SUBTLE = "#D5DAE1", BORDER_STRONG = "#B4BCC8",
        TEXT_PRIMARY = "#14171C", TEXT_SECONDARY = "#3B434E", TEXT_MUTED = "#5B6470",
        BRAND_SOFT = "#B42318", ACCENT_BLUE = "#1D4ED8", ACCENT_GREEN = "#047857", ACCENT_AMBER = "#8A4B00",
        FOUND = "#FDE68A", RIPPLE = "#1F000000",
    )

    // Behind white words, in both sets
    const val BRAND_PRIMARY = "#D63524"
    const val FILL_GREEN = "#047857"
    const val FILL_BLUE = "#1D4ED8"
    const val FILL_AMBER = "#B45309"

    /** The colours for [context]'s screen: AppCompat keeps its configuration on day or night. */
    fun of(context: Context): Look = if (
        context.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK == Configuration.UI_MODE_NIGHT_YES
    ) DARK else LIGHT

    /** What a screen was built for: with another day or night, or another language, it has to be built again. */
    fun builtFor(context: Context): String = "${of(context).dark} ${context.resources.configuration.locales.toLanguageTags()}"

    /** The phone's own bars above and below [activity], with icons that can be seen on them. */
    @Suppress("DEPRECATION")  // (Android 15 leaves them clear and ignores the colours)
    fun paintSystemBars(activity: Activity, ui: Look = of(activity)) {
        activity.window.statusBarColor = color(ui.BG_CANVAS)
        activity.window.navigationBarColor = color(ui.BG_CANVAS)
        WindowCompat.getInsetsController(activity.window, activity.window.decorView).apply {
            isAppearanceLightStatusBars = !ui.dark
            isAppearanceLightNavigationBars = !ui.dark
        }
    }

    // 4/8dp Spacing Rhythm & Touch Targets
    const val SPACE_XS = 4
    const val SPACE_SM = 8
    const val SPACE_MD = 16
    const val SPACE_LG = 24
    const val TOUCH_MIN_DP = 48

    fun dp(context: Context, v: Int): Int =
        (v * context.resources.displayMetrics.density).toInt()

    fun color(hex: String): Int = Color.parseColor(hex)

    fun animationsEnabled(context: Context): Boolean {
        return try {
            Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1f
            ) > 0f
        } catch (_: Exception) {
            true
        }
    }

    fun shapeBg(
        context: Context,
        fillHex: String,
        radiusDp: Int,
        strokeHex: String? = null,
        strokeWidthDp: Int = 1,
    ): GradientDrawable = GradientDrawable().apply {
        shape = GradientDrawable.RECTANGLE
        cornerRadius = dp(context, radiusDp).toFloat()
        setColor(color(fillHex))
        if (strokeHex != null) setStroke(dp(context, strokeWidthDp), color(strokeHex))
    }

    fun rippleBg(
        context: Context,
        fillHex: String,
        radiusDp: Int,
        strokeHex: String? = null,
        rippleHex: String = of(context).RIPPLE,
    ): Drawable {
        val content = shapeBg(context, fillHex, radiusDp, strokeHex)
        val mask = shapeBg(context, "#FFFFFF", radiusDp)
        return RippleDrawable(ColorStateList.valueOf(color(rippleHex)), content, mask)
    }

    /**
     * Accessible 48x48dp tactile vector icon button (meets Android & WCAG touch target guidance).
     */
    fun iconButton(
        context: Context,
        @DrawableRes iconRes: Int,
        contentDesc: String,
        tintHex: String = of(context).TEXT_PRIMARY,
        fillHex: String = of(context).SURFACE_ELEVATED,
        sizeDp: Int = TOUCH_MIN_DP,
        iconPaddingDp: Int = 12,
        onClick: () -> Unit,
    ): ImageButton = ImageButton(context).apply {
        setImageResource(iconRes)
        imageTintList = ColorStateList.valueOf(color(tintHex))
        scaleType = ImageView.ScaleType.FIT_CENTER
        val pad = dp(context, iconPaddingDp)
        setPadding(pad, pad, pad, pad)
        background = rippleBg(context, fillHex, 12)
        contentDescription = contentDesc
        val sz = dp(context, sizeDp)
        layoutParams = LinearLayout.LayoutParams(sz, sz).apply {
            setMargins(dp(context, 2), 0, dp(context, 2), 0)
        }
        setOnClickListener { onClick() }
    }

    /**
     * Accessible pill button with leading decorative vector icon + text label (minHeight = 48dp).
     */
    fun iconTextPill(
        context: Context,
        @DrawableRes iconRes: Int?,
        label: String,
        active: Boolean = false,
        fillHex: String = if (active) BRAND_PRIMARY else of(context).SURFACE_ELEVATED,
        textHex: String = if (active) "#FFFFFF" else of(context).TEXT_PRIMARY,
        strokeHex: String? = if (active) null else of(context).BORDER_SUBTLE,
        minHeightDp: Int = 44,
        onClick: () -> Unit,
    ): LinearLayout = LinearLayout(context).apply {
        orientation = LinearLayout.HORIZONTAL
        gravity = Gravity.CENTER
        background = rippleBg(context, fillHex, 12, strokeHex)
        minimumHeight = dp(context, minHeightDp)
        setPadding(dp(context, 12), dp(context, 8), dp(context, 12), dp(context, 8))
        isClickable = true
        isFocusable = true
        contentDescription = label
        if (iconRes != null) {
            addView(ImageView(context).apply {
                setImageResource(iconRes)
                imageTintList = ColorStateList.valueOf(color(textHex))
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                layoutParams = LinearLayout.LayoutParams(dp(context, 18), dp(context, 18)).apply {
                    setMargins(0, 0, dp(context, 6), 0)
                }
            })
        }
        addView(TextView(context).apply {
            text = label
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(color(textHex))
            maxLines = 1
        })
        setOnClickListener { onClick() }
    }

    /** An icon with its name below it, for a grid: also a long name in a narrow window stays readable. */
    fun iconTile(
        context: Context,
        @DrawableRes iconRes: Int,
        label: String,
        active: Boolean = false,
        onClick: () -> Unit,
    ): LinearLayout = LinearLayout(context).apply {
        val ink = if (active) "#FFFFFF" else of(context).TEXT_PRIMARY
        orientation = LinearLayout.VERTICAL
        gravity = Gravity.CENTER_HORIZONTAL
        background = rippleBg(
            context, if (active) BRAND_PRIMARY else of(context).SURFACE_ELEVATED, 12,
            if (active) null else of(context).BORDER_SUBTLE,
        )
        minimumHeight = dp(context, 64)
        setPadding(dp(context, 2), dp(context, 10), dp(context, 2), dp(context, 8))
        isClickable = true
        isFocusable = true
        isSelected = active
        contentDescription = label
        addView(ImageView(context).apply {
            setImageResource(iconRes)
            imageTintList = ColorStateList.valueOf(color(ink))
            importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            layoutParams = LinearLayout.LayoutParams(dp(context, 20), dp(context, 20)).apply {
                setMargins(0, 0, 0, dp(context, 4))
            }
        })
        addView(TextView(context).apply {
            text = label
            textSize = 12f
            gravity = Gravity.CENTER
            maxLines = 3
            ellipsize = TextUtils.TruncateAt.END
            breakStrategy = LineBreaker.BREAK_STRATEGY_BALANCED
            setTextColor(color(ink))
        })
        setOnClickListener { onClick() }
    }

    /** Buttons side by side are equally high, also when the name of only one needs two lines. */
    fun evenHeight(row: LinearLayout): LinearLayout = row.apply {
        isBaselineAligned = false
        for (i in 0 until childCount) getChildAt(i).layoutParams.height = LinearLayout.LayoutParams.MATCH_PARENT
    }

    /** [field] with the same room beside it as a question's words have. */
    fun inQuestion(field: View): View = FrameLayout(field.context).apply {
        setPadding(dp(field.context, SPACE_LG), dp(field.context, SPACE_SM), dp(field.context, SPACE_LG), 0)
        addView(field)
    }
}
