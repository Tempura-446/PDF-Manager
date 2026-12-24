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
import android.provider.DocumentsContract
import android.provider.OpenableColumns
import android.provider.Settings
import android.text.Editable
import android.text.TextUtils
import android.text.TextWatcher
import android.util.Base64
import android.util.Log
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
class MainActivity : AppCompatActivity(), DesktopHubSheet.Host, OfflineToolsSheet.Host, AppSettingsSheet.Host {
    override val activity: android.app.Activity get() = this

    private lateinit var rootFrame: FrameLayout
    private lateinit var homeContainer: LinearLayout
    private lateinit var companionContainer: FrameLayout
    private var webView: WebView? = null  // made when first connected to a desktop, see desktopView
    private lateinit var lanStatusPill: TextView
    private lateinit var lanBanner: TextView
    private lateinit var updateBanner: LinearLayout
    private lateinit var searchInput: EditText
    private lateinit var chipsRow: LinearLayout
    private lateinit var recentsRecycler: RecyclerView
    private lateinit var emptyStateCard: LinearLayout
    private lateinit var openFab: TextView
    override var latestUpdateInfo: UpdateInfo? = null
    private var pendingInstallApk: File? = null
    @Volatile
    private var isDownloadingUpdate: Boolean = false

    override val bgExecutor = Executors.newFixedThreadPool(3)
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
        registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf"), ::toolOutputChosen)

    internal fun toolOutputChosen(destUri: Uri?) {
        val action = pendingToolAction
        pendingToolAction = null
        if (destUri == null) return
        if (action != null) {
            action(destUri)
            return
        }
        // Android closed the app while the file picker was in front, and the work to do with it.
        Toast.makeText(this, "Android closed ZPDF in the meantime, so no PDF was made. Please start again.", Toast.LENGTH_LONG).show()
        bgExecutor.execute {
            try {
                val empty = contentResolver.openInputStream(destUri)?.use { it.read() } == -1
                if (empty) DocumentsContract.deleteDocument(contentResolver, destUri)
            } catch (_: Exception) {
            }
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
        val narrow = resources.configuration.screenWidthDp < 420  // most phones held upright
        val header = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(if (narrow) 12 else 16), dp(12), dp(if (narrow) 12 else 16), dp(8))
        }
        val logoBadge = ImageView(this).apply {
            setImageResource(R.mipmap.ic_launcher)
            scaleType = ImageView.ScaleType.FIT_CENTER
            contentDescription = "ZPDF"
            layoutParams = LinearLayout.LayoutParams(dp(40), dp(40)).apply { setMargins(0, 0, dp(if (narrow) 8 else 12), 0) }
        }
        val headerTitles = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        headerTitles.addView(TextView(this).apply {
            text = "ZPDF"
            textSize = if (narrow) 17f else 20f
            maxLines = 1
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
        })
        if (!narrow) headerTitles.addView(TextView(this).apply {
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
        shelfAdapter = BookshelfAdapter(
            this,
            dp = { v -> dp(v) },
            onOpen = { uri -> OfflinePdfActivity.launch(this, uri) },
            onSendToDesktop = { uri -> sendUriToDesktop(uri) },
            onLibraryChanged = { refreshLibrary() },
        )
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
                    if (webView?.canGoBack() == true) webView?.goBack() else showHomeScreen(null)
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

    /**
     * The web view that shows the desktop's page, made when it is first needed: the library and the
     * reader open without it. Null (and a message) where Android's WebView is off or being updated.
     */
    private fun desktopView(): WebView? {
        webView?.let { return it }
        return try {
            WebView(this).also { view ->
                view.layoutParams = FrameLayout.LayoutParams(
                    FrameLayout.LayoutParams.MATCH_PARENT,
                    FrameLayout.LayoutParams.MATCH_PARENT
                )
                view.setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
                setupWebView(view)
                companionContainer.addView(view, 0)
                webView = view
            }
        } catch (e: Exception) {
            Log.w("ZPDF", "No WebView", e)
            showHomeScreen("Android System WebView is turned off or being updated. Turn it on or try again in a minute.")
            null
        }
    }

    @SuppressLint("SetJavaScriptEnabled")
    private fun setupWebView(webView: WebView) {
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

    override fun savedServerUrl(): String? {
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

    private fun showDesktopHubSheet() = DesktopHubSheet.show(this)

    override fun openHomeScreen(statusMsg: String?) = showHomeScreen(statusMsg)
    override fun openServerUrlPrompt(prefillUrl: String?, prefillName: String?) = promptServerUrl(prefillUrl, prefillName)
    override fun startUpdateCheck(showToastIfUpToDate: Boolean, onDone: ((UpdateInfo?) -> Unit)?) =
        checkUpdatesAsync(showToastIfUpToDate, onDone)
    override fun installUpdate(info: UpdateInfo, statusTextView: TextView?) =
        downloadAndInstallUpdate(info, statusTextView)

    override fun launchQrPairScanner() {
        qrPairLauncher.launch(Intent(this, QrPairScannerActivity::class.java))
    }

    override fun launchSendToDesktop() {
        sendToDesktopLauncher.launch(OfflinePdfActivity.SUPPORTED_MIMES)
    }

    override fun reopenDesktopHubSheet() = showDesktopHubSheet()

    override fun onNeuralScan() = launchNeuralDocumentScanner()
    override fun onCameraScan() = CameraScannerActivity.launch(this)
    override fun onPhotosToPdf() = pickImagesLauncher.launch("image/*")
    override fun onMergePdfs() = pickMergePdfsLauncher.launch(arrayOf("application/pdf"))
    override fun onSplitPdf() = pickSplitPdfLauncher.launch(arrayOf("application/pdf"))
    override fun onCompressPdf() = pickCompressPdfLauncher.launch(arrayOf("application/pdf"))
    override fun onProtectPdf() = pickProtectPdfLauncher.launch(arrayOf("application/pdf"))
    override fun onOcrPdf() = pickOcrPdfLauncher.launch(arrayOf("application/pdf"))
    override fun onWatermarkPdf() = pickWatermarkPdfLauncher.launch(arrayOf("application/pdf"))

    override fun reopenAppSettingsSheet() = showAppSettingsSheet()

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

    override fun refreshLibrary() {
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

    override fun probeAndConnect(url: String, userInitiated: Boolean) {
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
                val view = if (reachable) desktopView() else null
                if (view != null) {
                    homeContainer.visibility = View.GONE
                    openFab.visibility = View.GONE
                    companionContainer.visibility = View.VISIBLE
                    view.loadUrl(url)
                } else if (!reachable) {
                    showHomeScreen("Could not reach desktop server (timed out). Long-press Desktop LAN to edit URL.")
                }
            }
        }
    }

    private fun showOfflineToolsSheet() = OfflineToolsSheet.show(this)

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
                    expectedSigUrl = info.apkSigUrl,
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

    override fun openExternalUrl(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
        } catch (e: Exception) {
            Toast.makeText(this, "Cannot open link: ${e.message}", Toast.LENGTH_SHORT).show()
        }
    }

    private fun showAppSettingsSheet() = AppSettingsSheet.show(this)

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
                    val view = webView ?: return@runOnUiThread
                    val currentUrl = view.url
                    if (PairedComputersStore.isSameOrigin(currentUrl, expectedOrigin)) {
                        view.evaluateJavascript(js, null)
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

    override fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    override fun onDestroy() {
        super.onDestroy()
        webView?.let { webView ->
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
