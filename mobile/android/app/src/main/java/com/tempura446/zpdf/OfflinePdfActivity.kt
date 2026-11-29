// Copyright (c) 2026 Tempura-446. Licensed under the PolyForm Internal Use License 1.0.0 with a personal-use permission; see LICENSE.
package com.tempura446.zpdf

import android.app.AlertDialog
import android.content.Context
import android.content.Intent
import android.graphics.Bitmap
import android.graphics.Color
import android.graphics.ColorMatrix
import android.graphics.ColorMatrixColorFilter
import android.graphics.Matrix
import android.graphics.pdf.PdfRenderer
import android.net.Uri
import android.os.Bundle
import android.os.ParcelFileDescriptor
import android.provider.OpenableColumns
import android.text.InputType
import android.view.GestureDetector
import android.view.Gravity
import android.view.MotionEvent
import android.view.ScaleGestureDetector
import android.widget.Button
import android.widget.EditText
import android.widget.ImageView
import android.widget.LinearLayout
import android.widget.SeekBar
import android.widget.TextView
import android.widget.Toast
import androidx.activity.result.contract.ActivityResultContracts
import androidx.appcompat.app.AppCompatActivity
import java.io.File
import java.io.FileOutputStream
import java.util.concurrent.Executors
import kotlin.math.max
import kotlin.math.min

/**
 * Standalone 100% Offline Native Android PDF Reader powered by Android's C++ PdfRenderer.
 *
 * Works with zero Wi-Fi / Airplane Mode: open local PDFs from storage, pinch-to-zoom & pan,
 * swipe left/right to turn pages, SeekBar scrubber, jump to any page, persistent bookmarks,
 * last-read page resume, and Light / Sepia / Night reading themes.
 */
class OfflinePdfActivity : AppCompatActivity() {

    private lateinit var titleView: TextView
    private lateinit var pageLabel: TextView
    private lateinit var pageView: ZoomPdfImageView
    private lateinit var prevBtn: Button
    private lateinit var nextBtn: Button
    private lateinit var nightBtn: Button
    private lateinit var starBtn: Button
    private lateinit var pageSeek: SeekBar

    private val renderExecutor = Executors.newSingleThreadExecutor()
    private val renderLock = Any()
    private var renderer: PdfRenderer? = null
    private var pfd: ParcelFileDescriptor? = null
    private var tempCopy: File? = null
    private var pageIndex = 0
    private var pageCount = 0
    private var themeMode = 0 // 0=Light, 1=Sepia, 2=Night

    private val openDocLauncher =
        registerForActivityResult(ActivityResultContracts.OpenDocument()) { uri ->
            if (uri != null) {
                openPdfUri(uri)
            }
        }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)

        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            setBackgroundColor(Color.parseColor("#111318"))
            fitsSystemWindows = true
        }

        // Top toolbar
        val topBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#181C22"))
            setPadding(dp(10), dp(8), dp(10), dp(8))
        }
        titleView = TextView(this).apply {
            text = "ZPDF Offline Reader"
            setTextColor(Color.WHITE)
            textSize = 15f
            maxLines = 1
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
        }
        val openBtn = makeBarButton("Open") {
            openDocLauncher.launch(arrayOf("application/pdf"))
        }
        starBtn = makeBarButton("☆") { toggleBookmark() }
        starBtn.setOnLongClickListener {
            showBookmarksDialog()
            true
        }
        nightBtn = makeBarButton("Light") {
            themeMode = (themeMode + 1) % 3
            applyReadingTheme()
        }
        val lanBtn = makeBarButton("LAN") {
            finish()
        }
        topBar.addView(titleView)
        topBar.addView(openBtn)
        topBar.addView(starBtn)
        topBar.addView(nightBtn)
        topBar.addView(lanBtn)

        // Main pinch-zoomable page surface with swipe left/right page turning
        pageView = ZoomPdfImageView(this).apply {
            layoutParams = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                0,
                1f
            )
            setBackgroundColor(Color.parseColor("#0F1114"))
            onSwipePage = { delta -> showPage(pageIndex + delta) }
        }

        // Page scrubber bar
        pageSeek = SeekBar(this).apply {
            max = 0
            setPadding(dp(16), dp(6), dp(16), dp(2))
            setBackgroundColor(Color.parseColor("#181C22"))
            setOnSeekBarChangeListener(object : SeekBar.OnSeekBarChangeListener {
                override fun onProgressChanged(sb: SeekBar?, progress: Int, fromUser: Boolean) {
                    if (fromUser && pageCount > 0) {
                        pageLabel.text = "Page ${progress + 1} / $pageCount"
                    }
                }
                override fun onStartTrackingTouch(sb: SeekBar?) {}
                override fun onStopTrackingTouch(sb: SeekBar?) {
                    if (sb != null && pageCount > 0) showPage(sb.progress)
                }
            })
        }

        // Bottom navigation bar
        val bottomBar = LinearLayout(this).apply {
            orientation = LinearLayout.HORIZONTAL
            gravity = Gravity.CENTER_VERTICAL
            setBackgroundColor(Color.parseColor("#181C22"))
            setPadding(dp(12), dp(6), dp(12), dp(8))
        }
        prevBtn = makeBarButton("‹ Prev") { showPage(pageIndex - 1) }
        pageLabel = TextView(this).apply {
            text = "Tap Open to pick a PDF"
            setTextColor(Color.parseColor("#E5E7EB"))
            textSize = 14f
            gravity = Gravity.CENTER
            layoutParams = LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f)
            setOnClickListener { promptJumpPage() }
        }
        nextBtn = makeBarButton("Next ›") { showPage(pageIndex + 1) }
        bottomBar.addView(prevBtn)
        bottomBar.addView(pageLabel)
        bottomBar.addView(nextBtn)

        root.addView(topBar)
        root.addView(pageView)
        root.addView(pageSeek)
        root.addView(bottomBar)
        setContentView(root)

        val uriStr = intent?.getStringExtra(EXTRA_PDF_URI)
        if (!uriStr.isNullOrBlank()) {
            openPdfUri(Uri.parse(uriStr))
        } else if (intent?.data != null) {
            openPdfUri(intent.data!!)
        } else {
            openDocLauncher.launch(arrayOf("application/pdf"))
        }
    }

    private var currentDocKey: String? = null

    private fun posPrefs() = getSharedPreferences("zpdf_offline_pos", MODE_PRIVATE)

    private fun bookmarkPrefs() = getSharedPreferences("zpdf_offline_bookmarks", MODE_PRIVATE)

    private fun getBookmarks(): MutableSet<String> {
        val key = currentDocKey ?: return mutableSetOf()
        return HashSet(bookmarkPrefs().getStringSet(key, emptySet()) ?: emptySet())
    }

    private fun updateStarButton() {
        val marked = getBookmarks().contains(pageIndex.toString())
        starBtn.text = if (marked) "★" else "☆"
    }

    private fun toggleBookmark() {
        val key = currentDocKey ?: return
        if (pageCount <= 0) return
        val set = getBookmarks()
        val pStr = pageIndex.toString()
        val added = if (set.contains(pStr)) {
            set.remove(pStr)
            false
        } else {
            set.add(pStr)
            true
        }
        bookmarkPrefs().edit().putStringSet(key, set).apply()
        updateStarButton()
        Toast.makeText(
            this,
            if (added) "Bookmarked page ${pageIndex + 1} (long-press ★ for list)" else "Removed bookmark",
            Toast.LENGTH_SHORT
        ).show()
    }

    private fun showBookmarksDialog() {
        val pages = getBookmarks().mapNotNull { it.toIntOrNull() }.sorted()
        if (pages.isEmpty()) {
            Toast.makeText(this, "No bookmarks yet — tap ☆ to bookmark a page.", Toast.LENGTH_SHORT).show()
            return
        }
        val labels = pages.map { "Page ${it + 1}" }.toTypedArray()
        AlertDialog.Builder(this)
            .setTitle("Bookmarks (${pages.size})")
            .setItems(labels) { _, which -> showPage(pages[which]) }
            .setNegativeButton("Close", null)
            .show()
    }

    private fun makeBarButton(label: String, onClick: () -> Unit): Button {
        return Button(this).apply {
            text = label
            isAllCaps = false
            textSize = 13f
            setTextColor(Color.WHITE)
            setBackgroundColor(Color.parseColor("#2A303C"))
            val lp = LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                dp(36)
            ).apply {
                setMargins(dp(4), 0, dp(4), 0)
            }
            layoutParams = lp
            setPadding(dp(10), 0, dp(10), 0)
            setOnClickListener { onClick() }
        }
    }

    private fun dp(v: Int): Int = (v * resources.displayMetrics.density).toInt()

    private fun applyReadingTheme() {
        when (themeMode) {
            1 -> { // Sepia warm paper filter
                val sepia = ColorMatrix(
                    floatArrayOf(
                        0.96f, 0f, 0f, 0f, 8f,
                        0f, 0.91f, 0f, 0f, 4f,
                        0f, 0f, 0.78f, 0f, 0f,
                        0f, 0f, 0f, 1f, 0f
                    )
                )
                pageView.colorFilter = ColorMatrixColorFilter(sepia)
                nightBtn.text = "Sepia"
            }
            2 -> { // Hardware Night Mode inversion
                val inv = ColorMatrix(
                    floatArrayOf(
                        -1f, 0f, 0f, 0f, 255f,
                        0f, -1f, 0f, 0f, 255f,
                        0f, 0f, -1f, 0f, 255f,
                        0f, 0f, 0f, 1f, 0f
                    )
                )
                pageView.colorFilter = ColorMatrixColorFilter(inv)
                nightBtn.text = "Night"
            }
            else -> {
                pageView.colorFilter = null
                nightBtn.text = "Light"
            }
        }
    }

    private fun openPdfUri(uri: Uri) {
        var displayName = "document.pdf"
        try {
            contentResolver.query(uri, arrayOf(OpenableColumns.DISPLAY_NAME), null, null, null)?.use { c ->
                if (c.moveToFirst()) displayName = c.getString(0) ?: displayName
            }
        } catch (_: Exception) {
            // Keep default filename
        }
        currentDocKey = uri.toString()
        titleView.text = displayName
        pageLabel.text = "Opening…"

        renderExecutor.execute {
            try {
                // Copy into app cache so ParcelFileDescriptor is always seekable (even for cloud/stream URIs)
                val cacheFile = File(cacheDir, "offline_current.pdf")
                contentResolver.openInputStream(uri)?.use { input ->
                    FileOutputStream(cacheFile).use { output ->
                        input.copyTo(output, bufferSize = 65536)
                    }
                } ?: throw IllegalStateException("Cannot read selected PDF")

                val newPfd = ParcelFileDescriptor.open(cacheFile, ParcelFileDescriptor.MODE_READ_ONLY)
                val newRenderer = PdfRenderer(newPfd)
                val savedPage = posPrefs().getInt(uri.toString(), 0)

                synchronized(renderLock) {
                    closeRendererLocked()
                    tempCopy = cacheFile
                    pfd = newPfd
                    renderer = newRenderer
                    pageCount = newRenderer.pageCount
                    pageIndex = savedPage.coerceIn(0, max(0, newRenderer.pageCount - 1))
                }
                val startIdx = pageIndex
                runOnUiThread {
                    pageSeek.max = max(0, pageCount - 1)
                    showPage(startIdx)
                }
            } catch (e: Exception) {
                runOnUiThread {
                    pageLabel.text = "Could not open PDF"
                    Toast.makeText(this, "Failed to open PDF: ${e.message}", Toast.LENGTH_LONG).show()
                }
            }
        }
    }

    private fun showPage(targetIndex: Int) {
        if (pageCount <= 0) return
        val clamped = targetIndex.coerceIn(0, pageCount - 1)
        pageIndex = clamped
        currentDocKey?.let { key ->
            posPrefs().edit().putInt(key, clamped).apply()
        }
        pageSeek.progress = clamped
        prevBtn.isEnabled = clamped > 0
        nextBtn.isEnabled = clamped < pageCount - 1
        pageLabel.text = "Page ${clamped + 1} / $pageCount"
        updateStarButton()

        val dm = resources.displayMetrics
        val targetW = max(1080, (dm.widthPixels * 1.5f).toInt()).coerceAtMost(2600)

        renderExecutor.execute {
            val bmp: Bitmap? = synchronized(renderLock) {
                val r = renderer ?: return@synchronized null
                if (clamped !in 0 until r.pageCount) return@synchronized null
                val page = r.openPage(clamped)
                try {
                    val scale = targetW.toFloat() / max(1, page.width).toFloat()
                    val bmpW = max(1, (page.width * scale).toInt())
                    val bmpH = max(1, (page.height * scale).toInt())
                    val out = Bitmap.createBitmap(bmpW, bmpH, Bitmap.Config.ARGB_8888)
                    out.eraseColor(Color.WHITE)
                    page.render(out, null, null, PdfRenderer.Page.RENDER_MODE_FOR_DISPLAY)
                    out
                } finally {
                    page.close()
                }
            }
            if (bmp != null) {
                runOnUiThread {
                    pageView.setPageBitmap(bmp)
                    applyReadingTheme()
                }
            }
        }
    }

    private fun promptJumpPage() {
        if (pageCount <= 1) return
        val input = EditText(this).apply {
            inputType = InputType.TYPE_CLASS_NUMBER
            setText((pageIndex + 1).toString())
        }
        AlertDialog.Builder(this)
            .setTitle("Go to Page (1–$pageCount)")
            .setView(input)
            .setPositiveButton("Go") { _, _ ->
                val p = input.text.toString().trim().toIntOrNull()
                if (p != null && p in 1..pageCount) showPage(p - 1)
            }
            .setNegativeButton("Cancel", null)
            .show()
    }

    private fun closeRendererLocked() {
        try {
            renderer?.close()
        } catch (_: Exception) {
        }
        renderer = null
        try {
            pfd?.close()
        } catch (_: Exception) {
        }
        pfd = null
        try {
            tempCopy?.delete()
        } catch (_: Exception) {
        }
        tempCopy = null
    }

    override fun onDestroy() {
        super.onDestroy()
        renderExecutor.execute {
            synchronized(renderLock) { closeRendererLocked() }
        }
        renderExecutor.shutdown()
    }

    companion object {
        const val EXTRA_PDF_URI = "zpdf_offline_pdf_uri"

        fun launch(context: Context, uri: Uri? = null) {
            val i = Intent(context, OfflinePdfActivity::class.java)
            if (uri != null) i.putExtra(EXTRA_PDF_URI, uri.toString())
            context.startActivity(i)
        }
    }
}

/**
 * Lightweight pinch-to-zoom, pan, and double-tap-reset ImageView for crisp offline PDF viewing.
 */
private class ZoomPdfImageView(context: Context) : ImageView(context) {
    var onSwipePage: ((Int) -> Unit)? = null
    private val imgMatrix = Matrix()
    private var currentScale = 1f
    private var lastX = 0f
    private var lastY = 0f
    private var dragging = false
    private var currentBitmap: Bitmap? = null

    private val scaleDetector = ScaleGestureDetector(
        context,
        object : ScaleGestureDetector.SimpleOnScaleGestureListener() {
            override fun onScale(detector: ScaleGestureDetector): Boolean {
                val factor = detector.scaleFactor
                val next = (currentScale * factor).coerceIn(1f, 5f)
                val applied = next / currentScale
                currentScale = next
                imgMatrix.postScale(applied, applied, detector.focusX, detector.focusY)
                imageMatrix = imgMatrix
                return true
            }
        }
    )

    private val gestureDetector = GestureDetector(
        context,
        object : GestureDetector.SimpleOnGestureListener() {
            override fun onDoubleTap(e: MotionEvent): Boolean {
                fitToView()
                return true
            }

            override fun onFling(
                e1: MotionEvent?,
                e2: MotionEvent,
                velocityX: Float,
                velocityY: Float
            ): Boolean {
                if (e1 == null || currentScale > 1.05f) return false
                val dx = e2.x - e1.x
                val dy = e2.y - e1.y
                if (kotlin.math.abs(dx) > 100f && kotlin.math.abs(dx) > kotlin.math.abs(dy) * 1.5f && kotlin.math.abs(velocityX) > 250f) {
                    onSwipePage?.invoke(if (dx < 0f) 1 else -1)
                    return true
                }
                return false
            }
        }
    )

    init {
        scaleType = ScaleType.MATRIX
    }

    fun setPageBitmap(bmp: Bitmap) {
        val old = currentBitmap
        currentBitmap = bmp
        setImageBitmap(bmp)
        fitToView()
        if (old != null && old != bmp && !old.isRecycled) {
            old.recycle()
        }
    }

    override fun onSizeChanged(w: Int, h: Int, oldw: Int, oldh: Int) {
        super.onSizeChanged(w, h, oldw, oldh)
        fitToView()
    }

    private fun fitToView() {
        val bmp = currentBitmap ?: return
        if (width <= 0 || height <= 0 || bmp.width <= 0 || bmp.height <= 0) return
        val scale = min(width.toFloat() / bmp.width.toFloat(), height.toFloat() / bmp.height.toFloat())
        val dx = (width - bmp.width * scale) / 2f
        val dy = (height - bmp.height * scale) / 2f
        imgMatrix.reset()
        imgMatrix.postScale(scale, scale)
        imgMatrix.postTranslate(dx, dy)
        currentScale = 1f
        imageMatrix = imgMatrix
    }

    override fun onTouchEvent(event: MotionEvent): Boolean {
        scaleDetector.onTouchEvent(event)
        gestureDetector.onTouchEvent(event)
        when (event.actionMasked) {
            MotionEvent.ACTION_DOWN -> {
                lastX = event.x
                lastY = event.y
                dragging = true
            }
            MotionEvent.ACTION_MOVE -> {
                if (dragging && !scaleDetector.isInProgress && currentScale > 1.01f) {
                    imgMatrix.postTranslate(event.x - lastX, event.y - lastY)
                    imageMatrix = imgMatrix
                }
                lastX = event.x
                lastY = event.y
            }
            MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> dragging = false
        }
        return true
    }
}
