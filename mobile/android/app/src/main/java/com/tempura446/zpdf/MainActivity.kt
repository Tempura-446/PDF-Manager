// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.text.TextUtils
import android.util.Base64
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL

/**
 * ZPDF Android App.
 *
 * Opens instantaneously to the ZPDF Mobile Home screen (zero black-screen TCP hang)
 * with one-tap 100% offline native PDF reading via [OfflinePdfActivity], plus fast
 * non-blocking LAN companion server pairing with a 2.5s reachability probe.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var webView: WebView
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var pendingPdfUri: Uri? = null
    @Volatile
    private var connectAttemptId: Int = 0

    private val fileChooserLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            val uris = WebChromeClient.FileChooserParams.parseResult(result.resultCode, result.data)
            filePathCallback?.onReceiveValue(uris)
            filePathCallback = null
        }

    inner class ZpdfAndroidBridge {
        @JavascriptInterface
        fun openSettings() {
            runOnUiThread { promptServerUrl() }
        }

        @JavascriptInterface
        fun retryConnection() {
            runOnUiThread {
                val url = savedServerUrl()
                if (url.isNullOrBlank()) {
                    promptServerUrl()
                } else {
                    probeAndConnect(url, userInitiated = true)
                }
            }
        }

        @JavascriptInterface
        fun openOfflineReader() {
            runOnUiThread {
                OfflinePdfActivity.launch(this@MainActivity, pendingPdfUri)
                pendingPdfUri = null
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        webView = WebView(this).apply {
            setBackgroundColor(Color.parseColor("#111318"))
        }
        setContentView(webView)
        ViewCompat.setOnApplyWindowInsetsListener(webView) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }

        with(webView.settings) {
            javaScriptEnabled = true
            domStorageEnabled = true
            allowFileAccess = false
            allowContentAccess = true
            builtInZoomControls = true
            displayZoomControls = false
            useWideViewPort = true
            loadWithOverviewMode = true
        }

        webView.addJavascriptInterface(ZpdfAndroidBridge(), "ZpdfAndroid")
        webView.setDownloadListener { dlUrl, _, _, _, _ ->
            try {
                startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(dlUrl)))
            } catch (_: Exception) {
                // Ignore if no handler available
            }
        }

        webView.webViewClient = object : WebViewClient() {
            private fun isPrivateLanHost(host: String): Boolean {
                if (host == "127.0.0.1" || host == "localhost" || host == "10.0.2.2" || host.endsWith(".local")) {
                    return true
                }
                val parts = host.split(".")
                if (parts.size != 4) return false
                val octets = parts.map { it.toIntOrNull() ?: return false }
                if (octets.any { it !in 0..255 }) return false
                return octets[0] == 10 ||
                    (octets[0] == 192 && octets[1] == 168) ||
                    (octets[0] == 172 && octets[1] in 16..31)
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url ?: return false
                val host = (url.host ?: "").lowercase()
                if (isPrivateLanHost(host)) return false
                try {
                    startActivity(Intent(Intent.ACTION_VIEW, url))
                } catch (_: Exception) {
                    // Ignore unhandleable external URLs
                }
                return true
            }

            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                if (url == null || url == "about:blank" || url.startsWith("data:")) return
                pendingPdfUri?.let { uri ->
                    pendingPdfUri = null
                    deliverPdfIntentToWebView(uri)
                }
            }

            override fun onReceivedError(
                view: WebView?,
                request: WebResourceRequest?,
                error: WebResourceError?
            ) {
                if (request?.isForMainFrame == true) {
                    pendingPdfUri?.let { uri ->
                        pendingPdfUri = null
                        OfflinePdfActivity.launch(this@MainActivity, uri)
                        return
                    }
                    showHomeScreen("Desktop server unreachable — you can still open any local PDF offline.")
                }
            }
        }

        webView.webChromeClient = object : WebChromeClient() {
            override fun onShowFileChooser(
                webView: WebView?,
                filePathCallback: ValueCallback<Array<Uri>>?,
                fileChooserParams: FileChooserParams?
            ): Boolean {
                this@MainActivity.filePathCallback?.onReceiveValue(null)
                this@MainActivity.filePathCallback = filePathCallback
                val intent = fileChooserParams?.createIntent() ?: Intent(Intent.ACTION_GET_CONTENT).apply {
                    type = "application/pdf"
                    addCategory(Intent.CATEGORY_OPENABLE)
                }
                return try {
                    fileChooserLauncher.launch(intent)
                    true
                } catch (_: Exception) {
                    this@MainActivity.filePathCallback?.onReceiveValue(null)
                    this@MainActivity.filePathCallback = null
                    false
                }
            }
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (webView.canGoBack()) webView.goBack() else finish()
            }
        })

        // Always paint the Home screen immediately so the app NEVER hangs on a black screen.
        val configuredUrl = savedServerUrl()
        showHomeScreen(
            if (configuredUrl != null) "Checking desktop server…" else null
        )

        // If launched by tapping a PDF file, open it immediately in the 100% offline native reader.
        if (intent?.action == Intent.ACTION_VIEW && intent.data != null) {
            OfflinePdfActivity.launch(this, intent.data)
            return
        }

        // Only probe a desktop LAN server if the user has explicitly configured one.
        if (configuredUrl != null) {
            probeAndConnect(configuredUrl, userInitiated = false)
        }
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == Intent.ACTION_VIEW && intent.data != null) {
            val currentUrl = webView.url ?: ""
            val isDesktopConnected = (currentUrl.startsWith("http://") || currentUrl.startsWith("https://")) &&
                !currentUrl.startsWith(HOME_BASE_URL)
            if (isDesktopConnected) {
                deliverPdfIntentToWebView(intent.data!!)
            } else {
                OfflinePdfActivity.launch(this, intent.data)
            }
        }
    }

    private fun savedServerUrl(): String? {
        val raw = getPreferences(Context.MODE_PRIVATE).getString(KEY_SERVER_URL, null)?.trim()
        if (raw.isNullOrBlank() || raw == LEGACY_EMULATOR_URL) return null
        return raw
    }

    private fun showHomeScreen(statusText: String? = null) {
        val savedUrl = savedServerUrl()
        val urlLabel = if (savedUrl != null) TextUtils.htmlEncode(savedUrl) else "Not configured"
        val statusHtml = if (!statusText.isNullOrBlank()) {
            """<div class="status">${TextUtils.htmlEncode(statusText)}</div>"""
        } else {
            ""
        }
        val connectLabel = if (savedUrl != null) "Connect Desktop" else "Set Desktop URL"
        val html = """
            <!doctype html><html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
            <style>
            *{box-sizing:border-box}
            body{font-family:system-ui,-apple-system,sans-serif;background:#111318;color:#f3f4f6;display:flex;align-items:center;justify-content:center;min-height:100vh;margin:0;padding:24px;text-align:center}
            .card{width:100%;max-width:360px;background:#1b1f27;border:1px solid #2e3440;border-radius:18px;padding:26px 22px;box-shadow:0 12px 32px rgba(0,0,0,.45)}
            .badge{width:64px;height:64px;margin:0 auto 14px;border-radius:16px;background:linear-gradient(135deg,#f45640,#ba1e2a);display:flex;align-items:center;justify-content:center;font-size:34px;font-weight:800;color:#fff;box-shadow:0 6px 18px rgba(217,56,41,.38)}
            h2{margin:0 0 8px;font-size:22px;letter-spacing:-.2px}
            p{margin:0 0 14px;font-size:14px;line-height:1.45;color:#cbd5e1}
            button{margin:6px 4px;padding:13px 16px;border-radius:12px;border:0;font-size:15px;font-weight:600;cursor:pointer;-webkit-tap-highlight-color:transparent}
            .offline{display:block;width:100%;background:#2563eb;color:#fff;margin:14px 0 10px}
            .offline:active{background:#1d4ed8}
            .row{display:flex;gap:8px;margin-top:8px}
            .row button{flex:1;margin:0;font-size:13px;padding:11px 10px}
            .pri{background:#d93829;color:#fff}
            .sec{background:#2e3440;color:#f3f4f6}
            .lan{margin-top:16px;padding-top:14px;border-top:1px solid #2e3440;font-size:12px;color:#94a3b8}
            code{color:#93c5fd;word-break:break-all}
            .status{margin:10px 0 0;padding:8px 10px;border-radius:8px;background:#111318;color:#fcd34d;font-size:12px}
            </style></head>
            <body><div class="card">
            <div class="badge">Z</div>
            <h2>ZPDF Mobile</h2>
            <p>Read any PDF on your phone 100% offline, or pair with ZPDF Desktop over local Wi-Fi.</p>
            <button class="offline" onclick="ZpdfAndroid.openOfflineReader()">Open Local PDF (Offline)</button>
            <div class="lan">
              <div>Desktop LAN: <code>$urlLabel</code></div>
              $statusHtml
              <div class="row">
                <button class="pri" onclick="ZpdfAndroid.retryConnection()">$connectLabel</button>
                <button class="sec" onclick="ZpdfAndroid.openSettings()">Change URL</button>
              </div>
            </div>
            </div></body></html>
        """.trimIndent()
        webView.loadDataWithBaseURL(HOME_BASE_URL, html, "text/html", "utf-8", null)
    }

    private fun probeAndConnect(url: String, userInitiated: Boolean) {
        val attempt = ++connectAttemptId
        if (userInitiated) {
            showHomeScreen("Connecting to desktop server…")
        }
        Thread {
            val reachable = try {
                val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    connectTimeout = CONNECT_PROBE_TIMEOUT_MS
                    readTimeout = CONNECT_PROBE_TIMEOUT_MS
                    requestMethod = "HEAD"
                    instanceFollowRedirects = true
                }
                try {
                    val code = conn.responseCode
                    code in 100..599
                } finally {
                    conn.disconnect()
                }
            } catch (_: Exception) {
                false
            }
            runOnUiThread {
                if (attempt != connectAttemptId || isFinishing || isDestroyed) return@runOnUiThread
                if (reachable) {
                    webView.loadUrl(url)
                } else {
                    showHomeScreen(
                        if (userInitiated) {
                            "Could not reach desktop server (timed out). Check Wi-Fi & URL, or open a local PDF offline."
                        } else {
                            "Desktop server offline — tap Open Local PDF to read offline."
                        }
                    )
                }
            }
        }.start()
    }

    private fun deliverPdfIntentToWebView(uri: Uri) {
        Thread {
            try {
                val out = java.io.ByteArrayOutputStream()
                val buf = ByteArray(65536)
                var total = 0
                val opened = contentResolver.openInputStream(uri)?.use { stream ->
                    while (true) {
                        val n = stream.read(buf)
                        if (n <= 0) break
                        total += n
                        if (total > MAX_INTENT_PDF_BYTES) return@Thread
                        out.write(buf, 0, n)
                    }
                    true
                } ?: false
                if (!opened) return@Thread
                val b64 = Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
                var name = "document.pdf"
                contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                    if (c.moveToFirst()) name = c.getString(0) ?: name
                }
                val js = "window.zpdfOpenBase64Pdf && window.zpdfOpenBase64Pdf(${JSONObject.quote(b64)}, ${JSONObject.quote(name)});"
                runOnUiThread { webView.evaluateJavascript(js, null) }
            } catch (_: Exception) {
                // Ignore unreadable external URIs cleanly
            }
        }.start()
    }

    fun promptServerUrl() {
        val prefs = getPreferences(Context.MODE_PRIVATE)
        val input = EditText(this).apply {
            hint = "http://192.168.1.20:8765/"
            setText(savedServerUrl() ?: "")
        }
        AlertDialog.Builder(this)
            .setTitle("ZPDF Companion Server URL")
            .setMessage("Enter your local or LAN ZPDF address (e.g. http://192.168.1.20:8765/#token=...):")
            .setView(input)
            .setPositiveButton("Connect") { _, _ ->
                val url = input.text.toString().trim()
                if (url.startsWith("http://") || url.startsWith("https://")) {
                    prefs.edit().putString(KEY_SERVER_URL, url).apply()
                    probeAndConnect(url, userInitiated = true)
                }
            }
            .setNeutralButton("Clear") { _, _ ->
                prefs.edit().remove(KEY_SERVER_URL).apply()
                showHomeScreen("Desktop URL cleared.")
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    companion object {
        private const val KEY_SERVER_URL = "zpdf_server_url"
        private const val LEGACY_EMULATOR_URL = "http://10.0.2.2:8765/"
        private const val HOME_BASE_URL = "https://zpdf.local/"
        private const val CONNECT_PROBE_TIMEOUT_MS = 2500
        private const val MAX_INTENT_PDF_BYTES = 32 * 1024 * 1024
    }
}
