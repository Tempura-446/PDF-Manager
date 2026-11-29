// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Color
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.net.Uri
import android.os.Bundle
import android.provider.OpenableColumns
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.util.Base64
import android.view.Gravity
import android.view.View
import android.view.ViewGroup
import android.webkit.JavascriptInterface
import android.webkit.ValueCallback
import android.webkit.WebChromeClient
import android.webkit.WebResourceError
import android.webkit.WebResourceRequest
import android.webkit.WebView
import android.webkit.WebViewClient
import android.widget.EditText
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import kotlin.math.max

/**
 * ZPDF Android 2.0 — Native Material 3 Home & Bookshelf + Seamless Desktop LAN Companion.
 *
 * - Instant zero-lag cold start to a native dark-first Bookshelf with cover thumbnails,
 *   reading progress bars, live search, filter chips (All / Favorites / PDF / CBZ & Docs),
 *   and ergonomic bottom-right "+ Open" action button.
 * - Opens PDF, CBZ comics/manga, Images, and Text/Markdown 100% offline via [OfflinePdfActivity].
 * - One-tap Desktop LAN Companion mode with 2.5s non-blocking reachability probe and clean
 *   return to Mobile Home.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var rootFrame: FrameLayout
    private lateinit var homeContainer: LinearLayout
    private lateinit var companionContainer: FrameLayout
    private lateinit var webView: WebView
    private lateinit var lanStatusPill: TextView
    private lateinit var lanBanner: TextView
    private lateinit var searchInput: EditText
    private lateinit var chipsRow: LinearLayout
    private lateinit var recentsRecycler: RecyclerView
    private lateinit var emptyStateCard: LinearLayout
    private lateinit var openFab: TextView

    private val bgExecutor = Executors.newSingleThreadExecutor()
    private var filePathCallback: ValueCallback<Array<Uri>>? = null
    private var pendingPdfUri: Uri? = null
    @Volatile
    private var connectAttemptId: Int = 0

    private var allDocs: List<RecentDoc> = emptyList()
    private var activeFilter: String = FILTER_ALL
    private var searchQuery: String = ""
    private var shelfAdapter: BookshelfAdapter? = null

    private val openDocLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            if (uri != null) {
                try {
                    contentResolver.takePersistableUriPermission(uri, Intent.FLAG_GRANT_READ_URI_PERMISSION)
                } catch (_: Exception) {
                }
                OfflinePdfActivity.launch(this, uri)
            }
        }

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
                if (url.isNullOrBlank()) promptServerUrl() else probeAndConnect(url, userInitiated = true)
            }
        }

        @JavascriptInterface
        fun openOfflineReader() {
            runOnUiThread {
                val uri = pendingPdfUri
                pendingPdfUri = null
                if (uri != null) OfflinePdfActivity.launch(this@MainActivity, uri)
                else openDocLauncher.launch(OfflinePdfActivity.SUPPORTED_MIMES)
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        rootFrame = FrameLayout(this).apply {
            setBackgroundColor(Color.parseColor("#0E1117"))
        }

        // === 1. NATIVE MATERIAL 3 HOME & BOOKSHELF ===
        homeContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(Color.parseColor("#0E1117"))
        }

        // Top Header Bar
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(18), dp(14), dp(16), dp(10))
        }
        val logoBadge = TextView(this).apply {
            text = "Z"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            background = pillBg("#EA4335", dp(10).toFloat())
            layoutParams = LinearLayout.LayoutParams(dp(36), dp(36)).apply { setMargins(0, 0, dp(10), 0) }
        }
        val headerTitles = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        headerTitles.addView(TextView(this).apply {
            text = "ZPDF"
            textSize = 20f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
        })
        headerTitles.addView(TextView(this).apply {
            text = "Offline Library"
            textSize = 12f
            setTextColor(Color.parseColor("#8B949E"))
        })

        lanStatusPill = TextView(this).apply {
            text = "Desktop LAN"
            textSize = 12.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor("#E5E7EB"))
            background = pillBg("#1C222D", dp(18).toFloat(), strokeColor = "#2E3646")
            setPadding(dp(12), dp(8), dp(12), dp(8))
            setOnClickListener {
                val url = savedServerUrl()
                if (url.isNullOrBlank()) promptServerUrl() else probeAndConnect(url, userInitiated = true)
            }
            setOnLongClickListener {
                promptServerUrl()
                true
            }
        }
        header.addView(logoBadge)
        header.addView(headerTitles)
        header.addView(lanStatusPill)

        // Subtle status banner (hidden unless connecting or error)
        lanBanner = TextView(this).apply {
            textSize = 12.5f
            setTextColor(Color.parseColor("#FCD34D"))
            background = pillBg("#1B202A", dp(10).toFloat(), strokeColor = "#333C4D")
            setPadding(dp(12), dp(8), dp(12), dp(8))
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(16), 0, dp(16), dp(8)) }
            setOnClickListener { visibility = View.GONE }
        }

        // Search input
        searchInput = EditText(this).apply {
            hint = "Search your library…"
            setHintTextColor(Color.parseColor("#6B7280"))
            setTextColor(Color.WHITE)
            textSize = 14f
            isSingleLine = true
            background = pillBg("#161B22", dp(12).toFloat(), strokeColor = "#262D3A")
            setPadding(dp(14), dp(11), dp(14), dp(11))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(16), dp(4), dp(16), dp(10)) }
            addTextChangedListener(object : TextWatcher {
                override fun beforeTextChanged(s: CharSequence?, start: Int, count: Int, after: Int) {}
                override fun onTextChanged(s: CharSequence?, start: Int, before: Int, count: Int) {
                    searchQuery = s?.toString()?.trim() ?: ""
                    applyShelfFilter()
                }
                override fun afterTextChanged(s: Editable?) {}
            })
        }

        // Filter Chips Row
        chipsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            setPadding(dp(16), 0, dp(16), dp(10))
        }
        rebuildChips()

        // Empty State Hero Card
        emptyStateCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            background = pillBg("#161B22", dp(18).toFloat(), strokeColor = "#262D3A")
            setPadding(dp(24), dp(28), dp(24), dp(24))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(16), dp(16), dp(16), dp(16)) }
        }
        emptyStateCard.addView(TextView(this).apply {
            text = "Read Anything. 100% Offline."
            textSize = 19f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
        })
        emptyStateCard.addView(TextView(this).apply {
            text = "Open PDFs, CBZ comics & manga, images, or Markdown/text notes with continuous vertical scroll, AMOLED night mode, auto-crop margins, and zero tracking."
            textSize = 13.5f
            setTextColor(Color.parseColor("#9CA3AF"))
            gravity = Gravity.CENTER
            setPadding(0, dp(10), 0, dp(18))
        })
        emptyStateCard.addView(TextView(this).apply {
            text = "Open Local File"
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            background = pillBg("#EA4335", dp(12).toFloat())
            setPadding(dp(20), dp(13), dp(20), dp(13))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(10)) }
            setOnClickListener { openDocLauncher.launch(OfflinePdfActivity.SUPPORTED_MIMES) }
        })
        emptyStateCard.addView(TextView(this).apply {
            text = "Pair with ZPDF Desktop (LAN)"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.parseColor("#CBD5E1"))
            gravity = Gravity.CENTER
            background = pillBg("#232A36", dp(12).toFloat())
            setPadding(dp(16), dp(11), dp(16), dp(11))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
            setOnClickListener { promptServerUrl() }
        })

        // Recent Files Bookshelf RecyclerView
        shelfAdapter = BookshelfAdapter()
        recentsRecycler = RecyclerView(this).apply {
            layoutManager = LinearLayoutManager(this@MainActivity)
            adapter = shelfAdapter
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f
            )
            setPadding(dp(14), dp(2), dp(14), dp(92))
            clipToPadding = false
        }

        homeContainer.addView(header)
        homeContainer.addView(lanBanner)
        homeContainer.addView(searchInput)
        homeContainer.addView(chipsRow)
        homeContainer.addView(emptyStateCard)
        homeContainer.addView(recentsRecycler)

        // Extended FAB ("+ Open")
        openFab = TextView(this).apply {
            text = "+  Open File"
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            background = pillBg("#EA4335", dp(26).toFloat())
            elevation = dp(8).toFloat()
            setPadding(dp(20), dp(14), dp(20), dp(14))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.END
            ).apply { setMargins(0, 0, dp(20), dp(22)) }
            setOnClickListener { openDocLauncher.launch(OfflinePdfActivity.SUPPORTED_MIMES) }
        }

        // === 2. DESKTOP LAN COMPANION WEBVIEW CONTAINER ===
        companionContainer = FrameLayout(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            visibility = View.GONE
            setBackgroundColor(Color.parseColor("#0E1117"))
        }
        webView = WebView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(Color.parseColor("#0E1117"))
        }
        setupWebView()
        val backHomeChip = TextView(this).apply {
            text = "← Library"
            textSize = 12.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = pillBg("#CC161B22", dp(16).toFloat(), strokeColor = "#374151")
            setPadding(dp(12), dp(7), dp(12), dp(7))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.START
            ).apply { setMargins(dp(12), 0, 0, dp(16)) }
            setOnClickListener { showHomeScreen(null) }
        }
        companionContainer.addView(webView)
        companionContainer.addView(backHomeChip)

        rootFrame.addView(homeContainer)
        rootFrame.addView(openFab)
        rootFrame.addView(companionContainer)
        setContentView(rootFrame)

        ViewCompat.setOnApplyWindowInsetsListener(rootFrame) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() {
                if (companionContainer.visibility == View.VISIBLE) {
                    if (webView.canGoBack()) webView.goBack() else showHomeScreen(null)
                } else {
                    finish()
                }
            }
        })

        // Paint Native Home immediately (0ms black screen!)
        showHomeScreen(null)

        // If launched by tapping a PDF/CBZ/Text file, open it immediately in OfflinePdfActivity
        if (intent?.action == Intent.ACTION_VIEW && intent.data != null) {
            OfflinePdfActivity.launch(this, intent.data)
            return
        }
    }

    override fun onResume() {
        super.onResume()
        refreshLibrary()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == Intent.ACTION_VIEW && intent.data != null) {
            if (companionContainer.visibility == View.VISIBLE) {
                deliverPdfIntentToWebView(intent.data!!)
            } else {
                OfflinePdfActivity.launch(this, intent.data)
            }
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView() {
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
            try { startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(dlUrl))) } catch (_: Exception) {}
        }
        webView.webViewClient = object : WebViewClient() {
            private fun isPrivateLanHost(host: String): Boolean {
                if (host == "127.0.0.1" || host == "localhost" || host == "10.0.2.2" || host.endsWith(".local")) return true
                val parts = host.split(".")
                if (parts.size != 4) return false
                val octets = parts.map { it.toIntOrNull() ?: return false }
                if (octets.any { it !in 0..255 }) return false
                return octets[0] == 10 || (octets[0] == 192 && octets[1] == 168) || (octets[0] == 172 && octets[1] in 16..31)
            }

            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url ?: return false
                if (isPrivateLanHost((url.host ?: "").lowercase())) return false
                try { startActivity(Intent(Intent.ACTION_VIEW, url)) } catch (_: Exception) {}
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

            override fun onReceivedError(view: WebView?, request: WebResourceRequest?, error: WebResourceError?) {
                if (request?.isForMainFrame == true) {
                    showHomeScreen("Desktop server disconnected — tap Open File to read offline.")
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
    }

    private fun savedServerUrl(): String? {
        val raw = getPreferences(Context.MODE_PRIVATE).getString(KEY_SERVER_URL, null)?.trim()
        if (raw.isNullOrBlank() || raw == LEGACY_EMULATOR_URL) return null
        return raw
    }

    private fun showHomeScreen(statusText: String? = null) {
        companionContainer.visibility = View.GONE
        homeContainer.visibility = View.VISIBLE
        openFab.visibility = View.VISIBLE
        val hasUrl = savedServerUrl() != null
        lanStatusPill.text = if (hasUrl) "● Desktop LAN" else "Pair Desktop"
        lanStatusPill.setTextColor(if (hasUrl) Color.parseColor("#86EFAC") else Color.parseColor("#CBD5E1"))
        if (!statusText.isNullOrBlank()) {
            lanBanner.text = statusText
            lanBanner.visibility = View.VISIBLE
        } else {
            lanBanner.visibility = View.GONE
        }
        refreshLibrary()
    }

    private fun refreshLibrary() {
        allDocs = RecentDocsStore.list(this)
        applyShelfFilter()
    }

    private fun applyShelfFilter() {
        val q = searchQuery.lowercase()
        val filtered = allDocs.filter { doc ->
            val matchFilter = when (activeFilter) {
                FILTER_FAV -> doc.favorite
                FILTER_PDF -> doc.format == "PDF"
                FILTER_OTHER -> doc.format != "PDF"
                else -> true
            }
            val matchQuery = q.isBlank() || doc.title.lowercase().contains(q) || doc.format.lowercase().contains(q)
            matchFilter && matchQuery
        }
        shelfAdapter?.submit(filtered)
        val showEmpty = allDocs.isEmpty()
        emptyStateCard.visibility = if (showEmpty) View.VISIBLE else View.GONE
        recentsRecycler.visibility = if (showEmpty) View.GONE else View.VISIBLE
    }

    private fun rebuildChips() {
        chipsRow.removeAllViews()
        val items = listOf(
            "All" to FILTER_ALL,
            "★ Favorites" to FILTER_FAV,
            "PDF" to FILTER_PDF,
            "CBZ & Docs" to FILTER_OTHER,
        )
        for ((label, key) in items) {
            val active = (key == activeFilter)
            val chip = TextView(this).apply {
                text = label
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(if (active) Color.WHITE else Color.parseColor("#9CA3AF"))
                background = pillBg(
                    if (active) "#EA4335" else "#161B22",
                    dp(16).toFloat(),
                    strokeColor = if (active) null else "#262D3A"
                )
                setPadding(dp(12), dp(7), dp(12), dp(7))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, 0, dp(8), 0) }
                setOnClickListener {
                    activeFilter = key
                    rebuildChips()
                    applyShelfFilter()
                }
            }
            chipsRow.addView(chip)
        }
    }

    private fun probeAndConnect(url: String, userInitiated: Boolean) {
        val attempt = ++connectAttemptId
        if (userInitiated) {
            showHomeScreen("Connecting to $url…")
        }
        bgExecutor.execute {
            val reachable = try {
                val conn = (URL(url).openConnection() as HttpURLConnection).apply {
                    connectTimeout = CONNECT_PROBE_TIMEOUT_MS
                    readTimeout = CONNECT_PROBE_TIMEOUT_MS
                    requestMethod = "HEAD"
                    instanceFollowRedirects = true
                }
                try {
                    conn.responseCode in 100..599
                } finally {
                    conn.disconnect()
                }
            } catch (_: Exception) {
                false
            }
            runOnUiThread {
                if (attempt != connectAttemptId || isFinishing || isDestroyed) return@runOnUiThread
                if (reachable) {
                    homeContainer.visibility = View.GONE
                    openFab.visibility = View.GONE
                    companionContainer.visibility = View.VISIBLE
                    webView.loadUrl(url)
                } else {
                    showHomeScreen("Could not reach desktop server (timed out). Long-press Desktop LAN to edit URL.")
                }
            }
        }
    }

    private fun deliverPdfIntentToWebView(uri: Uri) {
        bgExecutor.execute {
            try {
                val out = java.io.ByteArrayOutputStream()
                val buf = ByteArray(65536)
                var total = 0
                val opened = contentResolver.openInputStream(uri)?.use { stream ->
                    while (true) {
                        val n = stream.read(buf)
                        if (n <= 0) break
                        total += n
                        if (total > MAX_INTENT_PDF_BYTES) return@execute
                        out.write(buf, 0, n)
                    }
                    true
                } ?: false
                if (!opened) return@execute
                val b64 = Base64.encodeToString(out.toByteArray(), Base64.NO_WRAP)
                var name = "document.pdf"
                contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                    if (c.moveToFirst()) name = c.getString(0) ?: name
                }
                val js = "window.zpdfOpenBase64Pdf && window.zpdfOpenBase64Pdf(${JSONObject.quote(b64)}, ${JSONObject.quote(name)});"
                runOnUiThread { webView.evaluateJavascript(js, null) }
            } catch (_: Exception) {
            }
        }
    }

    fun promptServerUrl() {
        val prefs = getPreferences(Context.MODE_PRIVATE)
        val input = EditText(this).apply {
            hint = "http://192.168.1.20:8765/"
            setText(savedServerUrl() ?: "")
        }
        AlertDialog.Builder(this)
            .setTitle("ZPDF Desktop LAN URL")
            .setMessage("Enter your desktop ZPDF LAN address (e.g. http://192.168.1.20:8765/#token=...):")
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
                showHomeScreen("Desktop LAN URL cleared.")
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun pillBg(fillHex: String, radiusPx: Float, strokeColor: String? = null): GradientDrawable {
        return GradientDrawable().apply {
            shape = GradientDrawable.RECTANGLE
            cornerRadius = radiusPx
            setColor(Color.parseColor(fillHex))
            if (strokeColor != null) setStroke(dp(1), Color.parseColor(strokeColor))
        }
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    // --- Recent Files Bookshelf Adapter ---
    private inner class BookshelfAdapter : RecyclerView.Adapter<BookshelfAdapter.DocVH>() {
        private var items: List<RecentDoc> = emptyList()

        fun submit(newItems: List<RecentDoc>) {
            items = newItems
            notifyDataSetChanged()
        }

        inner class DocVH(
            val card: LinearLayout,
            val thumb: ImageView,
            val badge: TextView,
            val title: TextView,
            val meta: TextView,
            val progFill: View,
            val progTrack: FrameLayout,
            val favBtn: TextView,
        ) : RecyclerView.ViewHolder(card)

        override fun getItemCount(): Int = items.size

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): DocVH {
            val card = LinearLayout(parent.context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = pillBg("#161B22", dp(14).toFloat(), strokeColor = "#262D3A")
                setPadding(dp(12), dp(12), dp(12), dp(12))
                layoutParams = RecyclerView.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, dp(5), 0, dp(5)) }
            }

            val thumbFrame = FrameLayout(parent.context).apply {
                layoutParams = LinearLayout.LayoutParams(dp(54), dp(72)).apply { setMargins(0, 0, dp(14), 0) }
                background = pillBg("#0E1117", dp(8).toFloat(), strokeColor = "#2E3646")
            }
            val thumb = ImageView(parent.context).apply {
                layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
                )
                scaleType = ImageView.ScaleType.CENTER_CROP
            }
            val badge = TextView(parent.context).apply {
                textSize = 9.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(Color.WHITE)
                background = pillBg("#CCEA4335", dp(4).toFloat())
                setPadding(dp(4), dp(1), dp(4), dp(1))
                layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    FrameLayout.LayoutParams.WRAP_CONTENT,
                    Gravity.BOTTOM or Gravity.END
                ).apply { setMargins(0, 0, dp(3), dp(3)) }
            }
            thumbFrame.addView(thumb)
            thumbFrame.addView(badge)

            val infoCol = LinearLayout(parent.context).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            val title = TextView(parent.context).apply {
                textSize = 15f
                setTypeface(null, Typeface.BOLD)
                setTextColor(Color.parseColor("#F3F4F6"))
                maxLines = 2
                ellipsize = TextUtils.TruncateAt.END
            }
            val meta = TextView(parent.context).apply {
                textSize = 12f
                setTextColor(Color.parseColor("#8B949E"))
                setPadding(0, dp(4), 0, dp(8))
            }
            val progTrack = FrameLayout(parent.context).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    dp(4)
                )
                background = pillBg("#262D3A", dp(2).toFloat())
            }
            val progFill = View(parent.context).apply {
                layoutParams = FrameLayout.LayoutParams(0, FrameLayout.LayoutParams.MATCH_PARENT)
                background = pillBg("#EA4335", dp(2).toFloat())
            }
            progTrack.addView(progFill)
            infoCol.addView(title)
            infoCol.addView(meta)
            infoCol.addView(progTrack)

            val favBtn = TextView(parent.context).apply {
                textSize = 20f
                gravity = Gravity.CENTER
                setPadding(dp(10), dp(8), dp(4), dp(8))
            }

            card.addView(thumbFrame)
            card.addView(infoCol)
            card.addView(favBtn)
            return DocVH(card, thumb, badge, title, meta, progFill, progTrack, favBtn)
        }

        override fun onBindViewHolder(holder: DocVH, position: Int) {
            val doc = items[position]
            holder.title.text = doc.title
            holder.badge.text = doc.format
            val total = max(1, doc.totalPages)
            val pct = (((doc.currentPage + 1) * 100) / total).coerceIn(1, 100)
            holder.meta.text = if (doc.totalPages > 0) {
                "Page ${doc.currentPage + 1} of ${doc.totalPages}  ·  $pct%"
            } else {
                doc.format
            }

            holder.progTrack.post {
                val trackW = holder.progTrack.width
                if (trackW > 0) {
                    val fillW = (trackW * pct / 100).coerceAtLeast(dp(6))
                    holder.progFill.layoutParams.width = fillW
                    holder.progFill.requestLayout()
                }
            }

            holder.favBtn.text = if (doc.favorite) "★" else "☆"
            holder.favBtn.setTextColor(
                if (doc.favorite) Color.parseColor("#FBBF24") else Color.parseColor("#6B7280")
            )
            holder.favBtn.setOnClickListener {
                RecentDocsStore.toggleFavorite(this@MainActivity, doc.uri)
                refreshLibrary()
            }

            val bmp = RecentDocsStore.loadThumbnail(this@MainActivity, doc.uri)
            if (bmp != null) holder.thumb.setImageBitmap(bmp)
            else holder.thumb.setImageDrawable(null)

            holder.card.setOnClickListener {
                OfflinePdfActivity.launch(this@MainActivity, Uri.parse(doc.uri))
            }
            holder.card.setOnLongClickListener {
                AlertDialog.Builder(this@MainActivity)
                    .setTitle(doc.title)
                    .setItems(arrayOf("Open", "Toggle Favorite", "Remove from Library")) { _, which ->
                        when (which) {
                            0 -> OfflinePdfActivity.launch(this@MainActivity, Uri.parse(doc.uri))
                            1 -> {
                                RecentDocsStore.toggleFavorite(this@MainActivity, doc.uri)
                                refreshLibrary()
                            }
                            2 -> {
                                RecentDocsStore.remove(this@MainActivity, doc.uri)
                                refreshLibrary()
                                Toast.makeText(this@MainActivity, "Removed from recent library", Toast.LENGTH_SHORT).show()
                            }
                        }
                    }
                    .show()
                true
            }
        }
    }

    override fun onDestroy() {
        super.onDestroy()
        bgExecutor.shutdown()
    }

    companion object {
        private const val KEY_SERVER_URL = "zpdf_server_url"
        private const val LEGACY_EMULATOR_URL = "http://10.0.2.2:8765/"
        private const val CONNECT_PROBE_TIMEOUT_MS = 2500
        private const val MAX_INTENT_PDF_BYTES = 32 * 1024 * 1024

        private const val FILTER_ALL = "all"
        private const val FILTER_FAV = "fav"
        private const val FILTER_PDF = "pdf"
        private const val FILTER_OTHER = "other"
    }
}
