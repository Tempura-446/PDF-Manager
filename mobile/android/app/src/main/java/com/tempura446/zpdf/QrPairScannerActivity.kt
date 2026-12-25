// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.Manifest
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.Paint
import android.graphics.PorterDuff
import android.graphics.PorterDuffXfermode
import android.graphics.RectF
import android.graphics.Typeface
import android.os.Bundle
import android.view.Gravity
import android.view.View
import android.widget.FrameLayout
import android.widget.LinearLayout
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import androidx.appcompat.app.AppCompatDelegate
import androidx.camera.core.Camera
import androidx.camera.core.CameraSelector
import androidx.camera.core.ImageAnalysis
import androidx.camera.core.Preview
import androidx.camera.lifecycle.ProcessCameraProvider
import androidx.camera.view.PreviewView
import androidx.core.content.ContextCompat
import com.google.mlkit.vision.barcode.BarcodeScannerOptions
import com.google.mlkit.vision.barcode.BarcodeScanning
import com.google.mlkit.vision.barcode.common.Barcode
import com.google.mlkit.vision.common.InputImage
import java.util.concurrent.Executors
import java.util.concurrent.atomic.AtomicBoolean

/**
 * Full-screen native CameraX + ML Kit on-device QR Code scanner for instant ZPDF Desktop pairing.
 * Supports pairing unlimited computers — just scan the QR code in ZPDF Desktop's "Connect Phone" dialog.
 */
class QrPairScannerActivity : AppCompatActivity() {

    private lateinit var previewView: PreviewView
    private lateinit var statusText: TextView
    private lateinit var torchBtn: TextView
    private var camera: Camera? = null
    private var cameraProvider: ProcessCameraProvider? = null
    private var torchEnabled: Boolean = false
    @Volatile
    private var scannerInitialized: Boolean = false
    private val handled = AtomicBoolean(false)
    private val analyzerExecutor = Executors.newSingleThreadExecutor()

    private val barcodeScanner by lazy {
        scannerInitialized = true
        val opts = BarcodeScannerOptions.Builder()
            .setBarcodeFormats(Barcode.FORMAT_QR_CODE)
            .build()
        BarcodeScanning.getClient(opts)
    }

    private val cameraPermLauncher =
        registerForActivityResult(ActivityResultContracts.RequestPermission()) { granted ->
            if (granted) {
                startCamera()
            } else {
                Toast.makeText(this, getString(R.string.code_permission), Toast.LENGTH_LONG).show()
                finish()
            }
        }

    /** Dark, like the camera's picture. (Set here, this screen has settings of its own and changes no other's.) */
    override fun attachBaseContext(newBase: Context) {
        delegate.localNightMode = AppCompatDelegate.MODE_NIGHT_YES
        super.attachBaseContext(newBase)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = FrameLayout(this).apply {
            setBackgroundColor(Color.BLACK)
        }

        previewView = PreviewView(this).apply {
            implementationMode = PreviewView.ImplementationMode.COMPATIBLE
            scaleType = PreviewView.ScaleType.FILL_CENTER
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.MATCH_PARENT
            )
        }
        root.addView(previewView)
        root.addView(QrReticleOverlay(this))

        // Top controls bar
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setPadding(dp(16), dp(40), dp(16), dp(12))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.TOP
            )
        }
        val closeBtn = TextView(this).apply {
            text = getString(R.string.close)
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = UiTokens.rippleBg(this@QrPairScannerActivity, "#CC111827", 10, "#4B5563")
            setPadding(dp(14), dp(8), dp(14), dp(8))
            setOnClickListener { finish() }
        }
        val title = TextView(this).apply {
            text = getString(R.string.scan_code)
            textSize = 16.5f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        torchBtn = TextView(this).apply {
            text = getString(R.string.light_off)
            textSize = 14f
            setTypeface(null, Typeface.BOLD)
            setTextColor(Color.WHITE)
            background = UiTokens.rippleBg(this@QrPairScannerActivity, "#CC111827", 10, "#4B5563")
            setPadding(dp(14), dp(8), dp(14), dp(8))
            setOnClickListener {
                val cam = camera ?: return@setOnClickListener
                if (!cam.cameraInfo.hasFlashUnit()) {
                    Toast.makeText(this@QrPairScannerActivity, getString(R.string.light_none), Toast.LENGTH_SHORT).show()
                    return@setOnClickListener
                }
                torchEnabled = !torchEnabled
                cam.cameraControl.enableTorch(torchEnabled)
                text = if (torchEnabled) getString(R.string.light_on) else getString(R.string.light_off)
                setTextColor(if (torchEnabled) Color.parseColor("#FACC15") else Color.WHITE)
            }
        }
        topBar.addView(closeBtn)
        topBar.addView(title)
        topBar.addView(torchBtn)
        root.addView(topBar)

        // Bottom hint card
        statusText = TextView(this).apply {
            text = getString(R.string.code_how)
            textSize = 13.5f
            setTextColor(Color.WHITE)
            gravity = Gravity.CENTER
            background = UiTokens.shapeBg(this@QrPairScannerActivity, "#CC111827", 14, "#374151")
            setPadding(dp(16), dp(12), dp(16), dp(12))
            layoutParams = FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT,
                FrameLayout.LayoutParams.WRAP_CONTENT,
                Gravity.BOTTOM
            ).apply {
                setMargins(dp(20), 0, dp(20), dp(40))
            }
        }
        root.addView(statusText)

        setContentView(root)

        if (ContextCompat.checkSelfPermission(this, Manifest.permission.CAMERA) == PackageManager.PERMISSION_GRANTED) {
            startCamera()
        } else {
            cameraPermLauncher.launch(Manifest.permission.CAMERA)
        }
    }

    @SuppressLint("UnsafeOptInUsageError")
    private fun startCamera() {
        val future = ProcessCameraProvider.getInstance(this)
        future.addListener({
            if (isFinishing || isDestroyed) return@addListener
            try {
                val provider = future.get()
                cameraProvider = provider
                val preview = Preview.Builder().build().also {
                    it.setSurfaceProvider(previewView.surfaceProvider)
                }
                val analysis = ImageAnalysis.Builder()
                    .setBackpressureStrategy(ImageAnalysis.STRATEGY_KEEP_ONLY_LATEST)
                    .build()
                analysis.setAnalyzer(analyzerExecutor) { imageProxy ->
                    if (handled.get() || isFinishing || isDestroyed) {
                        imageProxy.close()
                        return@setAnalyzer
                    }
                    val mediaImage = imageProxy.image
                    if (mediaImage == null) {
                        imageProxy.close()
                        return@setAnalyzer
                    }
                    try {
                        val input = InputImage.fromMediaImage(mediaImage, imageProxy.imageInfo.rotationDegrees)
                        barcodeScanner.process(input)
                            .addOnSuccessListener { barcodes ->
                                for (bc in barcodes) {
                                    val raw = bc.rawValue?.trim().orEmpty()
                                    if (raw.isEmpty()) continue
                                    val parsed = PairedComputersStore.parsePairingPayload(raw)
                                    if (parsed != null && handled.compareAndSet(false, true)) {
                                        val (normUrl, name) = parsed
                                        runOnUiThread {
                                            if (isFinishing || isDestroyed) return@runOnUiThread
                                            val res = Intent().apply {
                                                putExtra(EXTRA_SCANNED_URL, normUrl)
                                                putExtra(EXTRA_SCANNED_NAME, name)
                                            }
                                            setResult(RESULT_OK, res)
                                            finish()
                                        }
                                        return@addOnSuccessListener
                                    }
                                }
                            }
                            .addOnCompleteListener {
                                imageProxy.close()
                            }
                    } catch (_: Exception) {
                        imageProxy.close()
                    }
                }
                provider.unbindAll()
                camera = provider.bindToLifecycle(this, CameraSelector.DEFAULT_BACK_CAMERA, preview, analysis)
            } catch (e: Exception) {
                runOnUiThread {
                    if (isFinishing || isDestroyed) return@runOnUiThread
                    Toast.makeText(this, getString(R.string.camera_failed, e.said(this)), Toast.LENGTH_LONG).show()
                    finish()
                }
            }
        }, ContextCompat.getMainExecutor(this))
    }

    override fun onDestroy() {
        super.onDestroy()
        handled.set(true)
        try { cameraProvider?.unbindAll() } catch (_: Exception) {}
        if (scannerInitialized) {
            try {
                analyzerExecutor.execute {
                    try { barcodeScanner.close() } catch (_: Exception) {}
                }
            } catch (_: Exception) {
                try { barcodeScanner.close() } catch (_: Exception) {}
            }
        }
        analyzerExecutor.shutdown()
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private class QrReticleOverlay(context: android.content.Context) : View(context) {
        private val scrimPaint = Paint().apply {
            color = Color.parseColor("#88000000")
            style = Paint.Style.FILL
        }
        private val clearPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            xfermode = PorterDuffXfermode(PorterDuff.Mode.CLEAR)
        }
        private val cornerPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = Color.parseColor("#22C55E")
            style = Paint.Style.STROKE
            strokeWidth = 9f
            strokeCap = Paint.Cap.ROUND
        }

        init {
            setLayerType(LAYER_TYPE_SOFTWARE, null)
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val w = width.toFloat()
            val h = height.toFloat()
            val side = minOf(w, h) * 0.66f
            val left = (w - side) / 2f
            val top = (h - side) / 2f - h * 0.04f
            val box = RectF(left, top, left + side, top + side)

            canvas.drawRect(0f, 0f, w, h, scrimPaint)
            canvas.drawRoundRect(box, 28f, 28f, clearPaint)

            val arm = side * 0.14f
            // Top-left
            canvas.drawLine(box.left, box.top + arm, box.left, box.top, cornerPaint)
            canvas.drawLine(box.left, box.top, box.left + arm, box.top, cornerPaint)
            // Top-right
            canvas.drawLine(box.right - arm, box.top, box.right, box.top, cornerPaint)
            canvas.drawLine(box.right, box.top, box.right, box.top + arm, cornerPaint)
            // Bottom-left
            canvas.drawLine(box.left, box.bottom - arm, box.left, box.bottom, cornerPaint)
            canvas.drawLine(box.left, box.bottom, box.left + arm, box.bottom, cornerPaint)
            // Bottom-right
            canvas.drawLine(box.right - arm, box.bottom, box.right, box.bottom, cornerPaint)
            canvas.drawLine(box.right, box.bottom - arm, box.right, box.bottom, cornerPaint)
        }
    }

    companion object {
        const val EXTRA_SCANNED_URL = "extra_scanned_url"
        const val EXTRA_SCANNED_NAME = "extra_scanned_name"
    }
}
