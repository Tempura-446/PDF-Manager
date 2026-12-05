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
import android.os.Build
import android.os.Bundle
import android.provider.OpenableColumns
import android.provider.Settings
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
import android.widget.ScrollView
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.IntentSenderRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.mlkit.vision.documentscanner.GmsDocumentScannerOptions
import com.google.mlkit.vision.documentscanner.GmsDocumentScanning
import com.google.mlkit.vision.documentscanner.GmsDocumentScanningResult
import org.json.JSONObject
import java.io.File
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors
import kotlin.math.max

/**
 * ZPDF Android — Native Material 3 Home & Bookshelf + Offline PDF Tools + In-App Updater + Desktop LAN Companion.
 */
class MainActivity : AppCompatActivity() {

    private lateinit var rootFrame: FrameLayout
    private lateinit var homeContainer: LinearLayout
    private lateinit var companionContainer: FrameLayout
    private lateinit var webView: WebView
    private lateinit var lanStatusPill: TextView
    private lateinit var lanBanner: TextView
    private lateinit var updateBanner: LinearLayout
    private lateinit var searchInput: EditText
    private lateinit var chipsRow: LinearLayout
    private lateinit var recentsRecycler: RecyclerView
    private lateinit var emptyStateCard: LinearLayout
    private lateinit var openFab: TextView
    private var latestUpdateInfo: UpdateInfo? = null
    private var pendingInstallApk: File? = null
    @Volatile
    private var isDownloadingUpdate: Boolean = false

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

    private val unknownSourcesLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) {
            val apk = pendingInstallApk
            if (apk != null && apk.isFile) {
                if (Build.VERSION.SDK_INT < Build.VERSION_CODES.O || packageManager.canRequestPackageInstalls()) {
                    pendingInstallApk = null
                    launchApkInstaller(apk)
                } else {
                    Toast.makeText(
                        this,
                        "Enable 'Install unknown apps' for ZPDF to install updates in-app.",
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
        }

    private val qrPairLauncher =
        registerForActivityResult(ActivityResultContracts.StartActivityForResult()) { result ->
            if (result.resultCode != RESULT_OK || result.data == null) return@registerForActivityResult
            val url = result.data?.getStringExtra(QrPairScannerActivity.EXTRA_SCANNED_URL)?.trim().orEmpty()
            val name = result.data?.getStringExtra(QrPairScannerActivity.EXTRA_SCANNED_NAME)?.trim()
            if (url.isNotEmpty()) {
                val saved = PairedComputersStore.upsert(this, url, name)
                showHomeScreen("Paired with ${saved.name} via QR code!")
                Toast.makeText(this, "Paired with ${saved.name}!", Toast.LENGTH_SHORT).show()
                showDesktopHubSheet()
            }
        }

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

    private val sendToDesktopLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            if (uri != null) {
                sendUriToDesktop(uri)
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
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(this, "Merged $n PDFs!", Toast.LENGTH_SHORT).show()
                            OfflinePdfActivity.launch(this, destUri)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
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
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, "Extracted $count page(s)!", Toast.LENGTH_SHORT).show()
                                    OfflinePdfActivity.launch(this, destUri)
                                }
                            } catch (e: Exception) {
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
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

    private val pickCompressPdfLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { srcUri ->
            if (srcUri == null) return@registerForActivityResult
            pendingToolAction = { destUri ->
                Toast.makeText(this, "Compressing PDF offline…", Toast.LENGTH_SHORT).show()
                bgExecutor.execute {
                    try {
                        val (origB, newB) = MobilePdfTools.compressPdf(this, srcUri, destUri)
                        val savedPct = if (origB > 0) (((origB - newB) * 100) / origB).coerceAtLeast(0) else 0
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(
                                this,
                                "Compressed PDF (${savedPct}% smaller)!",
                                Toast.LENGTH_LONG
                            ).show()
                            OfflinePdfActivity.launch(this, destUri)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(this, "Compress failed: ${e.message}", Toast.LENGTH_LONG).show()
                        }
                    }
                }
            }
            createToolOutputLauncher.launch("ZPDF_Compressed_${System.currentTimeMillis() / 1000}.pdf")
        }

    private val pickProtectPdfLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { srcUri ->
            if (srcUri == null) return@registerForActivityResult
            val input = EditText(this).apply {
                inputType = android.text.InputType.TYPE_CLASS_TEXT or android.text.InputType.TYPE_TEXT_VARIATION_PASSWORD
                hint = "Enter new AES-256 password"
            }
            AlertDialog.Builder(this)
                .setTitle("Password-Protect PDF (AES-256)")
                .setMessage("Encrypt this PDF 100% offline with a password:")
                .setView(input)
                .setPositiveButton("Protect") { _, _ ->
                    val pw = input.text.toString()
                    if (pw.isEmpty()) return@setPositiveButton
                    pendingToolAction = { destUri ->
                        Toast.makeText(this, "Encrypting PDF with AES-256…", Toast.LENGTH_SHORT).show()
                        bgExecutor.execute {
                            try {
                                MobilePdfTools.protectPdf(this, srcUri, destUri, userPassword = pw)
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, "Saved AES-256 encrypted PDF!", Toast.LENGTH_LONG).show()
                                    OfflinePdfActivity.launch(this, destUri)
                                }
                            } catch (e: Exception) {
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, "Protect failed: ${e.message}", Toast.LENGTH_LONG).show()
                                }
                            }
                        }
                    }
                    createToolOutputLauncher.launch("ZPDF_Protected_${System.currentTimeMillis() / 1000}.pdf")
                }
                .setNegativeButton("Cancel", null)
                .show()
        }

    private val pickOcrPdfLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { srcUri ->
            if (srcUri == null) return@registerForActivityResult
            pendingToolAction = { destUri ->
                Toast.makeText(this, "Running on-device OCR (100% offline)…", Toast.LENGTH_LONG).show()
                bgExecutor.execute {
                    try {
                        val (pages, lines) = OfflineOcrEngine.ocrPdfToSearchablePdf(this, srcUri, destUri)
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(
                                this,
                                "Searchable PDF saved ($pages pages, $lines OCR lines)!",
                                Toast.LENGTH_LONG
                            ).show()
                            OfflinePdfActivity.launch(this, destUri)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(this, "OCR failed: ${e.message}", Toast.LENGTH_LONG).show()
                        }
                    }
                }
            }
            createToolOutputLauncher.launch("ZPDF_Searchable_${System.currentTimeMillis() / 1000}.pdf")
        }

    private val pickWatermarkPdfLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { srcUri ->
            if (srcUri == null) return@registerForActivityResult
            val input = EditText(this).apply {
                hint = "CONFIDENTIAL"
                setText("CONFIDENTIAL")
            }
            AlertDialog.Builder(this)
                .setTitle("Add Diagonal Watermark")
                .setMessage("Stamp a translucent watermark across every page offline:")
                .setView(input)
                .setPositiveButton("Apply") { _, _ ->
                    val label = input.text.toString().trim()
                    if (label.isEmpty()) return@setPositiveButton
                    pendingToolAction = { destUri ->
                        Toast.makeText(this, "Applying watermark offline…", Toast.LENGTH_SHORT).show()
                        bgExecutor.execute {
                            try {
                                val pages = MobilePdfTools.watermarkPdf(this, srcUri, destUri, label)
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, "Watermarked $pages page(s)!", Toast.LENGTH_LONG).show()
                                    OfflinePdfActivity.launch(this, destUri)
                                }
                            } catch (e: Exception) {
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, "Watermark failed: ${e.message}", Toast.LENGTH_LONG).show()
                                }
                            }
                        }
                    }
                    createToolOutputLauncher.launch("ZPDF_Watermarked_${System.currentTimeMillis() / 1000}.pdf")
                }
                .setNegativeButton("Cancel", null)
                .show()
        }

    private val mlKitScanLauncher =
        registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
            if (result.resultCode != RESULT_OK || result.data == null) return@registerForActivityResult
            val scanResult = GmsDocumentScanningResult.fromActivityResultIntent(result.data) ?: return@registerForActivityResult
            val pdfUri = scanResult.pdf?.uri ?: return@registerForActivityResult
            val pageCount = scanResult.pdf?.pageCount ?: 1
            Toast.makeText(this, "Saving $pageCount-page neural scan…", Toast.LENGTH_SHORT).show()
            bgExecutor.execute {
                try {
                    val scanDir = File(filesDir, "scans").apply { mkdirs() }
                    val outFile = File(scanDir, "ZPDF_Scan_${System.currentTimeMillis() / 1000}.pdf")
                    contentResolver.openInputStream(pdfUri)?.use { input ->
                        outFile.outputStream().use { output -> input.copyTo(output, bufferSize = 65536) }
                    } ?: throw IllegalStateException("Cannot read scanned PDF")
                    val persistedUri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", outFile)
                    val desktopUrl = savedServerUrl()
                    var beamed = false
                    if (desktopUrl != null && CompanionSync.isAutoBeamScansEnabled(this)) {
                        try {
                            CompanionSync.sendFileToDesktop(this, desktopUrl, persistedUri)
                            beamed = true
                        } catch (_: Exception) {
                            // Desktop offline; local scan is still saved
                        }
                    }
                    runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                        val msg = if (beamed) {
                            "Saved $pageCount-page scan & beamed to ZPDF Desktop!"
                        } else {
                            "Saved $pageCount-page scanned PDF!"
                        }
                        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
                        OfflinePdfActivity.launch(this, persistedUri)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, "Save scan failed: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

    private fun launchNeuralDocumentScanner() {
        try {
            val options = GmsDocumentScannerOptions.Builder()
                .setGalleryImportAllowed(true)
                .setPageLimit(50)
                .setResultFormats(GmsDocumentScannerOptions.RESULT_FORMAT_PDF)
                .setScannerMode(GmsDocumentScannerOptions.SCANNER_MODE_FULL)
                .build()
            GmsDocumentScanning.getClient(options)
                .getStartScanIntent(this)
                .addOnSuccessListener { intentSender ->
                    try {
                        mlKitScanLauncher.launch(IntentSenderRequest.Builder(intentSender).build())
                    } catch (_: Exception) {
                        CameraScannerActivity.launch(this)
                    }
                }
                .addOnFailureListener {
                    // Graceful zero-GMS fallback (GrapheneOS / LineageOS / offline devices without Play Services)
                    CameraScannerActivity.launch(this)
                }
        } catch (_: Exception) {
            CameraScannerActivity.launch(this)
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
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                promptServerUrl()
            }
        }

        @JavascriptInterface
        fun retryConnection() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                val url = savedServerUrl()
                if (url.isNullOrBlank()) promptServerUrl() else probeAndConnect(url, userInitiated = true)
            }
        }

        @JavascriptInterface
        fun openOfflineReader() {
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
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
            contentDescription = "Open ZPDF Desktop Companion Hub"
            setOnClickListener {
                showDesktopHubSheet()
            }
            setOnLongClickListener {
                promptServerUrl()
                true
            }
        }
        val settingsBtn = UiTokens.iconButton(
            this,
            iconRes = R.drawable.ic_zpdf_settings,
            contentDesc = "App Settings, Updates and About",
            fillHex = UiTokens.SURFACE_CARD,
            sizeDp = 44,
            iconPaddingDp = 10,
        ) { showAppSettingsSheet() }

        header.addView(logoBadge)
        header.addView(headerTitles)
        header.addView(toolsPill)
        header.addView(lanStatusPill)
        header.addView(settingsBtn)

        // Update Available Banner (hidden unless newer APK found on ZPDF-releases)
        updateBanner = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.SURFACE_CARD, 12, UiTokens.ACCENT_GREEN)
            setPadding(dp(14), dp(10), dp(10), dp(10))
            visibility = View.GONE
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(16), 0, dp(16), dp(8)) }
        }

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
        homeContainer.addView(updateBanner)
        homeContainer.addView(lanBanner)
        homeContainer.addView(searchInput)
        homeContainer.addView(chipsRow)
        homeContainer.addView(emptyStateCard)
        homeContainer.addView(recentsRecycler)

        // Extended FAB ("Open File") — 52dp height, tactile RippleDrawable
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
            setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
        }
        webView = WebView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
        }
        setupWebView()
        val backHomeChip = UiTokens.iconTextPill(
            this,
            iconRes = R.drawable.ic_zpdf_back,
            label = "Library",
            fillHex = UiTokens.SURFACE_FLOATING,
            textHex = UiTokens.TEXT_PRIMARY,
            strokeHex = UiTokens.BORDER_STRONG,
            minHeightDp = 44,
        ) { showHomeScreen(null) }.apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.START
            ).apply { setMargins(dp(12), 0, 0, dp(16)) }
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

        // Handle zpdf://pair?url=... QR / deep-link pairing or local file VIEW intents
        if (intent?.action == Intent.ACTION_VIEW && intent.data != null) {
            if (tryHandlePairDeepLink(intent.data!!)) return
            OfflinePdfActivity.launch(this, intent.data)
            return
        }

        // Quiet background update check (24h cooldown, non-blocking, zero telemetry)
        if (UpdateChecker.shouldAutoCheckNow(this)) {
            checkUpdatesAsync(showToastIfUpToDate = false)
        }
    }

    private fun tryHandlePairDeepLink(uri: Uri): Boolean {
        if (uri.scheme == "zpdf" && uri.host == "pair") {
            val parsed = PairedComputersStore.parsePairingPayload(uri.toString())
            if (parsed != null) {
                val (normUrl, name) = parsed
                val displayHost = CompanionSync.parseBaseAndToken(normUrl).first
                AlertDialog.Builder(this)
                    .setTitle("Pair ZPDF Desktop?")
                    .setMessage("Allow ZPDF to pair with \"$name\" ($displayHost) on your local Wi-Fi?")
                    .setPositiveButton("Pair") { _, _ ->
                        val saved = PairedComputersStore.upsert(this, normUrl, name)
                        showHomeScreen("Paired with ${saved.name} via QR link!")
                        showDesktopHubSheet()
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
                return true
            }
            Toast.makeText(this, "Blocked pairing link: only local Wi-Fi addresses are allowed.", Toast.LENGTH_LONG).show()
            return true
        }
        return false
    }

    override fun onResume() {
        super.onResume()
        refreshLibrary()
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        if (intent.action == Intent.ACTION_VIEW && intent.data != null) {
            if (tryHandlePairDeepLink(intent.data!!)) return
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
            allowContentAccess = false
            builtInZoomControls = true
            displayZoomControls = false
            useWideViewPort = true
            loadWithOverviewMode = true
        }
        webView.addJavascriptInterface(ZpdfAndroidBridge(), "ZpdfAndroid")
        webView.setDownloadListener { dlUrl, _, _, _, _ ->
            try {
                val parsed = Uri.parse(dlUrl)
                val scheme = (parsed.scheme ?: "").lowercase()
                if (scheme == "http" || scheme == "https") {
                    startActivity(Intent(Intent.ACTION_VIEW, parsed))
                }
            } catch (_: Exception) {}
        }
        webView.webViewClient = object : WebViewClient() {
            override fun shouldOverrideUrlLoading(view: WebView?, request: WebResourceRequest?): Boolean {
                val url = request?.url ?: return true
                val activeUrl = savedServerUrl()
                if (activeUrl != null && PairedComputersStore.isSameOrigin(url.toString(), activeUrl)) {
                    return false
                }
                val scheme = (url.scheme ?: "").lowercase()
                if (scheme == "http" || scheme == "https") {
                    try { startActivity(Intent(Intent.ACTION_VIEW, url)) } catch (_: Exception) {}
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

    private fun companionPrefs() = getSharedPreferences(COMPANION_PREFS_NAME, Context.MODE_PRIVATE)

    private fun savedServerUrl(): String? {
        val active = PairedComputersStore.getActive(this)?.url?.trim()
        if (!active.isNullOrBlank() && active != LEGACY_EMULATOR_URL) return active
        val legacyPrefs = getPreferences(Context.MODE_PRIVATE)
        val legacy = legacyPrefs.getString(KEY_SERVER_URL, null)?.trim()
        if (!legacy.isNullOrBlank() && legacy != LEGACY_EMULATOR_URL) {
            legacyPrefs.edit().remove(KEY_SERVER_URL).apply()
            val parsed = PairedComputersStore.parsePairingPayload(legacy)
            if (parsed != null) {
                return PairedComputersStore.upsert(this, parsed.first, parsed.second).url
            }
        }
        return null
    }

    private fun saveServerUrl(url: String?, name: String? = null) {
        if (url.isNullOrBlank()) {
            PairedComputersStore.getActive(this)?.let { PairedComputersStore.remove(this, it.id) }
            getPreferences(Context.MODE_PRIVATE).edit().remove(KEY_SERVER_URL).apply()
        } else {
            val parsed = PairedComputersStore.parsePairingPayload(url) ?: return
            val saved = PairedComputersStore.upsert(this, parsed.first, name ?: parsed.second)
            getPreferences(Context.MODE_PRIVATE).edit().putString(KEY_SERVER_URL, saved.url).apply()
        }
    }

    private fun showDesktopHubSheet() {
        val sheet = BottomSheetDialog(this)
        val scroll = ScrollView(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(dp(20), dp(16), dp(20), dp(28))
        }
        container.addView(View(this).apply {
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, dp(14))
            }
        })
        container.addView(TextView(this).apply {
            text = "Desktop Companion Hub"
            textSize = 18.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, dp(4))
        })
        val activePc = PairedComputersStore.getActive(this)
        val pairedPcs = PairedComputersStore.list(this)
        val currentUrl = activePc?.url ?: savedServerUrl()
        container.addView(TextView(this).apply {
            text = if (activePc != null) {
                "Active PC: ${activePc.name} (${activePc.displayHost}) · ${pairedPcs.size} paired"
            } else if (currentUrl != null) {
                "Paired: ${CompanionSync.parseBaseAndToken(currentUrl).first}"
            } else {
                "Scan QR code or auto-discover ZPDF Desktop on Wi-Fi. Pair unlimited computers."
            }
            textSize = 13f
            setTextColor(UiTokens.color(if (currentUrl != null) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY))
            setPadding(0, 0, 0, dp(12))
        })

        // Primary Pairing Row: Scan QR Code + Add PC Manually
        val pairRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(10)) }
        }
        pairRow.addView(TextView(this).apply {
            text = "Scan QR Code"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(46)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.BRAND_PRIMARY, 10)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.3f).apply {
                setMargins(0, 0, dp(6), 0)
            }
            setOnClickListener {
                sheet.dismiss()
                qrPairLauncher.launch(Intent(this@MainActivity, QrPairScannerActivity::class.java))
            }
        })
        pairRow.addView(TextView(this).apply {
            text = "+ Add PC URL"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(46)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(4), 0, 0, 0)
            }
            setOnClickListener {
                sheet.dismiss()
                promptServerUrl(prefillUrl = "")
            }
        })
        container.addView(pairRow)

        // Multi-Computer Switcher List (unlimited paired PCs)
        if (pairedPcs.isNotEmpty()) {
            container.addView(TextView(this).apply {
                text = "PAIRED COMPUTERS (${pairedPcs.size}) · TAP TO SWITCH"
                textSize = 11.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                setPadding(0, dp(4), 0, dp(6))
            })
            for (pc in pairedPcs) {
                val isActive = activePc?.id == pc.id
                val row = LinearLayout(this).apply {
                    orientation = LinearLayout.HORIZONTAL
                    gravity = Gravity.CENTER_VERTICAL
                    background = UiTokens.rippleBg(
                        this@MainActivity,
                        UiTokens.SURFACE_ELEVATED,
                        12,
                        if (isActive) UiTokens.ACCENT_GREEN else UiTokens.BORDER_SUBTLE
                    )
                    setPadding(dp(12), dp(10), dp(10), dp(10))
                    layoutParams = LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT,
                        LinearLayout.LayoutParams.WRAP_CONTENT
                    ).apply { setMargins(0, dp(3), 0, dp(3)) }
                    setOnClickListener {
                        if (!isActive) {
                            PairedComputersStore.setActive(this@MainActivity, pc.id)
                            showHomeScreen("Switched active PC to ${pc.name}")
                            sheet.dismiss()
                            showDesktopHubSheet()
                        }
                    }
                }
                val infoCol = LinearLayout(this).apply {
                    orientation = LinearLayout.VERTICAL
                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                }
                infoCol.addView(TextView(this).apply {
                    text = if (isActive) "${pc.name}  •  Active" else pc.name
                    textSize = 14f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(if (isActive) UiTokens.ACCENT_GREEN else UiTokens.TEXT_PRIMARY))
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                infoCol.addView(TextView(this).apply {
                    text = pc.displayHost
                    textSize = 12f
                    setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                    maxLines = 1
                    ellipsize = TextUtils.TruncateAt.END
                })
                val renameBtn = TextView(this).apply {
                    text = "Rename"
                    textSize = 11.5f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                    setPadding(dp(8), dp(6), dp(8), dp(6))
                    setOnClickListener {
                        val nameInput = EditText(this@MainActivity).apply {
                            setText(pc.name)
                            selectAll()
                        }
                        AlertDialog.Builder(this@MainActivity)
                            .setTitle("Rename Computer")
                            .setView(nameInput)
                            .setPositiveButton("Save") { _, _ ->
                                val n = nameInput.text.toString().trim()
                                if (n.isNotEmpty()) {
                                    PairedComputersStore.rename(this@MainActivity, pc.id, n)
                                    sheet.dismiss()
                                    showDesktopHubSheet()
                                }
                            }
                            .setNegativeButton("Cancel", null)
                            .show()
                    }
                }
                val forgetBtn = TextView(this).apply {
                    text = "Remove"
                    textSize = 11.5f
                    setTypeface(null, Typeface.BOLD)
                    setTextColor(UiTokens.color("#EF4444"))
                    setPadding(dp(8), dp(6), dp(6), dp(6))
                    setOnClickListener {
                        PairedComputersStore.remove(this@MainActivity, pc.id)
                        showHomeScreen("Removed ${pc.name}")
                        sheet.dismiss()
                        showDesktopHubSheet()
                    }
                }
                row.addView(infoCol)
                row.addView(renameBtn)
                row.addView(forgetBtn)
                container.addView(row)
            }
        }

        // Action row: Beam Local File + Open Web Companion
        val quickRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, dp(10), 0, dp(10)) }
        }
        quickRow.addView(TextView(this).apply {
            text = "Send File to PC"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.ACCENT_GREEN, 10)
            setPadding(dp(10), dp(10), dp(10), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, dp(6), 0)
            }
            setOnClickListener {
                if (savedServerUrl() == null) {
                    Toast.makeText(this@MainActivity, "Pair a ZPDF Desktop PC first.", Toast.LENGTH_SHORT).show()
                } else {
                    sheet.dismiss()
                    sendToDesktopLauncher.launch(OfflinePdfActivity.SUPPORTED_MIMES)
                }
            }
        })
        quickRow.addView(TextView(this).apply {
            text = "Web Companion"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
            setPadding(dp(10), dp(10), dp(10), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(dp(4), 0, 0, 0)
            }
            setOnClickListener {
                sheet.dismiss()
                val u = savedServerUrl()
                if (u.isNullOrBlank()) promptServerUrl() else probeAndConnect(u, userInitiated = true)
            }
        })
        container.addView(quickRow)

        if (currentUrl != null) {
            container.addView(TextView(this).apply {
                text = "Sync Progress, Favorites & Bookmarks with Desktop"
                textSize = 13f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(UiTokens.ACCENT_GREEN))
                gravity = Gravity.CENTER
                minimumHeight = dp(44)
                background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.ACCENT_GREEN)
                setPadding(dp(12), dp(10), dp(12), dp(10))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, 0, 0, dp(8)) }
                setOnClickListener {
                    Toast.makeText(this@MainActivity, "Syncing progress & bookmarks with Desktop…", Toast.LENGTH_SHORT).show()
                    bgExecutor.execute {
                        try {
                            val updated = CompanionSync.syncReadingProgress(this@MainActivity, currentUrl)
                            runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                                refreshLibrary()
                                Toast.makeText(
                                    this@MainActivity,
                                    if (updated > 0) "Synced $updated book(s) from Desktop!" else "Progress & bookmarks are up to date!",
                                    Toast.LENGTH_SHORT
                                ).show()
                            }
                        } catch (e: Exception) {
                            runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                                Toast.makeText(this@MainActivity, "Sync failed: ${e.message}", Toast.LENGTH_LONG).show()
                            }
                        }
                    }
                }
            })

            container.addView(TextView(this).apply {
                var beamOn = CompanionSync.isAutoBeamScansEnabled(this@MainActivity)
                fun syncBeamUi() {
                    text = if (beamOn) {
                        "Auto-Beam Phone Scans to Desktop: ON"
                    } else {
                        "Auto-Beam Phone Scans to Desktop: OFF"
                    }
                    setTextColor(UiTokens.color(if (beamOn) UiTokens.BRAND_SOFT else UiTokens.TEXT_SECONDARY))
                }
                syncBeamUi()
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                gravity = Gravity.CENTER
                minimumHeight = dp(42)
                background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                setPadding(dp(12), dp(8), dp(12), dp(8))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, 0, 0, dp(12)) }
                setOnClickListener {
                    beamOn = !beamOn
                    CompanionSync.setAutoBeamScansEnabled(this@MainActivity, beamOn)
                    syncBeamUi()
                }
            })
        }

        // Section 1: Auto-Find Desktop on Wi-Fi (UDP Discovery)
        container.addView(TextView(this).apply {
            text = "DISCOVERED ON LOCAL WI-FI"
            textSize = 11.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
            setPadding(0, dp(4), 0, dp(6))
        })
        val discoveredBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, 0, dp(12)) }
        }
        discoveredBox.addView(TextView(this).apply {
            text = "Scanning local Wi-Fi for ZPDF Desktop…"
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(dp(4), dp(6), dp(4), dp(6))
        })
        container.addView(discoveredBox)

        // Section 2: Open Desktop Tabs & Bookshelf Library (Pull Offline)
        val openTabsBox = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
        }
        if (currentUrl != null) {
            container.addView(TextView(this).apply {
                text = "DESKTOP TABS & BOOKSHELF (TAP TO PULL OFFLINE)"
                textSize = 11.5f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                setPadding(0, dp(4), 0, dp(6))
            })
            openTabsBox.addView(TextView(this).apply {
                text = "Loading open tabs & Bookshelf from Desktop…"
                textSize = 13f
                setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                setPadding(dp(4), dp(6), dp(4), dp(6))
            })
            container.addView(openTabsBox)
        }

        scroll.addView(container)
        sheet.setContentView(scroll)
        sheet.show()

        // Run UDP LAN Auto-Discovery in background
        bgExecutor.execute {
            val found = CompanionSync.discoverDesktops(timeoutMs = 750)
            runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                if (!sheet.isShowing) return@runOnUiThread
                discoveredBox.removeAllViews()
                if (found.isEmpty()) {
                    discoveredBox.addView(TextView(this).apply {
                        text = "No ZPDF Desktop found on Wi-Fi. Enable LAN Companion in ZPDF Desktop, or tap Edit URL."
                        textSize = 12.5f
                        setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                        background = UiTokens.shapeBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                        setPadding(dp(12), dp(10), dp(12), dp(10))
                    })
                } else {
                    for (pc in found) {
                        val card = LinearLayout(this).apply {
                            orientation = LinearLayout.VERTICAL
                            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.ACCENT_GREEN)
                            setPadding(dp(14), dp(12), dp(14), dp(12))
                            layoutParams = LinearLayout.LayoutParams(
                                LinearLayout.LayoutParams.MATCH_PARENT,
                                LinearLayout.LayoutParams.WRAP_CONTENT
                            ).apply { setMargins(0, dp(4), 0, dp(4)) }
                            setOnClickListener {
                                sheet.dismiss()
                                promptServerUrl(prefillUrl = pc.baseUrl, prefillName = pc.name)
                            }
                        }
                        card.addView(TextView(this).apply {
                            text = "${pc.name}  (v${pc.version.ifBlank { "LAN" }})"
                            textSize = 14.5f
                            setTypeface(null, Typeface.BOLD)
                            setTextColor(UiTokens.color(UiTokens.ACCENT_GREEN))
                        })
                        card.addView(TextView(this).apply {
                            text = "${pc.baseUrl} · Tap to pair"
                            textSize = 12.5f
                            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                            setPadding(0, dp(2), 0, 0)
                        })
                        discoveredBox.addView(card)
                    }
                }
            }
        }

        // Fetch live open Desktop tabs if paired
        if (currentUrl != null) {
            bgExecutor.execute {
                val filesResult = try {
                    Result.success(CompanionSync.fetchDesktopFiles(currentUrl))
                } catch (e: Exception) {
                    Result.failure(e)
                }
                runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                    if (!sheet.isShowing) return@runOnUiThread
                    openTabsBox.removeAllViews()
                    filesResult.onFailure { err ->
                        openTabsBox.addView(TextView(this).apply {
                            text = "Desktop unreachable (${err.message ?: "offline"})."
                            textSize = 12.5f
                            setTextColor(UiTokens.color(UiTokens.ACCENT_AMBER))
                            background = UiTokens.shapeBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
                            setPadding(dp(12), dp(10), dp(12), dp(10))
                        })
                    }.onSuccess { files ->
                        if (files.isEmpty()) {
                            openTabsBox.addView(TextView(this).apply {
                                text = "No open tabs on Desktop right now."
                                textSize = 12.5f
                                setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
                                setPadding(dp(4), dp(6), dp(4), dp(6))
                            })
                        } else {
                            for (f in files) {
                                val sizeStr = if (f.sizeBytes > 0) String.format("%.1f MB", f.sizeBytes / (1024.0 * 1024.0)) else "PDF"
                                val row = LinearLayout(this).apply {
                                    orientation = LinearLayout.HORIZONTAL
                                    gravity = Gravity.CENTER_VERTICAL
                                    background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
                                    setPadding(dp(14), dp(12), dp(14), dp(12))
                                    layoutParams = LinearLayout.LayoutParams(
                                        LinearLayout.LayoutParams.MATCH_PARENT,
                                        LinearLayout.LayoutParams.WRAP_CONTENT
                                    ).apply { setMargins(0, dp(4), 0, dp(4)) }
                                    setOnClickListener {
                                        Toast.makeText(this@MainActivity, "Pulling ${f.name} for offline reading…", Toast.LENGTH_SHORT).show()
                                        sheet.dismiss()
                                        bgExecutor.execute {
                                            try {
                                                val localUri = CompanionSync.pullDesktopFile(this@MainActivity, currentUrl, f)
                                                runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                                                    Toast.makeText(this@MainActivity, "Saved ${f.name} offline!", Toast.LENGTH_SHORT).show()
                                                    OfflinePdfActivity.launch(this@MainActivity, localUri)
                                                }
                                            } catch (e: Exception) {
                                                runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                                                    Toast.makeText(this@MainActivity, "Pull failed: ${e.message}", Toast.LENGTH_LONG).show()
                                                }
                                            }
                                        }
                                    }
                                }
                                val col = LinearLayout(this).apply {
                                    orientation = LinearLayout.VERTICAL
                                    layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
                                }
                                col.addView(TextView(this).apply {
                                    text = f.name
                                    textSize = 14f
                                    setTypeface(null, Typeface.BOLD)
                                    setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
                                    maxLines = 1
                                    ellipsize = TextUtils.TruncateAt.END
                                })
                                col.addView(TextView(this).apply {
                                    text = "$sizeStr · Pull to phone"
                                    textSize = 12f
                                    setTextColor(UiTokens.color(UiTokens.ACCENT_BLUE))
                                })
                                row.addView(col)
                                openTabsBox.addView(row)
                            }
                        }
                    }
                }
            }
        }
    }

    private fun sendUriToDesktop(uri: Uri) {
        val url = savedServerUrl()
        if (url.isNullOrBlank()) {
            Toast.makeText(this, "Pair a ZPDF Desktop PC first (tap Desktop in the header).", Toast.LENGTH_LONG).show()
            showDesktopHubSheet()
            return
        }
        Toast.makeText(this, "Sending file to ZPDF Desktop…", Toast.LENGTH_SHORT).show()
        bgExecutor.execute {
            try {
                val sentName = CompanionSync.sendFileToDesktop(this, url, uri)
                runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, "Opened \"$sentName\" on ZPDF Desktop!", Toast.LENGTH_LONG).show()
                }
            } catch (e: Exception) {
                runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, "Send to Desktop failed: ${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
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
        val parsed = try { Uri.parse(url.trim()) } catch (_: Exception) { null }
        val scheme = (parsed?.scheme ?: "").lowercase()
        if (parsed == null || (scheme != "http" && scheme != "https") || !PairedComputersStore.isPrivateLanHost(parsed.host)) {
            showHomeScreen("Blocked connection: ZPDF Companion only connects to local Wi-Fi computers.")
            return
        }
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
                    instanceFollowRedirects = false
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
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(dp(20), dp(16), dp(20), dp(24))
        }
        container.addView(View(this).apply {
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, dp(14))
            }
        })
        container.addView(TextView(this).apply {
            text = "Offline PDF Tools"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, dp(4))
        })
        container.addView(TextView(this).apply {
            text = "100% on-device — zero uploads, works in Airplane Mode."
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            setPadding(0, 0, 0, dp(14))
        })

        fun addToolCard(iconRes: Int, title: String, subtitle: String, accentHex: String, onClick: () -> Unit) {
            val card = LinearLayout(this).apply {
                orientation = LinearLayout.HORIZONTAL
                gravity = Gravity.CENTER_VERTICAL
                background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 14, UiTokens.BORDER_SUBTLE)
                setPadding(dp(14), dp(14), dp(14), dp(14))
                layoutParams = LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT
                ).apply { setMargins(0, dp(5), 0, dp(5)) }
                setOnClickListener {
                    sheet.dismiss()
                    onClick()
                }
            }
            card.addView(ImageView(this).apply {
                setImageResource(iconRes)
                imageTintList = ColorStateList.valueOf(UiTokens.color(accentHex))
                importantForAccessibility = View.IMPORTANT_FOR_ACCESSIBILITY_NO
                layoutParams = LinearLayout.LayoutParams(dp(24), dp(24)).apply { setMargins(0, 0, dp(14), 0) }
            })
            val col = LinearLayout(this).apply {
                orientation = LinearLayout.VERTICAL
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            }
            col.addView(TextView(this).apply {
                text = title
                textSize = 15f
                setTypeface(null, Typeface.BOLD)
                setTextColor(UiTokens.color(accentHex))
            })
            col.addView(TextView(this).apply {
                text = subtitle
                textSize = 12.5f
                setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
                setPadding(0, dp(2), 0, 0)
            })
            card.addView(col)
            container.addView(card)
        }

        addToolCard(
            R.drawable.ic_zpdf_camera,
            "Pro Neural Document Scanner",
            "On-device AI edge detection, Auto-Snap, shadow/finger removal & multi-page PDF",
            UiTokens.BRAND_SOFT
        ) {
            launchNeuralDocumentScanner()
        }
        addToolCard(
            R.drawable.ic_zpdf_camera,
            "Built-In Offline Scanner (Zero-GMS)",
            "CameraX live edges, Auto-Snap, 2.5x magnifier crop & shadow-free B&W filters",
            UiTokens.ACCENT_BLUE
        ) {
            CameraScannerActivity.launch(this)
        }
        addToolCard(
            R.drawable.ic_zpdf_grid,
            "Photos to PDF",
            "Combine multiple gallery images into a single PDF",
            UiTokens.ACCENT_BLUE
        ) {
            pickImagesLauncher.launch("image/*")
        }
        addToolCard(
            R.drawable.ic_zpdf_tools,
            "Merge PDFs",
            "Combine 2 or more PDF files into one document",
            UiTokens.ACCENT_GREEN
        ) {
            pickMergePdfsLauncher.launch(arrayOf("application/pdf"))
        }
        addToolCard(
            R.drawable.ic_zpdf_edit,
            "Split / Extract Pages",
            "Extract specific pages (e.g. 1-3, 5) into a new PDF",
            UiTokens.ACCENT_AMBER
        ) {
            pickSplitPdfLauncher.launch(arrayOf("application/pdf"))
        }
        addToolCard(
            R.drawable.ic_zpdf_tools,
            "Compress / Shrink PDF",
            "Reduce PDF file size 100% offline by optimizing images",
            UiTokens.ACCENT_GREEN
        ) {
            pickCompressPdfLauncher.launch(arrayOf("application/pdf"))
        }
        addToolCard(
            R.drawable.ic_zpdf_settings,
            "Password-Protect PDF (AES-256)",
            "Encrypt any PDF with a strong password on-device",
            UiTokens.BRAND_SOFT
        ) {
            pickProtectPdfLauncher.launch(arrayOf("application/pdf"))
        }
        addToolCard(
            R.drawable.ic_zpdf_search,
            "Make Searchable (On-Device OCR)",
            "Embed invisible selectable text layer into scanned PDFs 100% offline",
            UiTokens.ACCENT_GREEN
        ) {
            pickOcrPdfLauncher.launch(arrayOf("application/pdf"))
        }
        addToolCard(
            R.drawable.ic_zpdf_edit,
            "Add Diagonal Watermark",
            "Stamp CONFIDENTIAL / DRAFT watermark across all pages offline",
            UiTokens.ACCENT_AMBER
        ) {
            pickWatermarkPdfLauncher.launch(arrayOf("application/pdf"))
        }

        val scroll = ScrollView(this).apply { addView(container) }
        sheet.setContentView(scroll)
        sheet.show()
    }

    private fun checkUpdatesAsync(showToastIfUpToDate: Boolean, onDone: ((UpdateInfo?) -> Unit)? = null) {
        bgExecutor.execute {
            val info = UpdateChecker.checkLatest(this)
            runOnUiThread {
                if (isFinishing || isDestroyed) return@runOnUiThread
                latestUpdateInfo = info
                renderUpdateBanner(info)
                onDone?.invoke(info)
                if (showToastIfUpToDate) {
                    when {
                        info == null -> Toast.makeText(
                            this,
                            "Unable to check updates (offline or GitHub unreachable).",
                            Toast.LENGTH_SHORT
                        ).show()
                        info.isUpdateAvailable -> Toast.makeText(
                            this,
                            "Update available: ZPDF v${info.latestVersion}",
                            Toast.LENGTH_SHORT
                        ).show()
                        else -> Toast.makeText(
                            this,
                            "You are on the latest version (v${info.currentVersion}).",
                            Toast.LENGTH_SHORT
                        ).show()
                    }
                }
            }
        }
    }

    private fun renderUpdateBanner(info: UpdateInfo?) {
        updateBanner.removeAllViews()
        if (info == null || !info.isUpdateAvailable || UpdateChecker.isDismissed(this, info.latestVersion)) {
            updateBanner.visibility = View.GONE
            return
        }
        val textCol = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        textCol.addView(TextView(this).apply {
            text = "Update available: v${info.latestVersion}"
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.ACCENT_GREEN))
        })
        val subText = TextView(this).apply {
            text = "Installed v${info.currentVersion} · Tap to install update"
            textSize = 12f
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
        }
        textCol.addView(subText)
        val dlBtn = TextView(this).apply {
            text = "Update"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(40)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.BRAND_PRIMARY, 10)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            setOnClickListener { downloadAndInstallUpdate(info, subText) }
        }
        val dismissBtn = TextView(this).apply {
            text = "Later"
            textSize = 12.5f
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
            gravity = Gravity.CENTER
            minimumHeight = dp(40)
            setPadding(dp(10), dp(8), dp(6), dp(8))
            setOnClickListener {
                UpdateChecker.dismissVersion(this@MainActivity, info.latestVersion)
                updateBanner.visibility = View.GONE
            }
        }
        updateBanner.addView(textCol)
        updateBanner.addView(dlBtn)
        updateBanner.addView(dismissBtn)
        updateBanner.visibility = View.VISIBLE
    }

    private fun downloadAndInstallUpdate(info: UpdateInfo, statusView: TextView? = null) {
        val url = info.apkDownloadUrl
        if (url.isNullOrBlank()) {
            openExternalUrl(info.releasePageUrl)
            return
        }
        if (isDownloadingUpdate) {
            Toast.makeText(this, "Update download already in progress…", Toast.LENGTH_SHORT).show()
            return
        }
        isDownloadingUpdate = true
        statusView?.text = "Downloading ZPDF v${info.latestVersion}…"
        Toast.makeText(this, "Downloading ZPDF v${info.latestVersion}…", Toast.LENGTH_SHORT).show()
        bgExecutor.execute {
            try {
                val apkFile = UpdateChecker.downloadApk(
                    context = this,
                    downloadUrl = url,
                    version = info.latestVersion,
                    expectedSha256Url = info.apkSha256Url,
                ) { pct ->
                    runOnUiThread {
                        if (!isFinishing && !isDestroyed) {
                            statusView?.text = "Downloading ZPDF v${info.latestVersion}… $pct%"
                        }
                    }
                }
                runOnUiThread {
                    isDownloadingUpdate = false
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    statusView?.text = "Downloaded v${info.latestVersion} · Opening installer…"
                    launchApkInstaller(apkFile)
                }
            } catch (e: SecurityException) {
                runOnUiThread {
                    isDownloadingUpdate = false
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    statusView?.text = "Update verification failed — download blocked."
                    Toast.makeText(
                        this,
                        "Update integrity check failed: ${e.message ?: "checksum mismatch"}",
                        Toast.LENGTH_LONG
                    ).show()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    isDownloadingUpdate = false
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    statusView?.text = "In-app download failed — opening browser…"
                    Toast.makeText(
                        this,
                        "In-app download failed (${e.message ?: "network error"}) — opening browser.",
                        Toast.LENGTH_LONG
                    ).show()
                    openExternalUrl(url)
                }
            }
        }
    }

    private fun launchApkInstaller(apkFile: File) {
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O && !packageManager.canRequestPackageInstalls()) {
                pendingInstallApk = apkFile
                Toast.makeText(
                    this,
                    "Allow ZPDF to install updates, then press Back to continue.",
                    Toast.LENGTH_LONG
                ).show()
                val settingsIntent = Intent(
                    Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
                    Uri.parse("package:$packageName")
                )
                unknownSourcesLauncher.launch(settingsIntent)
                return
            }
            val apkUri = FileProvider.getUriForFile(this, "$packageName.fileprovider", apkFile)
            val installIntent = Intent(Intent.ACTION_VIEW).apply {
                setDataAndType(apkUri, "application/vnd.android.package-archive")
                addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION)
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
            }
            startActivity(installIntent)
        } catch (e: Exception) {
            Toast.makeText(
                this,
                "Unable to launch installer (${e.message ?: "error"}) — opening release page.",
                Toast.LENGTH_LONG
            ).show()
            openExternalUrl(latestUpdateInfo?.apkDownloadUrl ?: UpdateChecker.RELEASES_WEB_URL)
        }
    }

    private fun openExternalUrl(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
        } catch (e: Exception) {
            Toast.makeText(this, "Cannot open link: ${e.message}", Toast.LENGTH_SHORT).show()
        }
    }

    private fun showAppSettingsSheet() {
        val sheet = BottomSheetDialog(this)
        val scroll = ScrollView(this)
        val container = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(UiTokens.color(UiTokens.SURFACE_CARD))
            setPadding(dp(20), dp(16), dp(20), dp(28))
        }
        container.addView(View(this).apply {
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.BORDER_STRONG, 3)
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(4)).apply {
                gravity = Gravity.CENTER_HORIZONTAL
                setMargins(0, 0, 0, dp(14))
            }
        })
        container.addView(TextView(this).apply {
            text = "App Settings & Updates"
            textSize = 18f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            setPadding(0, 0, 0, dp(14))
        })

        fun secHdr(label: String): TextView = TextView(this).apply {
            text = label
            textSize = 12f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
            setPadding(0, dp(10), 0, dp(8))
        }

        // 1. Version & Software Updates Card
        container.addView(secHdr("Software Updates"))
        val curVer = UpdateChecker.currentVersionName(this)
        val updateCard = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            background = UiTokens.shapeBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 14, UiTokens.BORDER_SUBTLE)
            setPadding(dp(14), dp(14), dp(14), dp(14))
        }
        val verTitle = TextView(this).apply {
            text = "ZPDF Android v$curVer"
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
        }
        val verStatus = TextView(this).apply {
            val info = latestUpdateInfo
            text = when {
                info != null && info.isUpdateAvailable -> "Update available: v${info.latestVersion}"
                info != null -> "Up to date (latest: v${info.latestVersion})"
                else -> "Checks GitHub Releases (ZPDF-releases) with zero telemetry."
            }
            textSize = 12.5f
            setTextColor(
                UiTokens.color(
                    if (latestUpdateInfo?.isUpdateAvailable == true) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY
                )
            )
            setPadding(0, dp(4), 0, dp(12))
        }
        val updateBtnsRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
        }
        val releasesBtn = TextView(this).apply {
            text = if (latestUpdateInfo?.isUpdateAvailable == true) "Install Update" else "Releases"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_CARD, 10, UiTokens.BORDER_SUBTLE)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                val info = latestUpdateInfo
                if (info != null && info.isUpdateAvailable) {
                    downloadAndInstallUpdate(info, verStatus)
                } else {
                    openExternalUrl(UpdateChecker.RELEASES_WEB_URL)
                }
            }
        }
        val checkBtn = TextView(this).apply {
            text = "Check for Updates"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.BRAND_PRIMARY, 10)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, dp(8), 0)
            }
            setOnClickListener {
                verStatus.text = "Checking GitHub Releases…"
                checkUpdatesAsync(showToastIfUpToDate = true) { info ->
                    if (!sheet.isShowing) return@checkUpdatesAsync
                    verStatus.text = when {
                        info == null -> "Offline or unreachable — try again when connected."
                        info.isUpdateAvailable -> "Update available: v${info.latestVersion} — tap Install Update!"
                        else -> "Up to date (v${info.currentVersion})."
                    }
                    verStatus.setTextColor(
                        UiTokens.color(
                            if (info?.isUpdateAvailable == true) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY
                        )
                    )
                    releasesBtn.text = if (info?.isUpdateAvailable == true) "Install Update" else "Releases"
                }
            }
        }
        updateBtnsRow.addView(checkBtn)
        updateBtnsRow.addView(releasesBtn)
        updateCard.addView(verTitle)
        updateCard.addView(verStatus)
        updateCard.addView(updateBtnsRow)
        container.addView(updateCard)

        // Auto-check toggle
        val autoCheckToggle = TextView(this).apply {
            var enabled = UpdateChecker.isAutoCheckEnabled(this@MainActivity)
            fun sync() {
                text = if (enabled) "Auto-check for updates daily: ON" else "Auto-check for updates daily: OFF"
                setTextColor(UiTokens.color(if (enabled) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY))
            }
            sync()
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            gravity = Gravity.CENTER_VERTICAL
            minimumHeight = dp(46)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, dp(8), 0, dp(6)) }
            setOnClickListener {
                enabled = !enabled
                UpdateChecker.setAutoCheckEnabled(this@MainActivity, enabled)
                sync()
            }
        }
        container.addView(autoCheckToggle)

        // 2. Default Reader Preferences
        container.addView(secHdr("Default Reader Preferences"))
        val rPrefs = getSharedPreferences("zpdf_reader_prefs", MODE_PRIVATE)
        val modeRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        val curMode = rPrefs.getInt("reading_mode", OfflinePdfActivity.MODE_VERTICAL)
        for ((lbl, mVal) in listOf(
            "Vertical" to OfflinePdfActivity.MODE_VERTICAL,
            "Page Flip" to OfflinePdfActivity.MODE_FLIP_LTR,
            "Manga RTL" to OfflinePdfActivity.MODE_MANGA_RTL,
        )) {
            val active = (curMode == mVal)
            modeRow.addView(TextView(this).apply {
                text = lbl
                textSize = 13f
                gravity = Gravity.CENTER
                minimumHeight = dp(44)
                setTypeface(null, Typeface.BOLD)
                setTextColor(if (active) Color.WHITE else UiTokens.color(UiTokens.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    this@MainActivity,
                    if (active) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_ELEVATED,
                    10,
                    strokeHex = if (active) null else UiTokens.BORDER_SUBTLE
                )
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(dp(3), 0, dp(3), 0)
                }
                setOnClickListener {
                    rPrefs.edit().putInt("reading_mode", mVal).apply()
                    sheet.dismiss()
                    showAppSettingsSheet()
                }
            })
        }
        container.addView(modeRow)

        val themeRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, dp(8), 0, dp(4)) }
        }
        val curTheme = rPrefs.getInt("theme_mode", OfflinePdfActivity.THEME_LIGHT)
        for ((lbl, tVal) in listOf(
            "Light" to OfflinePdfActivity.THEME_LIGHT,
            "Sepia" to OfflinePdfActivity.THEME_SEPIA,
            "Night" to OfflinePdfActivity.THEME_NIGHT,
            "AMOLED" to OfflinePdfActivity.THEME_AMOLED,
        )) {
            val active = (curTheme == tVal)
            themeRow.addView(TextView(this).apply {
                text = lbl
                textSize = 12.5f
                gravity = Gravity.CENTER
                minimumHeight = dp(44)
                setTypeface(null, Typeface.BOLD)
                setTextColor(if (active) Color.WHITE else UiTokens.color(UiTokens.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    this@MainActivity,
                    if (active) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_ELEVATED,
                    10,
                    strokeHex = if (active) null else UiTokens.BORDER_SUBTLE
                )
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(dp(3), 0, dp(3), 0)
                }
                setOnClickListener {
                    rPrefs.edit().putInt("theme_mode", tVal).apply()
                    sheet.dismiss()
                    showAppSettingsSheet()
                }
            })
        }
        container.addView(themeRow)

        // 3. Desktop LAN Companion
        container.addView(secHdr("Desktop LAN Companion"))
        val savedLan = savedServerUrl() ?: "Not configured"
        container.addView(TextView(this).apply {
            text = "Server: $savedLan (tap to edit)"
            textSize = 13f
            setTextColor(UiTokens.color(UiTokens.ACCENT_BLUE))
            minimumHeight = dp(46)
            gravity = Gravity.CENTER_VERTICAL
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            setOnClickListener {
                sheet.dismiss()
                promptServerUrl()
            }
        })

        // 4. Storage & Privacy
        container.addView(secHdr("Storage & Cache"))
        val cacheMb = String.format("%.1f MB", UpdateChecker.computeCacheBytes(this) / (1024.0 * 1024.0))
        val storageRow = LinearLayout(this).apply { orientation = LinearLayout.HORIZONTAL }
        storageRow.addView(TextView(this).apply {
            text = "Clear Cache ($cacheMb)"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                setMargins(0, 0, dp(8), 0)
            }
            setOnClickListener {
                UpdateChecker.clearAppCache(this@MainActivity)
                refreshLibrary()
                Toast.makeText(this@MainActivity, "Cleared temporary cache & thumbnails.", Toast.LENGTH_SHORT).show()
                sheet.dismiss()
            }
        })
        storageRow.addView(TextView(this).apply {
            text = "Clear Recents"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.BRAND_SOFT))
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, UiTokens.SURFACE_ELEVATED, 10, UiTokens.BORDER_SUBTLE)
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener {
                AlertDialog.Builder(this@MainActivity)
                    .setTitle("Clear Recent Library?")
                    .setMessage("This removes items from ZPDF's recent list (your actual files on storage are never deleted).")
                    .setPositiveButton("Clear") { _, _ ->
                        RecentDocsStore.clearAll(this@MainActivity)
                        refreshLibrary()
                        sheet.dismiss()
                    }
                    .setNegativeButton("Cancel", null)
                    .show()
            }
        })
        container.addView(storageRow)

        container.addView(TextView(this).apply {
            text = "ZPDF is 100% offline-first, ad-free, and private. Your documents never leave your device."
            textSize = 12f
            setTextColor(UiTokens.color(UiTokens.TEXT_MUTED))
            gravity = Gravity.CENTER
            setPadding(0, dp(16), 0, 0)
        })

        scroll.addView(container)
        sheet.setContentView(scroll)
        sheet.show()
    }

    private fun launchCameraScanPage() {
        try {
            val scanDir = File(cacheDir, "camera_scans").apply { mkdirs() }
            val photoFile = File(scanDir, "scan_page_${System.nanoTime()}.jpg")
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
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, "Created $pages-page PDF!", Toast.LENGTH_SHORT).show()
                    OfflinePdfActivity.launch(this, destUri)
                }
            } catch (e: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, "Scan to PDF failed: ${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun deliverPdfIntentToWebView(uri: Uri) {
        val expectedOrigin = savedServerUrl() ?: return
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
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    val currentUrl = webView.url
                    if (PairedComputersStore.isSameOrigin(currentUrl, expectedOrigin)) {
                        webView.evaluateJavascript(js, null)
                    }
                }
            } catch (_: Exception) {
            }
        }
    }

    fun promptServerUrl(prefillUrl: String? = null, prefillName: String? = null) {
        val box = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setPadding(dp(20), dp(8), dp(20), dp(4))
        }
        val nameInput = EditText(this).apply {
            hint = "Computer name (e.g. Work PC, Home Mac)"
            setText(prefillName ?: "")
        }
        val urlInput = EditText(this).apply {
            hint = "http://192.168.1.20:8765/#token=..."
            setText(prefillUrl ?: savedServerUrl() ?: "")
        }
        box.addView(nameInput)
        box.addView(urlInput)
        AlertDialog.Builder(this)
            .setTitle("Pair ZPDF Desktop Computer")
            .setMessage("Add a computer to your paired list (unlimited computers supported) or scan its QR code:")
            .setView(box)
            .setPositiveButton("Pair & Activate") { _, _ ->
                val url = urlInput.text.toString().trim()
                val name = nameInput.text.toString().trim().ifEmpty { null }
                val parsed = PairedComputersStore.parsePairingPayload(url)
                if (parsed != null) {
                    val saved = PairedComputersStore.upsert(this, parsed.first, name ?: parsed.second)
                    showHomeScreen("Paired with ${saved.name}.")
                    showDesktopHubSheet()
                } else {
                    Toast.makeText(
                        this,
                        "Enter a private LAN ZPDF URL (e.g. http://192.168.1.20:8765/#token=...).",
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
            .setNeutralButton("Scan QR") { _, _ ->
                qrPairLauncher.launch(Intent(this, QrPairScannerActivity::class.java))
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
                    .setItems(arrayOf("Open", "Send to Desktop", "Toggle Favorite", "Remove from Library")) { _, which ->
                        when (which) {
                            0 -> OfflinePdfActivity.launch(this@MainActivity, Uri.parse(doc.uri))
                            1 -> sendUriToDesktop(Uri.parse(doc.uri))
                            2 -> {
                                RecentDocsStore.toggleFavorite(this@MainActivity, doc.uri)
                                refreshLibrary()
                            }
                            3 -> {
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
        if (::webView.isInitialized) {
            try {
                webView.removeJavascriptInterface("ZpdfAndroid")
                webView.stopLoading()
                webView.destroy()
            } catch (_: Exception) {
            }
        }
        bgExecutor.shutdown()
    }

    companion object {
        const val COMPANION_PREFS_NAME = "zpdf_companion_prefs"
        const val KEY_SERVER_URL = "zpdf_server_url"
        private const val LEGACY_EMULATOR_URL = "http://10.0.2.2:8765/"
        private const val CONNECT_PROBE_TIMEOUT_MS = 2500
        private const val MAX_INTENT_PDF_BYTES = 32 * 1024 * 1024

        private const val FILTER_ALL = "all"
        private const val FILTER_FAV = "fav"
        private const val FILTER_PDF = "pdf"
        private const val FILTER_OTHER = "other"
    }
}
