plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.tempura446.zpdf"
    compileSdk = 36

    defaultConfig {
        applicationId = "com.tempura446.zpdf"
        minSdk = 26
        targetSdk = 35
        versionCode = 3150
        versionName = "3.1.5"
    }

    signingConfigs {
        val ksPath = System.getenv("ANDROID_KEYSTORE_PATH")?.trim().orEmpty()
        val ksPass = System.getenv("ANDROID_KEYSTORE_PASSWORD")?.trim().orEmpty()
        val ksAlias = System.getenv("ANDROID_KEY_ALIAS")?.trim().orEmpty()
        val ksKeyPass = System.getenv("ANDROID_KEY_PASSWORD")?.trim().orEmpty()
        if (ksPath.isNotEmpty() && file(ksPath).isFile && ksPass.isNotEmpty() && ksAlias.isNotEmpty()) {
            create("release") {
                storeFile = file(ksPath)
                storePassword = ksPass
                keyAlias = ksAlias
                keyPassword = ksKeyPass.ifEmpty { ksPass }
                enableV1Signing = true
                enableV2Signing = true
            }
        }
    }

    buildTypes {
        release {
            signingConfig = signingConfigs.findByName("release") ?: signingConfigs.getByName("debug")
            isMinifyEnabled = true
            isShrinkResources = true
            proguardFiles(
                getDefaultProguardFile("proguard-android-optimize.txt"),
                "proguard-rules.pro"
            )
        }
    }
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }
    packaging {
        resources {
            excludes += setOf(
                "META-INF/DEPENDENCIES",
                "META-INF/LICENSE",
                "META-INF/LICENSE.txt",
                "META-INF/NOTICE",
                "META-INF/NOTICE.txt",
            )
        }
    }
    testOptions {
        unitTests.isIncludeAndroidResources = true
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17)
    }
}

dependencies {
    implementation("androidx.core:core-ktx:1.15.0")
    implementation("androidx.appcompat:appcompat:1.8.0")
    implementation("com.google.android.material:material:1.14.0")
    implementation("androidx.recyclerview:recyclerview:1.4.0")
    implementation("androidx.webkit:webkit:1.12.1")
    implementation("com.tom-roush:pdfbox-android:2.0.27.0")

    // Primary Neural Document Scanner (100% on-device ML Kit — shadow/finger removal, auto-snap, PDF export)
    implementation("com.google.android.gms:play-services-mlkit-document-scanner:16.0.0")

    // 100% On-Device Offline OCR (ML Kit Text Recognition — instant searchable PDFs & copyable scan text)
    implementation("com.google.mlkit:text-recognition:16.0.1")

    // 100% On-Device QR Code Pairing Scanner (multi-computer instant LAN pairing)
    implementation("com.google.mlkit:barcode-scanning:17.3.0")

    // Built-in Zero-GMS Pro Document Scanner fallback (CameraX — auto edge detection, auto-snap, torch)
    val cameraXVersion = "1.7.0"
    implementation("androidx.camera:camera-core:$cameraXVersion")
    implementation("androidx.camera:camera-camera2:$cameraXVersion")
    implementation("androidx.camera:camera-lifecycle:$cameraXVersion")
    implementation("androidx.camera:camera-view:$cameraXVersion")

    testImplementation("junit:junit:4.13.2")
    testImplementation("org.robolectric:robolectric:4.18.1")
    testImplementation("androidx.test:core:1.6.1")
}
