# ZPDF Android R8 / ProGuard rules (v2.0.0)
# Keeps PDFBox-Android reflection classes, WebView JS bridge, and AndroidX/Material views intact
# while stripping unused bytecode and resources to cut APK size by 35-50%.

-keep class com.tempura446.zpdf.** { *; }
-keepclassmembers class com.tempura446.zpdf.MainActivity$ZpdfAndroidBridge {
    @android.webkit.JavascriptInterface <methods>;
}

# PDFBox-Android relies on reflection for fonts, color spaces, security handlers, and content streams
-keep class com.tom_roush.pdfbox.** { *; }
-keep class com.tom_roush.fontbox.** { *; }
-keep class com.tom_roush.harmony.** { *; }
-dontwarn com.tom_roush.pdfbox.**
-dontwarn com.tom_roush.fontbox.**
-dontwarn com.tom_roush.harmony.**
-dontwarn org.bouncycastle.**
-dontwarn javax.imageio.**
-dontwarn java.awt.**

# CameraX live viewfinder & Camera2 interop
-keep class androidx.camera.** { *; }
-dontwarn androidx.camera.**

# Google ML Kit On-Device Document Scanner, Text Recognition (OCR) & Barcode/QR Pairing
-keep class com.google.mlkit.vision.documentscanner.** { *; }
-keep class com.google.mlkit.vision.text.** { *; }
-keep class com.google.mlkit.vision.barcode.** { *; }

# ML Kit starts before the first screen, and makes these classes by name. Its own rule
# ("-keep class * implements ...ComponentRegistrar") no longer keeps their constructors since
# Android Gradle Plugin 9: without this, the released app (not a debug one) ends at launch.
-keep class * implements com.google.firebase.components.ComponentRegistrar { <init>(); }
-dontwarn com.google.mlkit.**
-dontwarn com.google.android.gms.**
