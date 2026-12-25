// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Matrix
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PointF
import android.graphics.RectF
import android.graphics.Typeface
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.SystemClock
import android.util.Size
import android.view.Gravity
import android.view.HapticFeedbackConstants
import android.view.MotionEvent
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.OnBackPressedCallback
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.app.AppCompatDelegate
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.FocusMeteringAction
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.core.resolutionselector.AspectRatioStrategy
import androidx.camera.core.resolutionselector.ResolutionSelector
import androidx.camera.core.resolutionselector.ResolutionStrategy
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import com.google.android.material.dialog.MaterialAlertDialogBuilder
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicLong
import kotlin.math.abs
import kotlin.math.exp
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * ZPDF Pro Live Document Scanner (100% Offline, CameraX):
 * - 60/120 FPS display-synced interpolated document edge & 4-corner quad overlay
 * - Zero-allocation 640x480 CameraX Y-plane analysis (~28 fps, 4-frame miss hysteresis)
 * - Time-based Auto-Snap (650ms steady hold) with tactile haptics & instant shutter flash
 * - In-memory capture + non-blocking async review filter previews (zero UI-thread freeze)
 * - Interactive draggable 4-corner perspective dewarp crop (convex-constrained) + 4 pro scan filters
 * - Multi-page batch capture straight into a crisp PDF
 */
class CameraScannerActivity : AppCompatActivity() {
    private val ui get() = UiTokens.of(this)

    private lateinit var rootFrame: FrameLayout
    private lateinit var cameraStage: FrameLayout
    private lateinit var reviewStage: LinearLayout
    private lateinit var previewView: PreviewView
    private lateinit var captureFreezeView: ImageView
    private lateinit var liveOverlay: LiveEdgeOverlayView
    private lateinit var shutterFlashView: View
    private lateinit var statusPill: TextView
    private lateinit var autoSnapPill: TextView
    private lateinit var torchPill: TextView
    private lateinit var pageCountPill: TextView
    private lateinit var saveNowBtn: TextView
    private lateinit var shutterBtn: View

    // Review / Crop stage views
    private lateinit var cropView: InteractiveQuadCropView
    private lateinit var filterRow: LinearLayout

    private val cameraExecutor = Executors.newSingleThreadExecutor()
    private val workerExecutor = Executors.newSingleThreadExecutor()
    private var cameraProvider: ProcessCameraProvider? = null
    private var boundCamera: Camera? = null
    private var imageCapture: ImageCapture? = null

    @Volatile
    private var autoSnapEnabled = true
    private var torchEnabled = false
    @Volatile
    private var captureInFlight = false
    @Volatile
    private var commitInFlight = false
    @Volatile
    private var inReviewMode = false

    // Live edge smoothing, hysteresis & time-based auto-snap stability state
    @Volatile
    private var smoothedQuad: DocumentQuad? = null
    @Volatile
    private var missedFrames = 0
    @Volatile
    private var steadySinceMs = 0L
    @Volatile
    private var lockHapticPlayed = false
    private var lastFrameMs = 0L

    // Captured & processed multi-page scan session
    internal val processedPageUris = mutableListOf<Uri>()
    private var savingPdf = false
    private var rawCapturedBitmap: Bitmap? = null
    private var reviewPreviewBase: Bitmap? = null
    private val filterRequestGen = AtomicLong(0L)
    private var currentPageCommitted = false
    private var reviewQuad: DocumentQuad = DocumentQuad.defaultInset()
    private var activeFilter: ScanFilter = ScanFilter.MAGIC_COLOR
    private var reviewRotationDeg = 0

    private val requestCameraPermLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                startCamera()
            } else {
                Toast.makeText(this, getString(R.string.camera_permission), Toast.LENGTH_LONG).show()
                finish()
            }
        }

    private val createPdfLauncher =
        registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { destUri ->
            if (destUri == null || processedPageUris.isEmpty()) return@registerForActivityResult
            val pages = processedPageUris.toList()
            Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
            savingPdf = true
            workerExecutor.execute {
                try {
                    val count = MobilePdfTools.imagesToPdf(this, pages, destUri, enhanceScan = false)
                    deletePages(pages)
                    runOnUiThread {
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, resources.getQuantityString(R.plurals.scan_saved, count, count), Toast.LENGTH_LONG).show()
                        OfflinePdfActivity.launch(this, destUri)
                        finish()
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        savingPdf = false
                        if (isFinishing || isDestroyed) return@runOnUiThread
                        Toast.makeText(this, getString(R.string.save_failed, e.said(this)), Toast.LENGTH_LONG).show()
                    }
                }
            }
        }

    /** Dark, like the camera's picture. (Set here, this screen has settings of its own and changes no other's.) */
    override fun attachBaseContext(newBase: Context) {
        delegate.localNightMode = AppCompatDelegate.MODE_NIGHT_YES
        super.attachBaseContext(newBase)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        rootFrame = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
        }

        // === 1. LIVE CAMERA VIEWFINDER STAGE ===
        cameraStage = FrameLayout(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }

        previewView = PreviewView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            scaleType = PreviewView.ScaleType.FILL_CENTER
            setOnTouchListener { _, event ->
                if (event.actionMasked == MotionEvent.ACTION_UP) {
                    val pt = meteringPointFactory.createPoint(event.x, event.y)
                    val action = FocusMeteringAction.Builder(pt).build()
                    try { boundCamera?.cameraControl?.startFocusAndMetering(action) } catch (_: Exception) {}
                    liveOverlay.showFocusRing(event.x, event.y)
                }
                true
            }
        }
        captureFreezeView = ImageView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            scaleType = ImageView.ScaleType.CENTER_CROP
            visibility = View.GONE
        }
        liveOverlay = LiveEdgeOverlayView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }
        shutterFlashView = View(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            setBackgroundColor(Color.WHITE)
            alpha = 0f
            visibility = View.GONE
        }

        val topHud = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(12), dp(12), dp(10))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP
            )
        }
        val closeBtn = UiTokens.iconButton(
            this, R.drawable.ic_zpdf_back, getString(R.string.scan_close), fillHex = ui.SURFACE_FLOATING, sizeDp = 44
        ) { leave() }
        autoSnapPill = makeHudPill(getString(R.string.snap_on), ui.ACCENT_GREEN) {
            autoSnapEnabled = !autoSnapEnabled
            steadySinceMs = 0L
            lockHapticPlayed = false
            autoSnapPill.text = if (autoSnapEnabled) getString(R.string.snap_on) else getString(R.string.snap_off)
            autoSnapPill.setTextColor(UiTokens.color(if (autoSnapEnabled) ui.ACCENT_GREEN else ui.TEXT_SECONDARY))
        }
        torchPill = makeHudPill(getString(R.string.light_off), ui.TEXT_PRIMARY) {
            torchEnabled = !torchEnabled
            boundCamera?.cameraControl?.enableTorch(torchEnabled)
            torchPill.text = if (torchEnabled) getString(R.string.light_on) else getString(R.string.light_off)
            torchPill.setTextColor(UiTokens.color(if (torchEnabled) ui.ACCENT_AMBER else ui.TEXT_PRIMARY))
        }
        topHud.addView(closeBtn)
        topHud.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        topHud.addView(autoSnapPill)
        topHud.addView(torchPill)

        statusPill = TextView(this).apply {
            text = getString(R.string.scan_point)
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            background = UiTokens.shapeBg(this@CameraScannerActivity, "#B30E1117", 18, ui.BORDER_STRONG)
            setPadding(dp(16), dp(8), dp(16), dp(8))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP or Gravity.CENTER_HORIZONTAL
            ).apply { setMargins(dp(16), dp(68), dp(16), 0) }
        }

        val bottomDock = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#CC0E1117"))
            setPadding(dp(18), dp(16), dp(18), dp(22))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM
            )
        }
        pageCountPill = TextView(this).apply {
            text = resources.getQuantityString(R.plurals.page_count, 0, 0)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }

        // 72dp tactile camera shutter button
        val shutterOuter = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(72), dp(72))
            background = UiTokens.shapeBg(this@CameraScannerActivity, "#00000000", 36, "#FFFFFF")
            contentDescription = getString(R.string.scan_shutter)
            setPadding(dp(6), dp(6), dp(6), dp(6))
            setOnClickListener { triggerCapture() }
        }
        shutterBtn = View(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
            background = UiTokens.rippleBg(this@CameraScannerActivity, "#FFFFFF", 30)
        }
        shutterOuter.addView(shutterBtn)

        val saveCol = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        saveNowBtn = TextView(this).apply {
            text = getString(R.string.save_pdf)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(44)
            visibility = View.INVISIBLE
            background = UiTokens.rippleBg(this@CameraScannerActivity, UiTokens.BRAND_PRIMARY, 12)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.WRAP_CONTENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.END
            )
            setOnClickListener { launchSaveMultiPagePdf() }
        }
        saveCol.addView(saveNowBtn)

        bottomDock.addView(pageCountPill)
        bottomDock.addView(shutterOuter)
        bottomDock.addView(saveCol)

        cameraStage.addView(previewView)
        cameraStage.addView(captureFreezeView)
        cameraStage.addView(liveOverlay)
        cameraStage.addView(shutterFlashView)
        cameraStage.addView(topHud)
        cameraStage.addView(statusPill)
        cameraStage.addView(bottomDock)

        // === 2. REVIEW, 4-CORNER PERSPECTIVE CROP & PRO FILTERS STAGE ===
        reviewStage = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            setBackgroundColor(UiTokens.color(ui.BG_CANVAS))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }

        val revTop = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(14), dp(12), dp(14), dp(8))
        }
        revTop.addView(TextView(this).apply {
            text = getString(R.string.scan_adjust)
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_PRIMARY))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        revTop.addView(makeHudPill(getString(R.string.rotate), ui.TEXT_PRIMARY) {
            rotateCapturedBitmap()
        })

        cropView = InteractiveQuadCropView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f
            ).apply { setMargins(dp(8), dp(4), dp(8), dp(8)) }
        }

        filterRow = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER
            setPadding(dp(12), dp(4), dp(12), dp(10))
        }
        rebuildFilterRow()

        val revActions = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(12), dp(6), dp(12), dp(18))
        }
        revActions.addView(TextView(this).apply {
            text = getString(R.string.scan_retake)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.TEXT_SECONDARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@CameraScannerActivity, ui.SURFACE_ELEVATED, 12, ui.BORDER_SUBTLE)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 0.85f).apply {
                setMargins(0, 0, dp(6), 0)
            }
            setOnClickListener { exitReviewToCamera() }
        })
        revActions.addView(TextView(this).apply {
            text = getString(R.string.scan_next)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(ui.ACCENT_BLUE))
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@CameraScannerActivity, ui.SURFACE_ELEVATED, 12, ui.ACCENT_BLUE)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.05f).apply {
                setMargins(dp(3), 0, dp(3), 0)
            }
            setOnClickListener { commitCurrentPage(finishAndSave = false) }
        })
        revActions.addView(TextView(this).apply {
            text = getString(R.string.save_pdf)
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@CameraScannerActivity, UiTokens.BRAND_PRIMARY, 12)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.05f).apply {
                setMargins(dp(6), 0, 0, 0)
            }
            setOnClickListener { commitCurrentPage(finishAndSave = true) }
        })

        reviewStage.addView(revTop)
        reviewStage.addView(cropView)
        reviewStage.addView(filterRow)
        reviewStage.addView(UiTokens.evenHeight(revActions))

        rootFrame.addView(cameraStage)
        rootFrame.addView(reviewStage)
        setContentView(rootFrame)

        ViewCompat.setOnApplyWindowInsetsListener(rootFrame) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }

        onBackPressedDispatcher.addCallback(this, object : OnBackPressedCallback(true) {
            override fun handleOnBackPressed() = leave()
        })
        savedInstanceState?.getStringArray(STATE_PAGES)?.forEach { processedPageUris.add(Uri.parse(it)) }
        updatePageCounterUi()

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startCamera()
        } else {
            requestCameraPermLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            if (isFinishing || isDestroyed) return@addListener
            try {
                val provider = future.get()
                cameraProvider = provider
                val sharedAspectSelector = ResolutionSelector.Builder()
                    .setAspectRatioStrategy(AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY)
                    .build()

                val preview = Preview.Builder()
                    .setResolutionSelector(sharedAspectSelector)
                    .build()
                    .also {
                        it.surfaceProvider = previewView.surfaceProvider
                    }
                val capture = ImageCapture.Builder()
                    .setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY)
                    .setResolutionSelector(sharedAspectSelector)
                    .build()
                imageCapture = capture

                val analysisSelector = ResolutionSelector.Builder()
                    .setAspectRatioStrategy(AspectRatioStrategy.RATIO_4_3_FALLBACK_AUTO_STRATEGY)
                    .setResolutionStrategy(
                        ResolutionStrategy(
                            Size(640, 480),
                            ResolutionStrategy.FALLBACK_RULE_CLOSEST_HIGHER_THEN_LOWER
                        )
                    )
                    .build()

                val analysis = ImageAnalysis.Builder()
                    .setResolutionSelector(analysisSelector)
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                    .also {
                        it.setAnalyzer(cameraExecutor) { proxy -> analyzeFrame(proxy) }
                    }

                provider.unbindAll()
                boundCamera = provider.bindToLifecycle(
                    this,
                    CameraSelector.DEFAULT_BACK_CAMERA,
                    preview,
                    capture,
                    analysis,
                )
            } catch (e: Exception) {
                Toast.makeText(this, getString(R.string.camera_failed, e.said(this)), Toast.LENGTH_LONG).show()
                finish()
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun analyzeFrame(proxy: ImageProxy) {
        try {
            if (inReviewMode || captureInFlight) return
            val now = SystemClock.uptimeMillis()
            if (now - lastFrameMs < 35L) return // ~28 fps zero-alloc analysis
            lastFrameMs = now

            val plane = proxy.planes.firstOrNull() ?: return
            val rot = proxy.imageInfo.rotationDegrees
            val uprightW = if (rot == 90 || rot == 270) proxy.height else proxy.width
            val uprightH = if (rot == 90 || rot == 270) proxy.width else proxy.height

            val detected = DocumentScannerEngine.detectQuadFromLumaBuffer(
                yBuffer = plane.buffer,
                srcW = proxy.width,
                srcH = proxy.height,
                rowStride = plane.rowStride,
                pixelStride = plane.pixelStride,
                rotationDegrees = rot,
            )

            if (detected == null) {
                missedFrames++
                // 4-frame miss hysteresis: hold the last quad briefly so single noisy frames never cause flicker
                if (missedFrames <= 4 && smoothedQuad != null) {
                    if (steadySinceMs > 0L) {
                        steadySinceMs = min(now, steadySinceMs + 60L)
                    }
                    return
                }
                smoothedQuad = null
                steadySinceMs = 0L
                lockHapticPlayed = false
                runOnUiThread {
                    if (isFinishing || isDestroyed || inReviewMode || captureInFlight) return@runOnUiThread
                    liveOverlay.updateQuad(null, 0f, uprightW, uprightH)
                    statusPill.text = getString(R.string.scan_point)
                }
                return
            }

            missedFrames = 0
            val prev = smoothedQuad
            val next = if (prev == null) detected else prev.smoothTowards(detected, 0.42f)
            val delta = prev?.maxCornerDelta(next) ?: 1f
            smoothedQuad = next

            var triggerLockHaptic = false
            val progress: Float
            if (autoSnapEnabled) {
                if (delta < 0.022f) {
                    if (steadySinceMs == 0L) {
                        steadySinceMs = now
                        if (!lockHapticPlayed) {
                            lockHapticPlayed = true
                            triggerLockHaptic = true
                        }
                    }
                    progress = ((now - steadySinceMs).toFloat() / AUTO_SNAP_HOLD_MS.toFloat()).coerceIn(0f, 1f)
                } else if (delta < 0.065f && steadySinceMs > 0L) {
                    // Gentle decay on slight hand tremor instead of harsh reset
                    steadySinceMs = min(now, steadySinceMs + 95L)
                    progress = ((now - steadySinceMs).toFloat() / AUTO_SNAP_HOLD_MS.toFloat()).coerceIn(0f, 1f)
                } else {
                    steadySinceMs = 0L
                    lockHapticPlayed = false
                    progress = 0f
                }
            } else {
                steadySinceMs = 0L
                lockHapticPlayed = false
                progress = 0f
            }

            runOnUiThread {
                if (isFinishing || isDestroyed || inReviewMode || captureInFlight) return@runOnUiThread
                if (triggerLockHaptic) {
                    liveOverlay.performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                }
                liveOverlay.updateQuad(next, progress, uprightW, uprightH)
                statusPill.text = when {
                    !autoSnapEnabled -> getString(R.string.scan_ready)
                    progress >= 0.85f -> getString(R.string.scan_now)
                    progress >= 0.22f -> getString(R.string.scan_hold)
                    else -> getString(R.string.scan_found)
                }
                if (autoSnapEnabled && progress >= 1f && !captureInFlight) {
                    steadySinceMs = 0L
                    lockHapticPlayed = false
                    triggerCapture()
                }
            }
        } catch (_: Exception) {
            // Skip transient frame error
        } finally {
            proxy.close()
        }
    }

    private fun triggerCapture() {
        if (captureInFlight || inReviewMode) return
        val capture = imageCapture ?: return
        captureInFlight = true
        statusPill.text = getString(R.string.scan_now)

        // Instant tactile haptic + viewfinder freeze + crisp white shutter flash
        val hapticCode = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            HapticFeedbackConstants.CONFIRM
        } else {
            HapticFeedbackConstants.VIRTUAL_KEY
        }
        shutterBtn.performHapticFeedback(hapticCode)

        previewView.bitmap?.let { frozen ->
            captureFreezeView.setImageBitmap(frozen)
            captureFreezeView.visibility = View.VISIBLE
        }
        shutterFlashView.animate().cancel()
        shutterFlashView.visibility = View.VISIBLE
        shutterFlashView.alpha = 0.85f
        shutterFlashView.animate()
            .alpha(0f)
            .setDuration(180L)
            .withEndAction { shutterFlashView.visibility = View.GONE }
            .start()

        val fallbackQuad = smoothedQuad
        val currentFilter = activeFilter

        // In-memory JPEG capture (zero temp file write / EXIF disk round-trip)
        try {
            capture.takePicture(
                workerExecutor,
                object : ImageCapture.OnImageCapturedCallback() {
                    override fun onCaptureSuccess(image: ImageProxy) {
                        try {
                            if (isFinishing || isDestroyed) {
                                image.close()
                                return
                            }
                            val rot = image.imageInfo.rotationDegrees
                            val buf = image.planes.firstOrNull()?.buffer
                            val jpegBytes = if (buf != null) {
                                ByteArray(buf.remaining()).also { buf.get(it) }
                            } else {
                                null
                            }
                            image.close()

                            val decoded = if (jpegBytes != null) {
                                decodeUprightBitmapFromBytes(jpegBytes, rot, maxDim = 2200)
                            } else {
                                null
                            }
                            if (decoded == null) {
                                runOnUiThread {
                                    captureInFlight = false
                                    if (isFinishing || isDestroyed) return@runOnUiThread
                                    clearCaptureFreeze()
                                    Toast.makeText(this@CameraScannerActivity, getString(R.string.scan_failed), Toast.LENGTH_SHORT).show()
                                }
                                return
                            }
                            val detected = DocumentScannerEngine.detectQuadFromBitmap(decoded)
                                ?: fallbackQuad
                                ?: DocumentQuad.defaultInset(0.06f)
                            val previewBase = scalePreviewBase(decoded)
                            val filteredPreview = DocumentScannerEngine.applyScanFilter(previewBase, currentFilter)
                            runOnUiThread {
                                captureInFlight = false
                                if (isFinishing || isDestroyed) {
                                    decoded.recycle()
                                    previewBase.recycle()
                                    if (filteredPreview !== previewBase) filteredPreview.recycle()
                                    return@runOnUiThread
                                }
                                clearCaptureFreeze()
                                enterReviewMode(decoded, previewBase, filteredPreview, detected)
                            }
                        } catch (e: Exception) {
                            try { image.close() } catch (_: Exception) {}
                            runOnUiThread {
                                captureInFlight = false
                                if (isFinishing || isDestroyed) return@runOnUiThread
                                clearCaptureFreeze()
                                Toast.makeText(this@CameraScannerActivity, getString(R.string.scan_failed_why, e.said(this@CameraScannerActivity)), Toast.LENGTH_SHORT).show()
                            }
                        }
                    }

                    override fun onError(exception: ImageCaptureException) {
                        runOnUiThread {
                            captureInFlight = false
                            if (isFinishing || isDestroyed) return@runOnUiThread
                            clearCaptureFreeze()
                            Toast.makeText(this@CameraScannerActivity, getString(R.string.scan_capture_failed, exception.said(this@CameraScannerActivity)), Toast.LENGTH_SHORT).show()
                        }
                    }
                }
            )
        } catch (_: Exception) {
            clearCaptureFreeze()
            captureInFlight = false
        }
    }

    private fun clearCaptureFreeze() {
        captureFreezeView.visibility = View.GONE
        captureFreezeView.setImageBitmap(null)
    }

    private fun decodeUprightBitmapFromBytes(jpegBytes: ByteArray, rotationDegrees: Int, maxDim: Int): Bitmap? {
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeByteArray(jpegBytes, 0, jpegBytes.size, opts)
        var sample = 1
        while (max(opts.outWidth, opts.outHeight) / (sample * 2) >= maxDim) sample *= 2
        val dec = BitmapFactory.decodeByteArray(
            jpegBytes,
            0,
            jpegBytes.size,
            BitmapFactory.Options().apply { inSampleSize = sample }
        ) ?: return null
        val rot = ((rotationDegrees % 360) + 360) % 360
        if (rot == 0) return dec
        val m = Matrix().apply { postRotate(rot.toFloat()) }
        val rotated = Bitmap.createBitmap(dec, 0, 0, dec.width, dec.height, m, true)
        if (rotated !== dec) dec.recycle()
        return rotated
    }

    private fun scalePreviewBase(raw: Bitmap): Bitmap {
        val scale = min(1f, 1100f / max(raw.width, raw.height).toFloat())
        return if (scale < 0.99f) {
            Bitmap.createScaledBitmap(
                raw,
                max(1, (raw.width * scale).toInt()),
                max(1, (raw.height * scale).toInt()),
                true
            )
        } else {
            raw.copy(Bitmap.Config.ARGB_8888, false)
        }
    }

    private fun enterReviewMode(raw: Bitmap, previewBase: Bitmap, filteredPreview: Bitmap, quad: DocumentQuad) {
        inReviewMode = true
        currentPageCommitted = false
        filterRequestGen.incrementAndGet()
        rawCapturedBitmap?.recycle()
        rawCapturedBitmap = raw
        reviewPreviewBase?.recycle()
        reviewPreviewBase = previewBase
        reviewQuad = quad
        reviewRotationDeg = 0
        cropView.setPreviewBitmapAndQuad(filteredPreview, quad)
        cameraStage.visibility = View.GONE
        reviewStage.visibility = View.VISIBLE
    }

    private var committedReviewQuad: DocumentQuad? = null
    private var committedReviewFilter: ScanFilter? = null

    private fun discardCommittedCurrentPage() {
        if (currentPageCommitted && processedPageUris.isNotEmpty()) {
            processedPageUris.removeAt(processedPageUris.lastIndex)
            currentPageCommitted = false
            committedReviewQuad = null
            committedReviewFilter = null
            updatePageCounterUi()
        }
    }

    private fun exitReviewToCamera() {
        discardCommittedCurrentPage()
        inReviewMode = false
        filterRequestGen.incrementAndGet()
        missedFrames = 0
        steadySinceMs = 0L
        lockHapticPlayed = false
        smoothedQuad = null
        liveOverlay.resetImmediate()
        reviewStage.visibility = View.GONE
        cameraStage.visibility = View.VISIBLE
    }

    private fun rotateCapturedBitmap() {
        discardCommittedCurrentPage()
        val cur = rawCapturedBitmap ?: return
        if (cur.isRecycled) return
        val srcCopy = cur.copy(cur.config ?: Bitmap.Config.ARGB_8888, false) ?: return
        val filter = activeFilter
        val gen = filterRequestGen.incrementAndGet()
        workerExecutor.execute {
            try {
                val m = Matrix().apply { postRotate(90f) }
                val rot = Bitmap.createBitmap(srcCopy, 0, 0, srcCopy.width, srcCopy.height, m, true)
                if (rot !== srcCopy) srcCopy.recycle()
                val newQuad = DocumentScannerEngine.detectQuadFromBitmap(rot) ?: DocumentQuad.defaultInset(0.06f)
                val newBase = scalePreviewBase(rot)
                val newFiltered = DocumentScannerEngine.applyScanFilter(newBase, filter)
                runOnUiThread {
                    if (isFinishing || isDestroyed || !inReviewMode || gen != filterRequestGen.get()) {
                        rot.recycle()
                        newBase.recycle()
                        if (newFiltered !== newBase) newFiltered.recycle()
                        return@runOnUiThread
                    }
                    rawCapturedBitmap?.recycle()
                    rawCapturedBitmap = rot
                    reviewPreviewBase?.recycle()
                    reviewPreviewBase = newBase
                    reviewQuad = newQuad
                    cropView.setPreviewBitmapAndQuad(newFiltered, newQuad)
                }
            } catch (_: Exception) {
                if (!srcCopy.isRecycled) srcCopy.recycle()
            }
        }
    }

    private fun applyFilterAsync(filter: ScanFilter) {
        val base = reviewPreviewBase ?: return
        if (base.isRecycled) return
        val baseCopy = base.copy(Bitmap.Config.ARGB_8888, false) ?: return
        val gen = filterRequestGen.incrementAndGet()
        workerExecutor.execute {
            try {
                val filtered = DocumentScannerEngine.applyScanFilter(baseCopy, filter)
                if (filtered !== baseCopy) baseCopy.recycle()
                runOnUiThread {
                    if (isFinishing || isDestroyed || !inReviewMode || gen != filterRequestGen.get()) {
                        if (!filtered.isRecycled) filtered.recycle()
                        return@runOnUiThread
                    }
                    cropView.setPreviewBitmap(filtered)
                }
            } catch (_: Exception) {
                if (!baseCopy.isRecycled) baseCopy.recycle()
            }
        }
    }

    private fun rebuildFilterRow() {
        filterRow.removeAllViews()
        for (f in ScanFilter.values()) {
            val active = (f == activeFilter)
            filterRow.addView(TextView(this).apply {
                setText(f.label)
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                gravity = Gravity.CENTER
                minimumHeight = dp(40)
                setTextColor(if (active) Color.WHITE else UiTokens.color(ui.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    this@CameraScannerActivity,
                    if (active) UiTokens.BRAND_PRIMARY else ui.SURFACE_ELEVATED,
                    10,
                    strokeHex = if (active) null else ui.BORDER_SUBTLE
                )
                setPadding(dp(4), dp(8), dp(4), dp(8))
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(dp(3), 0, dp(3), 0)
                }
                setOnClickListener {
                    if (activeFilter == f) return@setOnClickListener
                    discardCommittedCurrentPage()
                    activeFilter = f
                    rebuildFilterRow()
                    applyFilterAsync(f)
                }
            })
        }
        UiTokens.evenHeight(filterRow)
    }

    private fun commitCurrentPage(finishAndSave: Boolean) {
        if (commitInFlight) return
        val quad = cropView.currentQuad()
        val filter = activeFilter
        val unchangedSinceCommit = currentPageCommitted &&
            processedPageUris.isNotEmpty() &&
            committedReviewQuad == quad &&
            committedReviewFilter == filter
        if (unchangedSinceCommit) {
            if (finishAndSave) {
                launchSaveMultiPagePdf()
            } else {
                currentPageCommitted = false
                committedReviewQuad = null
                committedReviewFilter = null
                exitReviewToCamera()
                Toast.makeText(this, getString(R.string.scan_added, processedPageUris.size), Toast.LENGTH_SHORT).show()
            }
            return
        }
        // User adjusted crop/filter after cancelling Save — replace the previous tail entry
        discardCommittedCurrentPage()

        val orig = rawCapturedBitmap ?: return
        if (orig.isRecycled) return
        val bmpCopy = orig.copy(orig.config ?: Bitmap.Config.ARGB_8888, false) ?: return
        commitInFlight = true
        Toast.makeText(this, getString(R.string.working), Toast.LENGTH_SHORT).show()
        workerExecutor.execute {
            try {
                val dewarped = DocumentScannerEngine.perspectiveDewarp(bmpCopy, quad, maxDim = 2200)
                val filtered = DocumentScannerEngine.applyScanFilter(dewarped, filter)
                if (filtered !== dewarped) dewarped.recycle()
                val scanDir = scanFolder().apply { mkdirs() }
                val pageFile = File(scanDir, "page_${System.nanoTime()}.jpg")
                FileOutputStream(pageFile).use { out ->
                    filtered.compress(Bitmap.CompressFormat.JPEG, 92, out)
                }
                filtered.recycle()
                val uri = FileProvider.getUriForFile(this, "${packageName}.fileprovider", pageFile)
                runOnUiThread {
                    commitInFlight = false
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    processedPageUris.add(uri)
                    currentPageCommitted = true
                    committedReviewQuad = quad
                    committedReviewFilter = filter
                    updatePageCounterUi()
                    if (finishAndSave) {
                        launchSaveMultiPagePdf()
                    } else {
                        currentPageCommitted = false
                        committedReviewQuad = null
                        committedReviewFilter = null
                        exitReviewToCamera()
                        Toast.makeText(this, getString(R.string.scan_added, processedPageUris.size), Toast.LENGTH_SHORT).show()
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    commitInFlight = false
                    if (!isFinishing && !isDestroyed) {
                        Toast.makeText(this, getString(R.string.scan_failed_why, e.said(this)), Toast.LENGTH_LONG).show()
                    }
                }
            } finally {
                if (!bmpCopy.isRecycled) bmpCopy.recycle()
            }
        }
    }

    /** Close the scanner, but not over pages that aren't in a PDF yet. */
    private fun leave() {
        val unsaved = processedPageUris.size + (if (inReviewMode && !currentPageCommitted) 1 else 0)
        if (unsaved == 0 || savingPdf) {
            finish()
            return
        }
        MaterialAlertDialogBuilder(this)
            .setTitle(resources.getQuantityString(R.plurals.scan_leave, unsaved, unsaved))
            .setMessage(resources.getQuantityString(R.plurals.scan_leave_text, unsaved))
            .setPositiveButton(getString(R.string.scan_keep), null)
            .setNegativeButton(getString(R.string.throw_away)) { _, _ ->
                deletePages(processedPageUris)
                processedPageUris.clear()
                finish()
            }
            .show()
    }

    private fun scanFolder() = File(cacheDir, "pro_scans")

    private fun deletePages(pages: List<Uri>) {
        for (page in pages) page.lastPathSegment?.let { File(scanFolder(), File(it).name).delete() }
    }

    /** Android may close the app while another one (the file picker) is in front. */
    override fun onSaveInstanceState(outState: Bundle) {
        super.onSaveInstanceState(outState)
        outState.putStringArray(STATE_PAGES, processedPageUris.map { it.toString() }.toTypedArray())
    }

    private fun updatePageCounterUi() {
        val n = processedPageUris.size
        pageCountPill.text = if (n == 1) "1 page" else resources.getQuantityString(R.plurals.page_count, n, n)
        pageCountPill.setTextColor(UiTokens.color(if (n > 0) ui.ACCENT_GREEN else ui.TEXT_SECONDARY))
        saveNowBtn.visibility = if (n > 0) View.VISIBLE else View.INVISIBLE
    }

    private fun launchSaveMultiPagePdf() {
        if (processedPageUris.isEmpty()) return
        createPdfLauncher.launch("ZPDF_Scan_${System.currentTimeMillis() / 1000}.pdf")
    }

    private fun makeHudPill(label: String, textHex: String, onClick: () -> Unit): TextView = TextView(this).apply {
        text = label
        textSize = 12.5f
        setTypeface(null, Typeface.BOLD)
        setTextColor(UiTokens.color(textHex))
        gravity = Gravity.CENTER
        minimumHeight = dp(42)
        background = UiTokens.rippleBg(this@CameraScannerActivity, ui.SURFACE_FLOATING, 12, ui.BORDER_STRONG)
        setPadding(dp(12), dp(8), dp(12), dp(8))
        layoutParams = LinearLayout.LayoutParams(
            LinearLayout.LayoutParams.WRAP_CONTENT,
            LinearLayout.LayoutParams.WRAP_CONTENT
        ).apply { setMargins(dp(6), 0, 0, 0) }
        setOnClickListener { onClick() }
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    override fun onDestroy() {
        super.onDestroy()
        filterRequestGen.incrementAndGet()
        rawCapturedBitmap?.recycle()
        rawCapturedBitmap = null
        reviewPreviewBase?.recycle()
        reviewPreviewBase = null
        cropView.releaseBitmap()
        cameraProvider?.unbindAll()
        cameraExecutor.shutdown()
        workerExecutor.shutdown()
    }

    companion object {
        private const val AUTO_SNAP_HOLD_MS = 650L
        private const val STATE_PAGES = "pages"

        fun launch(context: Context) {
            context.startActivity(Intent(context, CameraScannerActivity::class.java))
        }
    }
}

/**
 * 60/120 FPS display-synced live document edge quad overlay with framerate-independent
 * exponential interpolation, smooth alpha fade-in/fade-out, exact FILL_CENTER sensor-to-view
 * mapping, Tap-to-Focus ring, and smooth Auto-Snap stability indicator.
 */
private class LiveEdgeOverlayView(context: Context) : View(context) {
    private var targetQuad: DocumentQuad? = null
    private var displayedQuad: DocumentQuad? = null
    private var targetProgress: Float = 0f
    private var displayedProgress: Float = 0f
    private var targetAlpha: Float = 0f
    private var displayedAlpha: Float = 0f
    private var srcImgW: Int = 0
    private var srcImgH: Int = 0
    private var focusX: Float = -1f
    private var focusY: Float = -1f
    private var focusUntilMs: Long = 0L

    private var animRunning = false
    private var lastAnimMs = 0L

    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val strokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        style = Paint.Style.STROKE
        strokeWidth = 6f
        strokeJoin = Paint.Join.ROUND
    }
    private val cornerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
    private val focusPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#FACC15")
        style = Paint.Style.STROKE
        strokeWidth = 4f
    }
    private val barBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#66000000") }
    private val barFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#22C55E") }
    private val path = Path()
    private val barRect = RectF()

    private val animTick = object : Runnable {
        override fun run() {
            if (!isAttachedToWindow) {
                animRunning = false
                return
            }
            val now = SystemClock.uptimeMillis()
            val dt = (now - lastAnimMs).coerceIn(4L, 50L).toFloat()
            lastAnimMs = now

            // Framerate-independent exponential smoothing (~55ms quad tau, ~90ms alpha tau)
            val quadK = 1f - exp(-dt / 55f)
            val alphaK = 1f - exp(-dt / 90f)
            val progK = 1f - exp(-dt / 75f)

            val tq = targetQuad
            if (tq != null) {
                displayedQuad = displayedQuad?.smoothTowards(tq, quadK) ?: tq
            }
            displayedProgress += (targetProgress - displayedProgress) * progK
            displayedAlpha += (targetAlpha - displayedAlpha) * alphaK

            if (targetQuad == null && displayedAlpha < 0.015f) {
                displayedAlpha = 0f
                displayedQuad = null
                displayedProgress = 0f
            }

            invalidate()

            val quadSettled = if (tq != null && displayedQuad != null) {
                displayedQuad!!.maxCornerDelta(tq) < 0.0006f
            } else {
                displayedQuad == null
            }
            val alphaSettled = abs(targetAlpha - displayedAlpha) < 0.008f
            val progSettled = abs(targetProgress - displayedProgress) < 0.004f
            val focusActive = SystemClock.uptimeMillis() < focusUntilMs

            if (quadSettled && alphaSettled && progSettled && !focusActive) {
                if (tq != null) displayedQuad = tq
                displayedAlpha = targetAlpha
                displayedProgress = targetProgress
                animRunning = false
            } else {
                postOnAnimation(this)
            }
        }
    }

    private fun ensureAnimating() {
        if (!animRunning && isAttachedToWindow) {
            animRunning = true
            lastAnimMs = SystemClock.uptimeMillis()
            postOnAnimation(animTick)
        }
    }

    fun updateQuad(newQuad: DocumentQuad?, progress: Float, imgW: Int = srcImgW, imgH: Int = srcImgH) {
        targetQuad = newQuad
        targetProgress = if (newQuad != null) progress.coerceIn(0f, 1f) else 0f
        targetAlpha = if (newQuad != null) 1f else 0f
        if (newQuad != null && displayedQuad == null) {
            displayedQuad = newQuad
        }
        if (imgW > 0 && imgH > 0) {
            srcImgW = imgW
            srcImgH = imgH
        }
        ensureAnimating()
        invalidate()
    }

    fun resetImmediate() {
        removeCallbacks(animTick)
        animRunning = false
        targetQuad = null
        displayedQuad = null
        targetProgress = 0f
        displayedProgress = 0f
        targetAlpha = 0f
        displayedAlpha = 0f
        invalidate()
    }

    fun showFocusRing(x: Float, y: Float) {
        focusX = x
        focusY = y
        focusUntilMs = SystemClock.uptimeMillis() + 900L
        ensureAnimating()
        invalidate()
    }

    override fun onDetachedFromWindow() {
        super.onDetachedFromWindow()
        removeCallbacks(animTick)
        animRunning = false
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        // Draw transient Tap-to-Focus ring with smooth fade-out
        val focusRemaining = focusUntilMs - SystemClock.uptimeMillis()
        if (focusRemaining > 0L && focusX >= 0f) {
            val fAlpha = (focusRemaining / 900f).coerceIn(0f, 1f)
            focusPaint.alpha = (255 * fAlpha).toInt()
            val radius = 50f + (1f - fAlpha) * 10f
            canvas.drawCircle(focusX, focusY, radius, focusPaint)
        }

        val q = displayedQuad ?: return
        val a = displayedAlpha.coerceIn(0f, 1f)
        if (a <= 0.01f) return

        // Exact PreviewView FILL_CENTER transform so quad aligns pixel-for-pixel on every aspect ratio
        val drawnW: Float
        val drawnH: Float
        val dx: Float
        val dy: Float
        if (srcImgW > 0 && srcImgH > 0) {
            val scale = max(w / srcImgW.toFloat(), h / srcImgH.toFloat())
            drawnW = srcImgW * scale
            drawnH = srcImgH * scale
            dx = (w - drawnW) / 2f
            dy = (h - drawnH) / 2f
        } else {
            drawnW = w
            drawnH = h
            dx = 0f
            dy = 0f
        }

        val locked = displayedProgress >= 0.22f
        val accent = if (locked) Color.parseColor("#22C55E") else Color.parseColor("#38BDF8")
        fillPaint.color = accent
        fillPaint.alpha = ((if (locked) 52 else 38) * a).toInt()
        strokePaint.color = accent
        strokePaint.alpha = (255 * a).toInt()
        cornerPaint.color = accent
        cornerPaint.alpha = (255 * a).toInt()

        val x0 = dx + q.tl.x * drawnW; val y0 = dy + q.tl.y * drawnH
        val x1 = dx + q.tr.x * drawnW; val y1 = dy + q.tr.y * drawnH
        val x2 = dx + q.br.x * drawnW; val y2 = dy + q.br.y * drawnH
        val x3 = dx + q.bl.x * drawnW; val y3 = dy + q.bl.y * drawnH

        path.reset()
        path.moveTo(x0, y0)
        path.lineTo(x1, y1)
        path.lineTo(x2, y2)
        path.lineTo(x3, y3)
        path.close()

        canvas.drawPath(path, fillPaint)
        canvas.drawPath(path, strokePaint)

        canvas.drawCircle(x0, y0, 14f, cornerPaint)
        canvas.drawCircle(x1, y1, 14f, cornerPaint)
        canvas.drawCircle(x2, y2, 14f, cornerPaint)
        canvas.drawCircle(x3, y3, 14f, cornerPaint)

        if (displayedProgress > 0.02f) {
            val barW = w * 0.56f
            val barH = 12f
            val left = (w - barW) / 2f
            val top = h - 240f
            barBgPaint.alpha = (102 * a).toInt()
            barFillPaint.alpha = (255 * a).toInt()
            barRect.set(left, top, left + barW, top + barH)
            canvas.drawRoundRect(barRect, 6f, 6f, barBgPaint)
            barRect.set(left, top, left + barW * displayedProgress.coerceIn(0f, 1f), top + barH)
            canvas.drawRoundRect(barRect, 6f, 6f, barFillPaint)
        }
    }
}

/**
 * Interactive 4-corner perspective crop view with non-blocking async scan-filter preview,
 * convex-constrained 48dp draggable handles, and a floating 2.5x Corner Magnifier Loupe
 * so your thumb never covers the paper corner.
 */
private class InteractiveQuadCropView(context: Context) : View(context) {
    private var displayBitmap: Bitmap? = null
    private val imgRect = RectF()
    private val pts = arrayOf(PointF(0.08f, 0.08f), PointF(0.92f, 0.08f), PointF(0.92f, 0.92f), PointF(0.08f, 0.92f))
    private val candidatePt = PointF()
    private var draggingIndex = -1

    private val bmpPaint = Paint(Paint.ANTI_ALIAS_FLAG or Paint.FILTER_BITMAP_FLAG)
    private val linePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#22C55E")
        style = Paint.Style.STROKE
        strokeWidth = 5f
    }
    private val fillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#2422C55E")
        style = Paint.Style.FILL
    }
    private val handleOuter = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.WHITE; style = Paint.Style.FILL }
    private val handleInner = Paint(Paint.ANTI_ALIAS_FLAG).apply { color = Color.parseColor("#EA4335"); style = Paint.Style.FILL }
    private val loupeBorder = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#22C55E")
        style = Paint.Style.STROKE
        strokeWidth = 6f
    }
    private val crossPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
        color = Color.parseColor("#EA4335")
        style = Paint.Style.STROKE
        strokeWidth = 3f
    }
    private val path = Path()
    private val loupeClip = Path()

    fun setPreviewBitmapAndQuad(preview: Bitmap, quad: DocumentQuad) {
        val old = displayBitmap
        displayBitmap = preview
        if (old != null && old !== preview && !old.isRecycled) old.recycle()

        pts[0].set(quad.tl.x, quad.tl.y)
        pts[1].set(quad.tr.x, quad.tr.y)
        pts[2].set(quad.br.x, quad.br.y)
        pts[3].set(quad.bl.x, quad.bl.y)
        computeImageRect()
        invalidate()
    }

    fun setPreviewBitmap(preview: Bitmap) {
        val old = displayBitmap
        displayBitmap = preview
        if (old != null && old !== preview && !old.isRecycled) old.recycle()
        computeImageRect()
        invalidate()
    }

    fun releaseBitmap() {
        val old = displayBitmap
        displayBitmap = null
        if (old != null && !old.isRecycled) old.recycle()
    }

    fun currentQuad(): DocumentQuad = DocumentQuad(
        PointF(pts[0].x, pts[0].y),
        PointF(pts[1].x, pts[1].y),
        PointF(pts[2].x, pts[2].y),
        PointF(pts[3].x, pts[3].y),
    )

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        computeImageRect()
    }

    private fun computeImageRect() {
        val bmp = displayBitmap ?: return
        if (bmp.isRecycled || width <= 0 || height <= 0) return
        val pad = 24f
        val availW = (width - pad * 2).coerceAtLeast(1f)
        val availH = (height - pad * 2).coerceAtLeast(1f)
        val s = min(availW / bmp.width.toFloat(), availH / bmp.height.toFloat())
        val dw = bmp.width * s
        val dh = bmp.height * s
        val left = (width - dw) / 2f
        val top = (height - dh) / 2f
        imgRect.set(left, top, left + dw, top + dh)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val bmp = displayBitmap ?: return
        if (bmp.isRecycled) return
        if (imgRect.isEmpty) computeImageRect()
        canvas.drawBitmap(bmp, null, imgRect, bmpPaint)

        path.reset()
        path.moveTo(imgRect.left + pts[0].x * imgRect.width(), imgRect.top + pts[0].y * imgRect.height())
        for (i in 1..3) {
            path.lineTo(imgRect.left + pts[i].x * imgRect.width(), imgRect.top + pts[i].y * imgRect.height())
        }
        path.close()
        canvas.drawPath(path, fillPaint)
        canvas.drawPath(path, linePaint)

        for (i in 0..3) {
            val cx = imgRect.left + pts[i].x * imgRect.width()
            val cy = imgRect.top + pts[i].y * imgRect.height()
            canvas.drawCircle(cx, cy, 24f, handleOuter)
            canvas.drawCircle(cx, cy, 16f, handleInner)
        }

        // Floating 2.5x Corner Magnifier Loupe while dragging a handle
        if (draggingIndex in 0..3) {
            val p = pts[draggingIndex]
            val radius = (min(width, height) * 0.14f).coerceIn(96f, 150f)
            val loupeCx = if (p.x < 0.5f) width - radius - 28f else radius + 28f
            val loupeCy = radius + 28f

            val bx = p.x * bmp.width
            val by = p.y * bmp.height
            val halfSrc = radius / 2.5f
            val srcRect = android.graphics.Rect(
                (bx - halfSrc).toInt().coerceIn(0, max(1, bmp.width - 1)),
                (by - halfSrc).toInt().coerceIn(0, max(1, bmp.height - 1)),
                (bx + halfSrc).toInt().coerceIn(1, bmp.width),
                (by + halfSrc).toInt().coerceIn(1, bmp.height),
            )
            val dstRect = RectF(loupeCx - radius, loupeCy - radius, loupeCx + radius, loupeCy + radius)

            canvas.save()
            loupeClip.reset()
            loupeClip.addCircle(loupeCx, loupeCy, radius, Path.Direction.CW)
            canvas.clipPath(loupeClip)
            canvas.drawColor(Color.BLACK)
            canvas.drawBitmap(bmp, srcRect, dstRect, bmpPaint)
            canvas.drawLine(loupeCx - 24f, loupeCy, loupeCx + 24f, loupeCy, crossPaint)
            canvas.drawLine(loupeCx, loupeCy - 24f, loupeCx, loupeCy + 24f, crossPaint)
            canvas.restore()
            canvas.drawCircle(loupeCx, loupeCy, radius, loupeBorder)
        }
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        if (imgRect.isEmpty) return false
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                var bestIdx = -1
                var bestDist = 96f // generous 48dp touch radius
                for (i in 0..3) {
                    val cx = imgRect.left + pts[i].x * imgRect.width()
                    val cy = imgRect.top + pts[i].y * imgRect.height()
                    val d = hypot(event.x - cx, event.y - cy)
                    if (d < bestDist) {
                        bestDist = d
                        bestIdx = i
                    }
                }
                draggingIndex = bestIdx
                if (draggingIndex >= 0) {
                    performHapticFeedback(HapticFeedbackConstants.CLOCK_TICK)
                    invalidate()
                }
                return draggingIndex >= 0
            }
            MotionEvent.ACTION_MOVE -> {
                if (draggingIndex in 0..3) {
                    val nx = ((event.x - imgRect.left) / imgRect.width()).coerceIn(0.01f, 0.99f)
                    val ny = ((event.y - imgRect.top) / imgRect.height()).coerceIn(0.01f, 0.99f)
                    candidatePt.set(nx, ny)
                    val tl = if (draggingIndex == 0) candidatePt else pts[0]
                    val tr = if (draggingIndex == 1) candidatePt else pts[1]
                    val br = if (draggingIndex == 2) candidatePt else pts[2]
                    val bl = if (draggingIndex == 3) candidatePt else pts[3]
                    // Enforce strict convexity so corners can never cross into a self-intersecting bow-tie
                    if (DocumentQuad.isPolygonConvex(tl, tr, br, bl)) {
                        pts[draggingIndex].set(nx, ny)
                        invalidate()
                    }
                    return true
                }
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                draggingIndex = -1
                invalidate()
            }
        }
        return super.onTouchEvent(event)
    }
}
