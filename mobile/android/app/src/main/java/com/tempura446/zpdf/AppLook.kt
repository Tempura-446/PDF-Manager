// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.content.Context
import android.content.res.Configuration
import android.content.res.Resources
import android.os.Build
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.os.LocaleListCompat
import java.util.Locale

/** What someone chose in Settings: day or night colours, and the app's language. */
internal object AppLook {
    /** The languages of res/values*, by their own names. The same ones are in xml/locales_config. */
    val LANGUAGES = listOf(
        "en" to "English",
        "de" to "Deutsch",
        "es" to "Español",
        "fr" to "Français",
        "zh-Hans" to "简体中文",
    )

    private fun prefs(context: Context) = context.getSharedPreferences("zpdf_app", Context.MODE_PRIVATE)

    fun nightMode(context: Context): Int =
        prefs(context).getInt("night_mode", AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM)

    /** All open screens change at once, see their refreshLook. */
    fun setNightMode(context: Context, mode: Int) {
        prefs(context).edit().putInt("night_mode", mode).apply()
        if (mode == AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM) {
            // AppCompat asks the app's resources what the phone has, and on older phones these still have the choice
            // before. So first what the phone has by its own resources, then to follow it.
            val phone = Resources.getSystem().configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK
            AppCompatDelegate.setDefaultNightMode(
                if (phone == Configuration.UI_MODE_NIGHT_YES) AppCompatDelegate.MODE_NIGHT_YES
                else AppCompatDelegate.MODE_NIGHT_NO
            )
        }
        AppCompatDelegate.setDefaultNightMode(mode)
    }

    /** The chosen language's place in [LANGUAGES], or -1 for the phone's own. (Android or AppCompat keeps the choice.) */
    fun language(): Int {
        val chosen = AppCompatDelegate.getApplicationLocales()[0] ?: return -1
        return LANGUAGES.indexOfFirst { Locale.forLanguageTag(it.first).language == chosen.language }
    }

    fun setLanguage(index: Int) {
        if (index >= 0) {
            AppCompatDelegate.setApplicationLocales(LocaleListCompat.forLanguageTags(LANGUAGES[index].first))
            return
        }
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            // As in setNightMode: first the phone's languages by its own resources, then to follow it.
            AppCompatDelegate.setApplicationLocales(LocaleListCompat.wrap(Resources.getSystem().configuration.locales))
        }
        AppCompatDelegate.setApplicationLocales(LocaleListCompat.getEmptyLocaleList())
    }
}
