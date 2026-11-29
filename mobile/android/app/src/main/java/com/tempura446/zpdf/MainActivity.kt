// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.annotation.SuppressLint
import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.content.res.ColorStateList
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
import android.widget.ImageButton
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import kotlin.math.max

/**
 * ZPDF Android — Native Material 3 Home & Bookshelf + Offline PDF Tools + Seamless Desktop LAN Companion.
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

    // Offline Mobile Power Tools state
    private val scannedPhotoUris = mutableListOf<Uri>()
    private var activeCameraPhotoUri: Uri? = null
    private var pendingToolAction: ((Uri) -> Unit)? = null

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

    private val createToolOutputLauncher =
        registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { destUri ->
            val action = pendingToolAction
            pendingToolAction = null
            if (destUri != null && action != null) {
                action(destUri)
            }
        }

    private val takePhotoLauncher =
        registerForActivityResult(ActivityResultContracts.TakePicture()) { ok ->
            val uri = activeCameraPhotoUri
            activeCameraPhotoUri = null
            if (ok && uri != null) {
                scannedPhotoUris.add(uri)
                AlertDialog.Builder(this)
                    .setTitle("Captured ${scannedPhotoUris.size} page(s)")
                    .setMessage("Scan another page with the camera, or finish and save as a multi-page PDF?")
                    .setPositiveButton("Scan Next Page") { _, _ -> launchCameraScanPage() }
                    .setNeutralButton("Finish & Save PDF") { _, _ ->
                        val pages = scannedPhotoUris.toList()
                        scannedPhotoUris.clear()
                        pendingToolAction = { destUri -> runImagesToPdf(pages, destUri, enhance = true) }
                        createToolOutputLauncher.launch("ZPDF_Scan_${System.currentTimeMillis() / 1000}.pdf")
                    }
                    .setNegativeButton("Discard") { _, _ -> scannedPhotoUris.clear() }
                    .show()
            } else if (scannedPhotoUris.isNotEmpty()) {
                val pages = scannedPhotoUris.toList()
                scannedPhotoUris.clear()
                pendingToolAction = { destUri -> runImagesToPdf(pages, destUri, enhance = true) }
                createToolOutputLauncher.launch("ZPDF_Scan_${System.currentTimeMillis() / 1000}.pdf")
            }
        }

    private val pickImagesLauncher =
        registerForActivityResult(ActivityResultContracts.GetMultipleContents()) { uris ->
            if (uris.isNotEmpty()) {
                pendingToolAction = { destUri -> runImagesToPdf(uris, destUri, enhance = false) }
                createToolOutputLauncher.launch("ZPDF_Photos_${System.currentTimeMillis() / 1000}.pdf")
            }
        }

    private val pickMergePdfsLauncher =
        registerForActivityResult(ActivityResultContracts.OpenMultipleDocuments()) { uris ->
            if (uris.size < 2) {
                if (uris.isNotEmpty()) Toast.makeText(this, "Select at least 2 PDF files to merge.", Toast.LENGTH_SHORT).show()
                return@registerForActivityResult
            }
            pendingToolAction = { destUri ->
                Toast.makeText(this, "Merging ${uris.size} PDFs…", Toast.LENGTH_SHORT).show()
                bgExecutor.execute {
                    try {
                        val n = MobilePdfTools.mergePdfs(this, uris, destUri)
                        runOnUiThread {
                            Toast.makeText(this, "Merged $n PDFs!", Toast.LENGTH_SHORT).show()
                            OfflinePdfActivity.launch(this, destUri)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            Toast.makeText(this, "Merge failed: ${e.message}", Toast.LENGTH_LONG).show()
                        }
                    }
                }
            }
            createToolOutputLauncher.launch("ZPDF_Merged_${System.currentTimeMillis() / 1000}.pdf")
        }

    private val pickSplitPdfLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { srcUri ->
            if (srcUri == null) return@registerForActivityResult
            val input = EditText(this).apply {
                hint = "e.g. 1-3, 5"
            }
            AlertDialog.Builder(this)
                .setTitle("Extract / Split Pages")
                .setMessage("Enter page numbers or ranges to extract into a new PDF (e.g. 1-3, 5):")
                .setView(input)
                .setPositiveButton("Extract") { _, _ ->
                    val spec = input.text.toString().trim()
                    if (spec.isEmpty()) return@setPositiveButton
                    pendingToolAction = { destUri ->
                        Toast.makeText(this, "Extracting pages $spec…", Toast.LENGTH_SHORT).show()
                        bgExecutor.execute {
                            try {
                                val count = MobilePdfTools.extractPages(this, srcUri, spec, destUri)
                                runOnUiThread {
                                    Toast.makeText(this, "Extracted $count page(s)!", Toast.LENGTH_SHORT).show()
                                    OfflinePdfActivity.launch(this, destUri)
                                }
                            } catch (e: Exception) {
                                runOnUiThread {
                                    Toast.makeText(this, "Extract failed: ${e.message}", Toast.LENGTH_LONG).show()
                                }
                            }
                        }
                    }
                    createToolOutputLauncher.launch("ZPDF_Extract_${System.currentTimeMillis() / 1000}.pdf")
                }
                .setNegativeButton("Cancel", null)
                .show()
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
            setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
        }

        // Top Header Bar with Official ZPDF Seal Icon + Tactile Vector Action Pills
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(12), dp(16), dp(8))
        }
        val logoBadge = ImageView(this).apply {
            setImageResource(R.mipmap.ic_launcher)
            scaleType = ImageView.ScaleType.FIT_CENTER
            contentDescription = "ZPDF"
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(40)).apply { setMargins(0, 0, dp(12), 0) }
        }
        val headerTitles = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        headerTitles.addView(TextView(this).apply {
            text = "ZPDF"
            textSize = 20f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
        })
        headerTitles.addView(TextView(this).apply {
            text = "Offline Library"
            textSize = 12.5f
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
        })

        val toolsPill = UiTokens.iconTextPill(
            this,
            iconRes = R.drawable.ic_zpdf_tools,
            label = "Tools",
            fillHex = UiTokens.SURFACE_ELEVATED,
            textHex = UiTokens.TEXT_PRIMARY,
            strokeHex = UiTokens.BORDER_SUBTLE,
            minHeightDp = 44,
        ) { showOfflineToolsSheet() }.apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, dp(8), 0) }
        }

        lanStatusPill = TextView(this).apply {
            text = "Desktop"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_CARD, 12, UiTokens.BORDER_SUBTLE)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            contentDescription = "Connect to ZPDF Desktop over local Wi-Fi"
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
        header.addView(toolsPill)
        header.addView(lanStatusPill)

        // Subtle status banner (hidden unless connecting or error)
        lanBanner = TextView(this).apply {
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.ACCENT_AMBER))
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.SURFACE_CARD, 12, UiTokens.BORDER_STRONG)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(16), 0, dp(16), dp(8)) }
            setOnClickListener { visibility = View.GONE }
        }

        // Search input (48dp accessible height)
        searchInput = EditText(this).apply {
            hint = "Search your library…"
            setHintTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            textSize = 14.5f
            isSingleLine = true
            minimumHeight = dp(48)
            contentDescription = "Search your offline library"
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.SURFACE_CARD, 12, UiTokens.BORDER_SUBTLE)
            setPadding(dp(16), dp(12), dp(16), dp(12))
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
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.SURFACE_CARD, 16, UiTokens.BORDER_SUBTLE)
            setPadding(dp(24), dp(28), dp(24), dp(24))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(16), dp(16), dp(16), dp(16)) }
        }
        emptyStateCard.addView(TextView(this).apply {
            text = "Read & Edit. 100% Offline."
            textSize = 19f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
        })
        emptyStateCard.addView(TextView(this).apply {
            text = "Open PDFs, CBZ comics & manga, images, or Markdown/text notes with continuous scroll, offline search, ink signing, camera scan, and zero tracking."
            textSize = 14f
            setLineSpacing(4f, 1.25f)
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            gravity = Gravity.CENTER
            setPadding(0, dp(10), 0, dp(20))
        })
        emptyStateCard.addView(TextView(this).apply {
            text = "Open Local File"
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.BRAND_PRIMARY, 12)
            setPadding(dp(20), dp(12), dp(20), dp(12))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(10)) }
            setOnClickListener { openDocLauncher.launch(OfflinePdfActivity.SUPPORTED_MIMES) }
        })
        emptyStateCard.addView(TextView(this).apply {
            text = "Camera Scan & Offline PDF Tools"
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
            setPadding(dp(16), dp(12), dp(16), dp(12))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            )
            setOnClickListener { showOfflineToolsSheet() }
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
            setPadding(dp(16), dp(2), dp(16), dp(96))
            clipToPadding = false
        }

        homeContainer.addView(header)
        homeContainer.addView(lanBanner)
        homeContainer.addView(searchInput)
        homeContainer.addView(chipsRow)
        homeContainer.addView(emptyStateCard)
        homeContainer.addView(recentsRecycler)

        // Extended FAB ("Open File") — 56dp height, tactile RippleDrawable
        openFab = TextView(this).apply {
            text = "+  Open File"
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(52)
            contentDescription = "Open a local PDF, CBZ, image, or text file"
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.BRAND_PRIMARY, 26)
            elevation = dp(8).toFloat()
            setPadding(dp(22), dp(14), dp(22), dp(14))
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
            "Favorites" to FILTER_FAV,
            "PDF" to FILTER_PDF,
            "CBZ & Docs" to FILTER_OTHER,
        )
        for ((label, key) in items) {
            val active = (key == activeFilter)
            val chip = TextView(this).apply {
                text = label
                textSize = 13f
                gravity = Gravity.CENTER
                minimumHeight = dp(40)
                setTypeface(null, Typeface.BOLD)
                setTextColor(if (active) Color.WHITE else UiTokens.color(UiTokens.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    this@MainActivity,
                    if (active) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_CARD,
                    18,
                    strokeHex = if (active) null else UiTokens.BORDER_SUBTLE
                )
                setPadding(dp(14), dp(8), dp(14), dp(8))
                isSelected = active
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

    private fun showOfflineToolsSheet() {
        val sheet = BottomSheetDialog(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#161B22"))
            setPadding(dp(20), dp(16), dp(20), dp(24))
        }
        container.addView(View(this).apply {
            background = pillBg("#374151", dp(3).toFloat())
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, dp(14))
            }
        })
        container.addView(TextView(this).apply {
            text = "Offline PDF Tools"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            setPadding(0, 0, 0, dp(4))
        })
        container.addView(TextView(this).apply {
            text = "100% on-device — zero uploads, works in Airplane Mode."
            textSize = 12.5f
            setTextColor(Color.parseColor("#9CA3AF"))
            setPadding(0, 0, 0, dp(14))
        })

        fun addToolCard(title: String, subtitle: String, accentHex: String, onClick: () -> Unit) {
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                background = pillBg("#1E2532", dp(14).toFloat(), strokeColor = "#2B3344")
                setPadding(dp(16), dp(13), dp(16), dp(13))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, dp(5), 0, dp(5)) }
                setOnClickListener {
                    sheet.dismiss()
                    onClick()
                }
            }
            card.addView(TextView(this).apply {
                text = title
                textSize = 15f
                setTypeface(null, Typeface.BOLD)
                setTextColor(Color.parseColor(accentHex))
            })
            card.addView(TextView(this).apply {
                text = subtitle
                textSize = 12.5f
                setTextColor(Color.parseColor("#CBD5E1"))
                setPadding(0, dp(3), 0, 0)
            })
            container.addView(card)
        }

        addToolCard(
            "Camera Scan to PDF",
            "Snap multi-page documents with auto-contrast boost",
            "#F87171"
        ) {
            scannedPhotoUris.clear()
            launchCameraScanPage()
        }
        addToolCard(
            "Photos to PDF",
            "Combine multiple gallery images into a single PDF",
            "#60A5FA"
        ) {
            pickImagesLauncher.launch("image/*")
        }
        addToolCard(
            "Merge PDFs",
            "Combine 2 or more PDF files into one document",
            "#34D399"
        ) {
            pickMergePdfsLauncher.launch(arrayOf("application/pdf"))
        }
        addToolCard(
            "Split / Extract Pages",
            "Extract specific pages (e.g. 1-3, 5) into a new PDF",
            "#FBBF24"
        ) {
            pickSplitPdfLauncher.launch(arrayOf("application/pdf"))
        }

        sheet.setContentView(container)
        sheet.show()
    }

    private fun launchCameraScanPage() {
        try {
            val photoFile = File(cacheDir, "scan_page_${System.nanoTime()}.jpg")
            val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", photoFile)
            activeCameraPhotoUri = uri
            takePhotoLauncher.launch(uri)
        } catch (e: Exception) {
            Toast.makeText(this, "Camera unavailable: ${e.message}", Toast.LENGTH_LONG).show()
        }
    }

    private fun runImagesToPdf(uris: List<Uri>, destUri: Uri, enhance: Boolean) {
        Toast.makeText(this, "Building PDF from ${uris.size} image(s)…", Toast.LENGTH_SHORT).show()
        bgExecutor.execute {
            try {
                val pages = MobilePdfTools.imagesToPdf(this, uris, destUri, enhanceScan = enhance)
                runOnUiThread {
                    Toast.makeText(this, "Created $pages-page PDF!", Toast.LENGTH_SHORT).show()
                    OfflinePdfActivity.launch(this, destUri)
                }
            } catch (e: Exception) {
                runOnUiThread {
                    Toast.makeText(this, "Scan to PDF failed: ${e.message}", Toast.LENGTH_LONG).show()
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
            val favBtn: ImageButton,
        ) : RecyclerView.ViewHolder(card)

        override fun getItemCount(): Int = items.size

        override fun onCreateViewHolder(parent: ViewGroup, viewType: Int): DocVH {
            val card = LinearLayout(parent.context).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = UiTokens.rippleBg(parent.context, UiTokens.SURFACE_CARD, 14, UiTokens.BORDER_SUBTLE)
                setPadding(dp(12), dp(12), dp(8), dp(12))
                layoutParams = RecyclerView.LayoutParams(
                    ViewGroup.LayoutParams.MATCH_PARENT,
                    ViewGroup.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, dp(6), 0, dp(6)) }
            }

            val thumbFrame = FrameLayout(parent.context).apply {
                layoutParams = LinearLayout.LayoutParams(dp(56), dp(74)).apply { setMargins(0, 0, dp(14), 0) }
                background = UiTokens.shapeBg(parent.context, UiTokens.BG_CANVAS, 8, UiTokens.BORDER_SUBTLE)
            }
            val thumb = ImageView(parent.context).apply {
                layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
                )
                scaleType = ImageView.ScaleType.CENTER_CROP
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
            }
            val badge = TextView(parent.context).apply {
                textSize = 10f
                setTypeface(null, Typeface.BOLD)
                setTextColor(Color.WHITE)
                background = UiTokens.shapeBg(parent.context, UiTokens.BRAND_PRIMARY, 4)
                setPadding(dp(5), dp(1), dp(5), dp(1))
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
                textSize = 15.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                maxLines = 2
                ellipsize = TextUtils.TruncateAt.END
            }
            val meta = TextView(parent.context).apply {
                textSize = 12.5f
                setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                setPadding(0, dp(4), 0, dp(8))
            }
            val progTrack = FrameLayout(parent.context).apply {
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    dp(4)
                )
                background = UiTokens.shapeBg(parent.context, UiTokens.BORDER_SUBTLE, 2)
            }
            val progFill = View(parent.context).apply {
                layoutParams = FrameLayout.LayoutParams(0, FrameLayout.LayoutParams.MATCH_PARENT)
                background = UiTokens.shapeBg(parent.context, UiTokens.BRAND_PRIMARY, 2)
            }
            progTrack.addView(progFill)
            infoCol.addView(title)
            infoCol.addView(meta)
            infoCol.addView(progTrack)

            val favBtn = UiTokens.iconButton(
                parent.context,
                iconRes = R.drawable.ic_zpdf_star_outline,
                contentDesc = "Toggle favorite",
                tintHex = UiTokens.TEXT_MUTED,
                fillHex = UiTokens.SURFACE_CARD,
                sizeDp = 48,
                iconPaddingDp = 12,
            ) {}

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

            holder.favBtn.setImageResource(
                if (doc.favorite) R.drawable.ic_zpdf_star_filled else R.drawable.ic_zpdf_star_outline
            )
            holder.favBtn.imageTintList = ColorStateList.valueOf(
                UiTokens.color(if (doc.favorite) UiTokens.ACCENT_AMBER else UiTokens.TEXT_MUTED)
            )
            holder.favBtn.contentDescription =
                if (doc.favorite) "Remove ${doc.title} from favorites" else "Add ${doc.title} to favorites"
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
