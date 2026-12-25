// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.annotation.SuppressLint
import android.app.Dialog
import android.content.Context
import android.content.Intent
import android.content.res.Configuration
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
import androidx.core.os.LocaleListCompat
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import androidx.recyclerview.widget.LinearLayoutManager
import androidx.recyclerview.widget.RecyclerView
import com.google.android.material.bottomsheet.BottomSheetDialog
import com.google.android.material.dialog.MaterialAlertDialogBuilder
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
    private val ui get() = UiTokens.of(this)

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
    private lateinit var backHomeChip: View
    private var builtLook = ""
    private var settingsSheet: Dialog? = null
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
                        getString(R.string.update_allow),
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
                showHomeScreen(getString(R.string.connected_with, saved.name))
                Toast.makeText(this, getString(R.string.connected_with, saved.name), Toast.LENGTH_SHORT).show()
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
        Toast.makeText(this, getString(R.string.scan_lost), Toast.LENGTH_LONG).show()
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
                MaterialAlertDialogBuilder(this)
                    .setTitle(resources.getQuantityString(R.plurals.photographed, scannedPhotoUris.size, scannedPhotoUris.size))
                    .setMessage(getString(R.string.photo_more))
                    .setPositiveButton(getString(R.string.next_page)) { _, _ -> launchCameraScanPage() }
                    .setNeutralButton(getString(R.string.save_pdf)) { _, _ ->
                        val pages = scannedPhotoUris.toList()
                        scannedPhotoUris.clear()
                        pendingToolAction = { destUri -> runImagesToPdf(pages, destUri, enhance = true) }
                        createToolOutputLauncher.launch("ZPDF_Scan_${System.currentTimeMillis() / 1000}.pdf")
                    }
                    .setNegativeButton(getString(R.string.throw_away)) { _, _ -> scannedPhotoUris.clear() }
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
                if (uris.isNotEmpty()) Toast.makeText(this, getString(R.string.merge_two), Toast.LENGTH_SHORT).show()
                return@registerForActivityResult
            }
            pendingToolAction = { destUri ->
                Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
                bgExecutor.execute {
                    try {
                        val n = MobilePdfTools.mergePdfs(this, uris, destUri)
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(this, resources.getQuantityString(R.plurals.merged, n, n), Toast.LENGTH_SHORT).show()
                            OfflinePdfActivity.launch(this, destUri)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(this, getString(R.string.merge_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
                hint = "1-3, 5"
            }
            MaterialAlertDialogBuilder(this)
                .setTitle(getString(R.string.extract_title))
                .setMessage(getString(R.string.extract_ask))
                .setView(UiTokens.inQuestion(input))
                .setPositiveButton(getString(R.string.extract)) { _, _ ->
                    val spec = input.text.toString().trim()
                    if (spec.isEmpty()) return@setPositiveButton
                    pendingToolAction = { destUri ->
                        Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
                        bgExecutor.execute {
                            try {
                                val count = MobilePdfTools.extractPages(this, srcUri, spec, destUri)
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, resources.getQuantityString(R.plurals.extracted, count, count), Toast.LENGTH_SHORT).show()
                                    OfflinePdfActivity.launch(this, destUri)
                                }
                            } catch (e: Exception) {
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, getString(R.string.extract_failed, e.said(this)), Toast.LENGTH_LONG).show()
                                }
                            }
                        }
                    }
                    createToolOutputLauncher.launch("ZPDF_Extract_${System.currentTimeMillis() / 1000}.pdf")
                }
                .setNegativeButton(getString(R.string.cancel), null)
                .show()
        }

    private val pickCompressPdfLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { srcUri ->
            if (srcUri == null) return@registerForActivityResult
            pendingToolAction = { destUri ->
                Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
                bgExecutor.execute {
                    try {
                        val (origB, newB) = MobilePdfTools.compressPdf(this, srcUri, destUri)
                        val savedPct = if (origB > 0) (((origB - newB) * 100) / origB).coerceAtLeast(0) else 0
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(
                                this,
                                getString(R.string.compressed, savedPct),
                                Toast.LENGTH_LONG
                            ).show()
                            OfflinePdfActivity.launch(this, destUri)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(this, getString(R.string.compress_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
                hint = getString(R.string.password_new)
            }
            MaterialAlertDialogBuilder(this)
                .setTitle(getString(R.string.protect_title))
                .setMessage(getString(R.string.protect_ask))
                .setView(UiTokens.inQuestion(input))
                .setPositiveButton(getString(R.string.protect)) { _, _ ->
                    val pw = input.text.toString()
                    if (pw.isEmpty()) return@setPositiveButton
                    pendingToolAction = { destUri ->
                        Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
                        bgExecutor.execute {
                            try {
                                MobilePdfTools.protectPdf(this, srcUri, destUri, userPassword = pw)
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, getString(R.string.protected_done), Toast.LENGTH_LONG).show()
                                    OfflinePdfActivity.launch(this, destUri)
                                }
                            } catch (e: Exception) {
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, getString(R.string.protect_failed, e.said(this)), Toast.LENGTH_LONG).show()
                                }
                            }
                        }
                    }
                    createToolOutputLauncher.launch("ZPDF_Protected_${System.currentTimeMillis() / 1000}.pdf")
                }
                .setNegativeButton(getString(R.string.cancel), null)
                .show()
        }

    private val pickOcrPdfLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { srcUri ->
            if (srcUri == null) return@registerForActivityResult
            pendingToolAction = { destUri ->
                Toast.makeText(this, getString(R.string.recognizing), Toast.LENGTH_LONG).show()
                bgExecutor.execute {
                    try {
                        val (pages, lines) = OfflineOcrEngine.ocrPdfToSearchablePdf(this, srcUri, destUri)
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(
                                this,
                                resources.getQuantityString(R.plurals.searchable_done, pages, pages),
                                Toast.LENGTH_LONG
                            ).show()
                            OfflinePdfActivity.launch(this, destUri)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            Toast.makeText(this, getString(R.string.ocr_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
                hint = getString(R.string.confidential)
                setText(getString(R.string.confidential))
            }
            MaterialAlertDialogBuilder(this)
                .setTitle(getString(R.string.watermark_title))
                .setMessage(getString(R.string.watermark_ask))
                .setView(UiTokens.inQuestion(input))
                .setPositiveButton(getString(R.string.add)) { _, _ ->
                    val label = input.text.toString().trim()
                    if (label.isEmpty()) return@setPositiveButton
                    pendingToolAction = { destUri ->
                        Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
                        bgExecutor.execute {
                            try {
                                val pages = MobilePdfTools.watermarkPdf(this, srcUri, destUri, label)
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, resources.getQuantityString(R.plurals.watermarked, pages, pages), Toast.LENGTH_LONG).show()
                                    OfflinePdfActivity.launch(this, destUri)
                                }
                            } catch (e: Exception) {
                                runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                                    Toast.makeText(this, getString(R.string.watermark_failed, e.said(this)), Toast.LENGTH_LONG).show()
                                }
                            }
                        }
                    }
                    createToolOutputLauncher.launch("ZPDF_Watermarked_${System.currentTimeMillis() / 1000}.pdf")
                }
                .setNegativeButton(getString(R.string.cancel), null)
                .show()
        }

    private val mlKitScanLauncher =
        registerForActivityResult(ActivityResultContracts.StartIntentSenderForResult()) { result ->
            if (result.resultCode != RESULT_OK || result.data == null) return@registerForActivityResult
            val scanResult = GmsDocumentScanningResult.fromActivityResultIntent(result.data) ?: return@registerForActivityResult
            val pdfUri = scanResult.pdf?.uri ?: return@registerForActivityResult
            val pageCount = scanResult.pdf?.pageCount ?: 1
            Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
            bgExecutor.execute {
                try {
                    val scanDir = File(filesDir, "scans").apply { mkdirs() }
                    val outFile = File(scanDir, "ZPDF_Scan_${System.currentTimeMillis() / 1000}.pdf")
                    contentResolver.openInputStream(pdfUri)?.use { input ->
                        outFile.outputStream().use { output -> input.copyTo(output, bufferSize = 65536) }
                    } ?: throw IllegalStateException(getString(R.string.cant_read))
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
                            resources.getQuantityString(R.plurals.scan_saved_sent, pageCount, pageCount)
                        } else {
                            resources.getQuantityString(R.plurals.scan_saved, pageCount, pageCount)
                        }
                        Toast.makeText(this, msg, Toast.LENGTH_SHORT).show()
                        OfflinePdfActivity.launch(this, persistedUri)
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                            if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, getString(R.string.save_failed, e.said(this)), Toast.LENGTH_LONG).show()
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

        rootFrame = FrameLayout(this)
        companionContainer = FrameLayout(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            visibility = View.GONE
        }
        rootFrame.addView(companionContainer)
        buildHome()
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

    /** Everything that isn't the computer's page, in the colours and the language of now. */
    private fun buildHome() {
        builtLook = UiTokens.builtFor(this)
        UiTokens.paintSystemBars(this)
        rootFrame.setBackgroundColor(UiTokens.color(ui.BG_CANVAS))
        companionContainer.setBackgroundColor(UiTokens.color(ui.BG_CANVAS))

        homeContainer = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(UiTokens.color(ui.BG_CANVAS))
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
            ellipsize = TextUtils.TruncateAt.END
            // Beside long button names the badge alone says it, better than "ZP…"
            addOnLayoutChangeListener { _, _, _, _, _, _, _, _, _ ->
                alpha = if ((layout?.getEllipsisCount(0) ?: 0) > 0) 0f else 1f
            }
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
        })
        if (!narrow) headerTitles.addView(TextView(this).apply {
            text = getString(R.string.home_subtitle)
            textSize = 12.5f
            setTextColor(UiTokens.color(ui.TEXT_MUTED))
        })

        val toolsPill = UiTokens.iconTextPill(
            this,
            iconRes = if (narrow) null else R.drawable.ic_zpdf_tools,
            label = getString(R.string.tools),
            fillHex = ui.SURFACE_ELEVATED,
            textHex = ui.TEXT_PRIMARY,
            strokeHex = ui.BORDER_SUBTLE,
            minHeightDp = 44,
        ) { showOfflineToolsSheet() }.apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(0, 0, dp(8), 0) }
        }

        lanStatusPill = TextView(this).apply {
            text = getString(R.string.computer)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            background = UiTokens.rippleBg(this@MainActivity, ui.SURFACE_CARD, 12, ui.BORDER_SUBTLE)
            setPadding(dp(12), dp(8), dp(12), dp(8))
            contentDescription = getString(R.string.computer_say)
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
            contentDesc = getString(R.string.settings),
            fillHex = ui.SURFACE_CARD,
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
            background = UiTokens.shapeBg(this@MainActivity, ui.SURFACE_CARD, 12, ui.ACCENT_GREEN)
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
            setTextColor(UiTokens.color(ui.ACCENT_AMBER))
            background = UiTokens.shapeBg(this@MainActivity, ui.SURFACE_CARD, 12, ui.BORDER_STRONG)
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
            hint = getString(R.string.search_library)
            setHintTextColor(UiTokens.color(ui.TEXT_MUTED))
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            textSize = 14.5f
            isSingleLine = true
            minimumHeight = dp(48)
            contentDescription = getString(R.string.search_library)
            background = UiTokens.shapeBg(this@MainActivity, ui.SURFACE_CARD, 12, ui.BORDER_SUBTLE)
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
            background = UiTokens.shapeBg(this@MainActivity, ui.SURFACE_CARD, 16, ui.BORDER_SUBTLE)
            setPadding(dp(24), dp(28), dp(24), dp(24))
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT
            ).apply { setMargins(dp(16), dp(16), dp(16), dp(16)) }
        }
        emptyStateCard.addView(TextView(this).apply {
            text = getString(R.string.empty_title)
            textSize = 19f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            gravity = Gravity.CENTER
        })
        emptyStateCard.addView(TextView(this).apply {
            text = getString(R.string.empty_text)
            textSize = 14f
            setLineSpacing(4f, 1.25f)
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
            gravity = Gravity.CENTER
            setPadding(0, dp(10), 0, dp(20))
        })
        emptyStateCard.addView(TextView(this).apply {
            text = getString(R.string.open_a_file)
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
            text = getString(R.string.empty_tools)
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@MainActivity, ui.SURFACE_ELEVATED, 12, ui.BORDER_SUBTLE)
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
            text = getString(R.string.open_file_plus)
            textSize = 15f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(52)
            contentDescription = getString(R.string.open_file_say)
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

        backHomeChip = UiTokens.iconTextPill(
            this,
            iconRes = R.drawable.ic_zpdf_back,
            label = getString(R.string.library),
            fillHex = ui.SURFACE_FLOATING,
            textHex = ui.TEXT_PRIMARY,
            strokeHex = ui.BORDER_STRONG,
            minHeightDp = 44,
        ) { showHomeScreen(null) }.apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM or Gravity.START
            ).apply { setMargins(dp(12), 0, 0, dp(16)) }
        }
        companionContainer.addView(backHomeChip)
        rootFrame.addView(homeContainer, 0)
        rootFrame.addView(openFab, 1)
    }

    /** Day or night began, or the language changed: the home screen is built again, the computer's page stays. */
    private fun refreshLook() {
        if (builtLook.isEmpty() || builtLook == UiTokens.builtFor(this)) return
        val atComputer = companionContainer.visibility == View.VISIBLE
        val message = lanBanner.text.takeIf { lanBanner.visibility == View.VISIBLE }?.toString()
        val asked = searchInput.text.toString()
        rootFrame.removeView(homeContainer)
        rootFrame.removeView(openFab)
        companionContainer.removeView(backHomeChip)
        buildHome()
        searchInput.setText(asked)
        renderUpdateBanner(latestUpdateInfo)
        showHomeScreen(message)
        if (atComputer) showComputersPage()
        settingsSheet?.takeIf { it.isShowing }?.let {
            it.dismiss()
            showAppSettingsSheet()
        }
    }

    override fun onNightModeChanged(mode: Int) = refreshLook()

    override fun onLocalesChanged(locales: LocaleListCompat) = refreshLook()

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        refreshLook()
    }

    override fun onStart() {
        super.onStart()
        refreshLook()
    }

    private fun tryHandlePairDeepLink(uri: Uri): Boolean {
        if (uri.scheme == "zpdf" && uri.host == "pair") {
            val parsed = PairedComputersStore.parsePairingPayload(uri.toString())
            if (parsed != null) {
                val (normUrl, name) = parsed
                val displayHost = CompanionSync.parseBaseAndToken(normUrl).first
                MaterialAlertDialogBuilder(this)
                    .setTitle(getString(R.string.pair_question))
                    .setMessage(getString(R.string.pair_which, name, displayHost))
                    .setPositiveButton(getString(R.string.connect)) { _, _ ->
                        val saved = PairedComputersStore.upsert(this, normUrl, name)
                        showHomeScreen(getString(R.string.connected_with, saved.name))
                        showDesktopHubSheet()
                    }
                    .setNegativeButton(getString(R.string.cancel), null)
                    .show()
                return true
            }
            Toast.makeText(this, getString(R.string.pair_blocked), Toast.LENGTH_LONG).show()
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
                view.setBackgroundColor(UiTokens.color(ui.BG_CANVAS))
                setupWebView(view)
                companionContainer.addView(view, 0)
                webView = view
            }
        } catch (e: Exception) {
            Log.w("ZPDF", "No WebView", e)
            showHomeScreen(getString(R.string.webview_off))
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
                    showHomeScreen(getString(R.string.connection_lost))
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

    private fun sendUriToDesktop(uri: Uri) {
        val url = savedServerUrl()
        if (url.isNullOrBlank()) {
            Toast.makeText(this, getString(R.string.connect_first), Toast.LENGTH_LONG).show()
            showDesktopHubSheet()
            return
        }
        Toast.makeText(this, getString(R.string.sending), Toast.LENGTH_SHORT).show()
        bgExecutor.execute {
            try {
                val sentName = CompanionSync.sendFileToDesktop(this, url, uri)
                runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, getString(R.string.sent, sentName), Toast.LENGTH_LONG).show()
                }
            } catch (e: Exception) {
                runOnUiThread {
                                if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, getString(R.string.send_failed, e.said(this)), Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun showComputersPage() {
        homeContainer.visibility = View.GONE
        openFab.visibility = View.GONE
        companionContainer.visibility = View.VISIBLE
    }

    private fun showHomeScreen(statusText: String? = null) {
        companionContainer.visibility = View.GONE
        homeContainer.visibility = View.VISIBLE
        openFab.visibility = View.VISIBLE
        val hasUrl = savedServerUrl() != null
        lanStatusPill.text = if (hasUrl) getString(R.string.computer_on) else getString(R.string.computer)
        lanStatusPill.setTextColor(UiTokens.color(if (hasUrl) ui.ACCENT_GREEN else ui.TEXT_SECONDARY))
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
            getString(R.string.filter_all) to FILTER_ALL,
            getString(R.string.filter_favorites) to FILTER_FAV,
            "PDF" to FILTER_PDF,
            getString(R.string.filter_others) to FILTER_OTHER,
        )
        for ((label, key) in items) {
            val active = (key == activeFilter)
            val chip = TextView(this).apply {
                text = label
                textSize = 13f
                gravity = Gravity.CENTER
                minimumHeight = dp(40)
                setTypeface(null, Typeface.BOLD)
                setTextColor(if (active) Color.WHITE else UiTokens.color(ui.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    this@MainActivity,
                    if (active) UiTokens.BRAND_PRIMARY else ui.SURFACE_CARD,
                    18,
                    strokeHex = if (active) null else ui.BORDER_SUBTLE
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
            showHomeScreen(getString(R.string.pair_blocked))
            return
        }
        val attempt = ++connectAttemptId
        if (userInitiated) {
            showHomeScreen(getString(R.string.connecting))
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
                    showComputersPage()
                    view.loadUrl(url)
                } else if (!reachable) {
                    showHomeScreen(getString(R.string.connect_timeout))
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
                            getString(R.string.update_offline),
                            Toast.LENGTH_SHORT
                        ).show()
                        info.isUpdateAvailable -> Toast.makeText(
                            this,
                            getString(R.string.update_there, info.latestVersion),
                            Toast.LENGTH_SHORT
                        ).show()
                        else -> Toast.makeText(
                            this,
                            getString(R.string.up_to_date, info.currentVersion),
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
            text = getString(R.string.update_there, info.latestVersion)
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.ACCENT_GREEN))
        })
        val subText = TextView(this).apply {
            text = getString(R.string.update_have, info.currentVersion)
            textSize = 12f
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
        }
        textCol.addView(subText)
        val dlBtn = TextView(this).apply {
            text = getString(R.string.update_now)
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
            text = getString(R.string.later)
            textSize = 12.5f
            setTextColor(UiTokens.color(ui.TEXT_MUTED))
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
            Toast.makeText(this, getString(R.string.update_busy), Toast.LENGTH_SHORT).show()
            return
        }
        isDownloadingUpdate = true
        statusView?.text = getString(R.string.update_loading, info.latestVersion)
        Toast.makeText(this, getString(R.string.update_loading, info.latestVersion), Toast.LENGTH_SHORT).show()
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
                            statusView?.text = getString(R.string.update_loading_percent, info.latestVersion, pct)
                        }
                    }
                }
                runOnUiThread {
                    isDownloadingUpdate = false
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    statusView?.text = getString(R.string.update_opening)
                    launchApkInstaller(apkFile)
                }
            } catch (e: SecurityException) {
                runOnUiThread {
                    isDownloadingUpdate = false
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    statusView?.text = getString(R.string.update_unsafe)
                    Toast.makeText(
                        this,
                        getString(R.string.update_unsafe),
                        Toast.LENGTH_LONG
                    ).show()
                }
            } catch (e: Exception) {
                runOnUiThread {
                    isDownloadingUpdate = false
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    statusView?.text = getString(R.string.update_browser)
                    Toast.makeText(
                        this,
                        getString(R.string.update_browser),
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
                    getString(R.string.update_allow),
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
                getString(R.string.update_page),
                Toast.LENGTH_LONG
            ).show()
            openExternalUrl(latestUpdateInfo?.apkDownloadUrl ?: UpdateChecker.RELEASES_WEB_URL)
        }
    }

    override fun openExternalUrl(url: String) {
        try {
            startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(url)))
        } catch (e: Exception) {
            Toast.makeText(this, getString(R.string.link_failed, e.said(this)), Toast.LENGTH_SHORT).show()
        }
    }

    private fun showAppSettingsSheet() {
        settingsSheet = AppSettingsSheet.show(this)
    }

    private fun launchCameraScanPage() {
        try {
            val scanDir = File(cacheDir, "camera_scans").apply { mkdirs() }
            val photoFile = File(scanDir, "scan_page_${System.nanoTime()}.jpg")
            val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", photoFile)
            activeCameraPhotoUri = uri
            takePhotoLauncher.launch(uri)
        } catch (e: Exception) {
            Toast.makeText(this, getString(R.string.camera_failed, e.said(this)), Toast.LENGTH_LONG).show()
        }
    }

    private fun runImagesToPdf(uris: List<Uri>, destUri: Uri, enhance: Boolean) {
        Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
        bgExecutor.execute {
            try {
                val pages = MobilePdfTools.imagesToPdf(this, uris, destUri, enhanceScan = enhance)
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, resources.getQuantityString(R.plurals.scan_saved, pages, pages), Toast.LENGTH_SHORT).show()
                    OfflinePdfActivity.launch(this, destUri)
                }
            } catch (e: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, getString(R.string.save_failed, e.said(this)), Toast.LENGTH_LONG).show()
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
            hint = getString(R.string.address_name)
            setText(prefillName ?: "")
        }
        val urlInput = EditText(this).apply {
            hint = "http://192.168.1.20:8765/#token=..."
            setText(prefillUrl ?: savedServerUrl() ?: "")
        }
        box.addView(nameInput)
        box.addView(urlInput)
        MaterialAlertDialogBuilder(this)
            .setTitle(getString(R.string.address_title))
            .setMessage(getString(R.string.address_ask))
            .setView(box)
            .setPositiveButton(getString(R.string.connect)) { _, _ ->
                val url = urlInput.text.toString().trim()
                val name = nameInput.text.toString().trim().ifEmpty { null }
                val parsed = PairedComputersStore.parsePairingPayload(url)
                if (parsed != null) {
                    val saved = PairedComputersStore.upsert(this, parsed.first, name ?: parsed.second)
                    showHomeScreen(getString(R.string.connected_with, saved.name))
                    showDesktopHubSheet()
                } else {
                    Toast.makeText(
                        this,
                        getString(R.string.address_wrong),
                        Toast.LENGTH_LONG
                    ).show()
                }
            }
            .setNeutralButton(getString(R.string.scan_code)) { _, _ ->
                qrPairLauncher.launch(Intent(this, QrPairScannerActivity::class.java))
            }
            .setNegativeButton(getString(R.string.cancel), null)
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
