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
import android.os.Bundle
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.widget.FrameLayout
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.FocusMeteringAction
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.ImageCapture
import androidx.camera.core.ImageCaptureException
import androidx.camera.core.ImageProxy
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import androidx.core.content.FileProvider
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsCompat
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.Executors
import kotlin.math.hypot
import kotlin.math.max
import kotlin.math.min

/**
 * ZPDF Pro Live Document Scanner (100% Offline, CameraX):
 * - Real-time document edge & 4-corner quad detection
 * - Automatic stability-based Auto-Snap ("Hold still… Snapping!") with ON/OFF toggle
 * - Manual shutter + Flash/Torch toggle
 * - Interactive draggable 4-corner perspective dewarp crop + 4 pro scan filters
 * - Multi-page batch capture straight into a crisp PDF
 */
class CameraScannerActivity : AppCompatActivity() {

    private lateinit var rootFrame: FrameLayout
    private lateinit var cameraStage: FrameLayout
    private lateinit var reviewStage: LinearLayout
    private lateinit var previewView: PreviewView
    private lateinit var liveOverlay: LiveEdgeOverlayView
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

    // Live edge smoothing & auto-snap stability state
    @Volatile
    private var smoothedQuad: DocumentQuad? = null
    @Volatile
    private var stableFrames = 0
    private var lastFrameMs = 0L

    // Captured & processed multi-page scan session
    private val processedPageUris = mutableListOf<Uri>()
    private var rawCapturedBitmap: Bitmap? = null
    private var currentPageCommitted = false
    private var reviewQuad: DocumentQuad = DocumentQuad.defaultInset()
    private var activeFilter: ScanFilter = ScanFilter.MAGIC_COLOR
    private var reviewRotationDeg = 0

    private val requestCameraPermLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                startCamera()
            } else {
                Toast.makeText(this, "Camera permission is required for live document scanning.", Toast.LENGTH_LONG).show()
                finish()
            }
        }

    private val createPdfLauncher =
        registerForActivityResult(ActivityResultContracts.CreateDocument("application/pdf")) { destUri ->
            if (destUri == null || processedPageUris.isEmpty()) return@registerForActivityResult
            val pages = processedPageUris.toList()
            Toast.makeText(this, "Building ${pages.size}-page scanned PDF…", Toast.LENGTH_SHORT).show()
            workerExecutor.execute {
                try {
                    val count = MobilePdfTools.imagesToPdf(this, pages, destUri, enhanceScan = false)
                    runOnUiThread {
                        Toast.makeText(this, "Saved $count-page scanned PDF!", Toast.LENGTH_LONG).show()
                        OfflinePdfActivity.launch(this, destUri)
                        finish()
                    }
                } catch (e: Exception) {
                    runOnUiThread {
                        Toast.makeText(this, "Failed to save PDF: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            }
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
        liveOverlay = LiveEdgeOverlayView(this).apply {
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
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
            this, R.drawable.ic_zpdf_back, "Close Scanner", fillHex = UiTokens.SURFACE_FLOATING, sizeDp = 44
        ) { finish() }
        autoSnapPill = makeHudPill("Auto-Snap: ON", UiTokens.ACCENT_GREEN) {
            autoSnapEnabled = !autoSnapEnabled
            stableFrames = 0
            autoSnapPill.text = if (autoSnapEnabled) "Auto-Snap: ON" else "Auto-Snap: OFF"
            autoSnapPill.setTextColor(UiTokens.color(if (autoSnapEnabled) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY))
        }
        torchPill = makeHudPill("Flash: OFF", UiTokens.TEXT_PRIMARY) {
            torchEnabled = !torchEnabled
            boundCamera?.cameraControl?.enableTorch(torchEnabled)
            torchPill.text = if (torchEnabled) "Flash: ON" else "Flash: OFF"
            torchPill.setTextColor(UiTokens.color(if (torchEnabled) UiTokens.ACCENT_AMBER else UiTokens.TEXT_PRIMARY))
        }
        topHud.addView(closeBtn)
        topHud.addView(View(this).apply { layoutParams = LinearLayout.LayoutParams(0, 1, 1f) })
        topHud.addView(autoSnapPill)
        topHud.addView(torchPill)

        statusPill = TextView(this).apply {
            text = "Point at a document — auto-detecting edges…"
            textSize = 13f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            background = UiTokens.shapeBg(this@CameraScannerActivity, "#B30E1117", 18, UiTokens.BORDER_STRONG)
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
            text = "0 pages"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }

        // 72dp tactile camera shutter button
        val shutterOuter = FrameLayout(this).apply {
            layoutParams = LinearLayout.LayoutParams(dp(72), dp(72))
            background = UiTokens.shapeBg(this@CameraScannerActivity, "#00000000", 36, "#FFFFFF")
            contentDescription = "Capture Document Page"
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
            text = "Save PDF"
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
        cameraStage.addView(liveOverlay)
        cameraStage.addView(topHud)
        cameraStage.addView(statusPill)
        cameraStage.addView(bottomDock)

        // === 2. REVIEW, 4-CORNER PERSPECTIVE CROP & PRO FILTERS STAGE ===
        reviewStage = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            visibility = View.GONE
            setBackgroundColor(UiTokens.color(UiTokens.BG_CANVAS))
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
            text = "Drag corners to adjust · Choose filter"
            textSize = 14.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_PRIMARY))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        })
        revTop.addView(makeHudPill("Rotate 90°", UiTokens.TEXT_PRIMARY) {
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
            text = "Retake"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.TEXT_SECONDARY))
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@CameraScannerActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.BORDER_SUBTLE)
            setPadding(dp(14), dp(10), dp(14), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 0.85f).apply {
                setMargins(0, 0, dp(6), 0)
            }
            setOnClickListener { exitReviewToCamera() }
        })
        revActions.addView(TextView(this).apply {
            text = "+ Scan Next"
            textSize = 13.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(UiTokens.color(UiTokens.ACCENT_BLUE))
            gravity = Gravity.CENTER
            minimumHeight = dp(48)
            background = UiTokens.rippleBg(this@CameraScannerActivity, UiTokens.SURFACE_ELEVATED, 12, UiTokens.ACCENT_BLUE)
            setPadding(dp(12), dp(10), dp(12), dp(10))
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1.05f).apply {
                setMargins(dp(3), 0, dp(3), 0)
            }
            setOnClickListener { commitCurrentPage(finishAndSave = false) }
        })
        revActions.addView(TextView(this).apply {
            text = "Save PDF"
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
        reviewStage.addView(revActions)

        rootFrame.addView(cameraStage)
        rootFrame.addView(reviewStage)
        setContentView(rootFrame)

        ViewCompat.setOnApplyWindowInsetsListener(rootFrame) { v, insets ->
            val bars = insets.getInsets(WindowInsetsCompat.Type.systemBars())
            v.setPadding(bars.left, bars.top, bars.right, bars.bottom)
            insets
        }

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startCamera()
        } else {
            requestCameraPermLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            try {
                val provider = future.get()
                cameraProvider = provider
                val preview = Preview.Builder().build().also {
                    it.surfaceProvider = previewView.surfaceProvider
                }
                val capture = ImageCapture.Builder()
                    .setCaptureMode(ImageCapture.CAPTURE_MODE_MINIMIZE_LATENCY)
                    .build()
                imageCapture = capture

                val analysis = ImageAnalysis.Builder()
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
                Toast.makeText(this, "Could not start camera: ${e.message}", Toast.LENGTH_LONG).show()
                finish()
            }
        }, ContextCompat.getMainExecutor(this))
    }

    private fun analyzeFrame(proxy: ImageProxy) {
        try {
            if (inReviewMode || captureInFlight) return
            val now = System.currentTimeMillis()
            if (now - lastFrameMs < 110L) return // ~9 fps analysis for low battery & zero UI lag
            lastFrameMs = now

            val plane = proxy.planes.firstOrNull() ?: return
            val buf = plane.buffer
            val bytes = ByteArray(buf.remaining())
            buf.get(bytes)

            val rot = proxy.imageInfo.rotationDegrees
            val uprightW = if (rot == 90 || rot == 270) proxy.height else proxy.width
            val uprightH = if (rot == 90 || rot == 270) proxy.width else proxy.height

            val detected = DocumentScannerEngine.detectQuadFromLuma(
                yBytes = bytes,
                srcW = proxy.width,
                srcH = proxy.height,
                rowStride = plane.rowStride,
                rotationDegrees = rot,
            )

            if (detected == null) {
                smoothedQuad = null
                stableFrames = 0
                runOnUiThread {
                    if (inReviewMode) return@runOnUiThread
                    liveOverlay.updateQuad(null, 0f, uprightW, uprightH)
                    statusPill.text = "Point at a document — auto-detecting edges…"
                }
                return
            }

            val prev = smoothedQuad
            val next = if (prev == null) detected else prev.smoothTowards(detected, 0.35f)
            val delta = prev?.maxCornerDelta(next) ?: 1f
            smoothedQuad = next

            if (autoSnapEnabled && delta < 0.026f) {
                stableFrames++
            } else {
                stableFrames = max(0, stableFrames - 1)
            }

            val requiredFrames = 8 // ~0.9s rock-steady hold
            val progress = if (autoSnapEnabled) (stableFrames.toFloat() / requiredFrames.toFloat()).coerceIn(0f, 1f) else 0f

            runOnUiThread {
                if (inReviewMode) return@runOnUiThread
                liveOverlay.updateQuad(next, progress, uprightW, uprightH)
                statusPill.text = when {
                    !autoSnapEnabled -> "Edges locked — tap shutter to scan"
                    progress >= 0.85f -> "Snapping!"
                    progress >= 0.25f -> "Hold still… auto-snapping"
                    else -> "Document found — hold steady"
                }
                if (autoSnapEnabled && stableFrames >= requiredFrames && !captureInFlight) {
                    stableFrames = 0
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
        statusPill.text = "Capturing…"

        val outFile = File(cacheDir, "raw_scan_${System.nanoTime()}.jpg")
        val opts = ImageCapture.OutputFileOptions.Builder(outFile).build()
        capture.takePicture(
            opts,
            workerExecutor,
            object : ImageCapture.OnImageSavedCallback {
                override fun onImageSaved(outputFileResults: ImageCapture.OutputFileResults) {
                    try {
                        val decoded = decodeUprightBitmap(outFile, maxDim = 2200)
                        outFile.delete()
                        if (decoded == null) {
                            runOnUiThread {
                                captureInFlight = false
                                Toast.makeText(this@CameraScannerActivity, "Capture failed — try again.", Toast.LENGTH_SHORT).show()
                            }
                            return
                        }
                        val detected = DocumentScannerEngine.detectQuadFromBitmap(decoded)
                            ?: smoothedQuad
                            ?: DocumentQuad.defaultInset(0.06f)
                        runOnUiThread {
                            captureInFlight = false
                            enterReviewMode(decoded, detected)
                        }
                    } catch (e: Exception) {
                        runOnUiThread {
                            captureInFlight = false
                            Toast.makeText(this@CameraScannerActivity, "Scan error: ${e.message}", Toast.LENGTH_SHORT).show()
                        }
                    }
                }

                override fun onError(exception: ImageCaptureException) {
                    outFile.delete()
                    runOnUiThread {
                        captureInFlight = false
                        Toast.makeText(this@CameraScannerActivity, "Capture failed: ${exception.message}", Toast.LENGTH_SHORT).show()
                    }
                }
            }
        )
    }

    private fun decodeUprightBitmap(file: File, maxDim: Int): Bitmap? {
        val opts = BitmapFactory.Options().apply { inJustDecodeBounds = true }
        BitmapFactory.decodeFile(file.absolutePath, opts)
        var sample = 1
        while (max(opts.outWidth, opts.outHeight) / (sample * 2) >= maxDim) sample *= 2
        val dec = BitmapFactory.decodeFile(file.absolutePath, BitmapFactory.Options().apply { inSampleSize = sample })
            ?: return null
        // Read EXIF orientation if present
        val rot = try {
            val exif = android.media.ExifInterface(file.absolutePath)
            when (exif.getAttributeInt(android.media.ExifInterface.TAG_ORIENTATION, android.media.ExifInterface.ORIENTATION_NORMAL)) {
                android.media.ExifInterface.ORIENTATION_ROTATE_90 -> 90
                android.media.ExifInterface.ORIENTATION_ROTATE_180 -> 180
                android.media.ExifInterface.ORIENTATION_ROTATE_270 -> 270
                else -> 0
            }
        } catch (_: Exception) {
            0
        }
        if (rot == 0) return dec
        val m = Matrix().apply { postRotate(rot.toFloat()) }
        val rotated = Bitmap.createBitmap(dec, 0, 0, dec.width, dec.height, m, true)
        if (rotated !== dec) dec.recycle()
        return rotated
    }

    private fun enterReviewMode(bmp: Bitmap, quad: DocumentQuad) {
        inReviewMode = true
        currentPageCommitted = false
        rawCapturedBitmap?.recycle()
        rawCapturedBitmap = bmp
        reviewQuad = quad
        reviewRotationDeg = 0
        cropView.setImageAndQuad(bmp, quad, activeFilter)
        cameraStage.visibility = View.GONE
        reviewStage.visibility = View.VISIBLE
    }

    private fun exitReviewToCamera() {
        inReviewMode = false
        stableFrames = 0
        smoothedQuad = null
        liveOverlay.updateQuad(null, 0f)
        reviewStage.visibility = View.GONE
        cameraStage.visibility = View.VISIBLE
    }

    private fun rotateCapturedBitmap() {
        val cur = rawCapturedBitmap ?: return
        val m = Matrix().apply { postRotate(90f) }
        val rot = Bitmap.createBitmap(cur, 0, 0, cur.width, cur.height, m, true)
        if (rot !== cur) cur.recycle()
        rawCapturedBitmap = rot
        reviewQuad = DocumentScannerEngine.detectQuadFromBitmap(rot) ?: DocumentQuad.defaultInset(0.06f)
        cropView.setImageAndQuad(rot, reviewQuad, activeFilter)
    }

    private fun rebuildFilterRow() {
        filterRow.removeAllViews()
        for (f in ScanFilter.values()) {
            val active = (f == activeFilter)
            filterRow.addView(TextView(this).apply {
                text = f.label
                textSize = 12.5f
                setTypeface(null, Typeface.BOLD)
                gravity = Gravity.CENTER
                minimumHeight = dp(40)
                setTextColor(if (active) Color.WHITE else UiTokens.color(UiTokens.TEXT_SECONDARY))
                background = UiTokens.rippleBg(
                    this@CameraScannerActivity,
                    if (active) UiTokens.BRAND_PRIMARY else UiTokens.SURFACE_ELEVATED,
                    10,
                    strokeHex = if (active) null else UiTokens.BORDER_SUBTLE
                )
                setPadding(dp(10), dp(8), dp(10), dp(8))
                layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f).apply {
                    setMargins(dp(3), 0, dp(3), 0)
                }
                setOnClickListener {
                    activeFilter = f
                    rebuildFilterRow()
                    rawCapturedBitmap?.let { bmp -> cropView.setImageAndQuad(bmp, cropView.currentQuad(), activeFilter) }
                }
            })
        }
    }

    private fun commitCurrentPage(finishAndSave: Boolean) {
        if (commitInFlight) return
        if (currentPageCommitted && finishAndSave && processedPageUris.isNotEmpty()) {
            launchSaveMultiPagePdf()
            return
        }
        val orig = rawCapturedBitmap ?: return
        if (orig.isRecycled) return
        val bmpCopy = orig.copy(orig.config ?: Bitmap.Config.ARGB_8888, false) ?: return
        val quad = cropView.currentQuad()
        val filter = activeFilter
        commitInFlight = true
        Toast.makeText(this, "Straightening & enhancing page…", Toast.LENGTH_SHORT).show()
        workerExecutor.execute {
            try {
                val dewarped = DocumentScannerEngine.perspectiveDewarp(bmpCopy, quad, maxDim = 2200)
                val filtered = DocumentScannerEngine.applyScanFilter(dewarped, filter)
                if (filtered !== dewarped) dewarped.recycle()
                val scanDir = File(cacheDir, "pro_scans").apply { mkdirs() }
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
                    updatePageCounterUi()
                    if (finishAndSave) {
                        launchSaveMultiPagePdf()
                    } else {
                        currentPageCommitted = false
                        exitReviewToCamera()
                        Toast.makeText(this, "Page ${processedPageUris.size} added! Point at next page.", Toast.LENGTH_SHORT).show()
                    }
                }
            } catch (e: Exception) {
                runOnUiThread {
                    commitInFlight = false
                    if (!isFinishing && !isDestroyed) {
                        Toast.makeText(this, "Processing failed: ${e.message}", Toast.LENGTH_LONG).show()
                    }
                }
            } finally {
                if (!bmpCopy.isRecycled) bmpCopy.recycle()
            }
        }
    }

    private fun updatePageCounterUi() {
        val n = processedPageUris.size
        pageCountPill.text = if (n == 1) "1 page" else "$n pages"
        pageCountPill.setTextColor(UiTokens.color(if (n > 0) UiTokens.ACCENT_GREEN else UiTokens.TEXT_SECONDARY))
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
        background = UiTokens.rippleBg(this@CameraScannerActivity, UiTokens.SURFACE_FLOATING, 12, UiTokens.BORDER_STRONG)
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
        rawCapturedBitmap?.recycle()
        rawCapturedBitmap = null
        cameraProvider?.unbindAll()
        cameraExecutor.shutdown()
        workerExecutor.shutdown()
    }

    companion object {
        fun launch(context: Context) {
            context.startActivity(Intent(context, CameraScannerActivity::class.java))
        }
    }
}

/**
 * Translucent live document edge quad overlay with exact FILL_CENTER sensor-to-view mapping,
 * Tap-to-Focus ring, and Auto-Snap stability indicator.
 */
private class LiveEdgeOverlayView(context: Context) : View(context) {
    private var quad: DocumentQuad? = null
    private var snapProgress: Float = 0f
    private var srcImgW: Int = 0
    private var srcImgH: Int = 0
    private var focusX: Float = -1f
    private var focusY: Float = -1f
    private var focusUntilMs: Long = 0L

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

    fun updateQuad(newQuad: DocumentQuad?, progress: Float, imgW: Int = srcImgW, imgH: Int = srcImgH) {
        quad = newQuad
        snapProgress = progress
        if (imgW > 0 && imgH > 0) {
            srcImgW = imgW
            srcImgH = imgH
        }
        invalidate()
    }

    fun showFocusRing(x: Float, y: Float) {
        focusX = x
        focusY = y
        focusUntilMs = System.currentTimeMillis() + 900L
        invalidate()
        postDelayed({ invalidate() }, 920L)
    }

    override fun onDraw(canvas: Canvas) {
        super.onDraw(canvas)
        val w = width.toFloat()
        val h = height.toFloat()
        if (w <= 0f || h <= 0f) return

        // Draw transient Tap-to-Focus ring
        if (System.currentTimeMillis() < focusUntilMs && focusX >= 0f) {
            canvas.drawCircle(focusX, focusY, 54f, focusPaint)
        }

        val q = quad ?: return

        // Exact PreviewView FILL_CENTER transform so quad aligns pixel-for-pixel on every aspect ratio
        val mapX: (Float) -> Float
        val mapY: (Float) -> Float
        if (srcImgW > 0 && srcImgH > 0) {
            val scale = max(w / srcImgW.toFloat(), h / srcImgH.toFloat())
            val drawnW = srcImgW * scale
            val drawnH = srcImgH * scale
            val dx = (w - drawnW) / 2f
            val dy = (h - drawnH) / 2f
            mapX = { nx -> dx + nx * drawnW }
            mapY = { ny -> dy + ny * drawnH }
        } else {
            mapX = { nx -> nx * w }
            mapY = { ny -> ny * h }
        }

        val locked = snapProgress >= 0.25f
        val accent = if (locked) Color.parseColor("#22C55E") else Color.parseColor("#38BDF8")
        fillPaint.color = if (locked) Color.parseColor("#3322C55E") else Color.parseColor("#2638BDF8")
        strokePaint.color = accent
        cornerPaint.color = accent

        path.reset()
        path.moveTo(mapX(q.tl.x), mapY(q.tl.y))
        path.lineTo(mapX(q.tr.x), mapY(q.tr.y))
        path.lineTo(mapX(q.br.x), mapY(q.br.y))
        path.lineTo(mapX(q.bl.x), mapY(q.bl.y))
        path.close()

        canvas.drawPath(path, fillPaint)
        canvas.drawPath(path, strokePaint)

        for (pt in arrayOf(q.tl, q.tr, q.br, q.bl)) {
            canvas.drawCircle(mapX(pt.x), mapY(pt.y), 14f, cornerPaint)
        }

        if (snapProgress > 0.02f) {
            val barW = w * 0.56f
            val barH = 12f
            val left = (w - barW) / 2f
            val top = h - 240f
            canvas.drawRoundRect(RectF(left, top, left + barW, top + barH), 6f, 6f, barBgPaint)
            canvas.drawRoundRect(RectF(left, top, left + barW * snapProgress, top + barH), 6f, 6f, barFillPaint)
        }
    }
}

/**
 * Interactive 4-corner perspective crop view with live scan-filter preview, 48dp draggable handles,
 * and a floating 2.5x Corner Magnifier Loupe so your thumb never covers the paper corner.
 */
private class InteractiveQuadCropView(context: Context) : View(context) {
    private var displayBitmap: Bitmap? = null
    private val imgRect = RectF()
    private val pts = arrayOf(PointF(0.08f, 0.08f), PointF(0.92f, 0.08f), PointF(0.92f, 0.92f), PointF(0.08f, 0.92f))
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

    fun setImageAndQuad(raw: Bitmap, quad: DocumentQuad, filter: ScanFilter) {
        displayBitmap?.recycle()
        // Lightweight preview bitmap with live filter applied
        val scale = min(1f, 1100f / max(raw.width, raw.height).toFloat())
        val preview = if (scale < 0.99f) {
            Bitmap.createScaledBitmap(raw, max(1, (raw.width * scale).toInt()), max(1, (raw.height * scale).toInt()), true)
        } else {
            raw.copy(Bitmap.Config.ARGB_8888, false)
        }
        val filtered = DocumentScannerEngine.applyScanFilter(preview, filter)
        if (filtered !== preview) preview.recycle()
        displayBitmap = filtered

        pts[0].set(quad.tl.x, quad.tl.y)
        pts[1].set(quad.tr.x, quad.tr.y)
        pts[2].set(quad.br.x, quad.br.y)
        pts[3].set(quad.bl.x, quad.bl.y)
        computeImageRect()
        invalidate()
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
        if (width <= 0 || height <= 0) return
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
                if (draggingIndex >= 0) invalidate()
                return draggingIndex >= 0
            }
            MotionEvent.ACTION_MOVE -> {
                if (draggingIndex in 0..3) {
                    val nx = ((event.x - imgRect.left) / imgRect.width()).coerceIn(0.01f, 0.99f)
                    val ny = ((event.y - imgRect.top) / imgRect.height()).coerceIn(0.01f, 0.99f)
                    pts[draggingIndex].set(nx, ny)
                    invalidate()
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
