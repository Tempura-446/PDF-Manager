// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.Application
import android.util.Log
import androidx.appcompat.app.AppCompatDelegate
import com.google.mlkit.common.MlKit

/**
 * Sets the chosen day or night colours, and starts ML Kit (scanning, OCR, QR codes) for the app's screens. ML Kit's own way, a provider that
 * the manifest takes out, ends the whole app at launch when anything in it fails: reading a PDF
 * must not depend on it. Here such a failure only leaves those three without it.
 */
class ZpdfApp : Application() {
    override fun onCreate() {
        super.onCreate()
        AppCompatDelegate.setDefaultNightMode(AppLook.nightMode(this))
        try {
            MlKit.initialize(this)
        } catch (e: Throwable) {
            Log.e("ZPDF", "ML Kit could not start: scanning and OCR are unavailable", e)
        }
    }
}
