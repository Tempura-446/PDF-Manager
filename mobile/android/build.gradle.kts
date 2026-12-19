plugins {
    id("com.android.application") version "9.5.3" apply false
    // Not applied: AGP 9 compiles Kotlin itself. Declaring it here puts this
    // newer Kotlin on the build classpath instead of AGP's bundled one.
    id("org.jetbrains.kotlin.android") version "2.5.0" apply false
}
