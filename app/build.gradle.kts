import java.util.Properties

plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.compose)
}

val appVersion = "0.1.0"

/** 0.0.1 -> 1, 1.2.3 -> 1_002_003. Must grow with every release installed on a tablet. */
fun versionCodeOf(v: String): Int {
    val (major, minor, patch) = v.split(".").map { it.takeWhile(Char::isDigit).toInt() }
    return major * 1_000_000 + minor * 1_000 + patch
}

// BrainAccess SDK: unpack BrainAccessKit-<version>/ into app/libs/ (gitignored).
// Only the three required artifacts; the LSL ones are not needed because data goes straight into the app.
val brainAccessKitDir: File? = file("libs").listFiles { f -> f.isDirectory && f.name.startsWith("BrainAccessKit-") }
    ?.maxByOrNull { it.name }
val vendorSdk = fileTree(brainAccessKitDir?.resolve("libs") ?: file("libs/none")) {
    include("protocol-*.jar", "core-release.aar", "transport-android-release.aar")
}
val hasBrainAccessSdk = !vendorSdk.isEmpty

/** Copies the SDK licence and third-party notices into the APK (BSD notice of the Nordic BLE library). */
abstract class CopySdkNotices : DefaultTask() {
    @get:InputFiles
    abstract val notices: ConfigurableFileCollection

    @get:OutputDirectory
    abstract val outputDir: DirectoryProperty

    @TaskAction
    fun copy() {
        val dir = outputDir.get().asFile.resolve("licenses")
        dir.deleteRecursively()
        dir.mkdirs()
        notices.files.filter { it.exists() }.forEach { it.copyTo(dir.resolve("BrainAccessKit-${it.name}")) }
    }
}

val copySdkNotices = tasks.register<CopySdkNotices>("copySdkNotices") {
    brainAccessKitDir?.let { notices.from(it.resolve("LICENSE.md"), it.resolve("THIRD-PARTY-NOTICES.md")) }
}

// Release signing comes from keystore.properties (local) or env vars (CI). See README.md.
val keystoreProps = Properties().apply {
    rootDir.resolve("keystore.properties").takeIf { it.exists() }?.inputStream()?.use(::load)
}
fun signingValue(key: String, env: String): String? = keystoreProps.getProperty(key) ?: System.getenv(env)

android {
    namespace = "io.github.kubascikmichal.cardiorecorder"
    compileSdk = 37

    defaultConfig {
        applicationId = "io.github.kubascikmichal.cardiorecorder"
        minSdk = 29 // Android 10: covers practically all tablets still in use
        targetSdk = 36
        versionName = appVersion
        versionCode = versionCodeOf(appVersion)
        testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"
        buildConfigField("boolean", "HAS_BRAINACCESS_SDK", hasBrainAccessSdk.toString())
    }

    signingConfigs {
        val storeFile = signingValue("storeFile", "ANDROID_KEYSTORE_FILE")
        if (storeFile != null) {
            create("release") {
                this.storeFile = rootDir.resolve(storeFile)
                storePassword = signingValue("storePassword", "ANDROID_KEYSTORE_PASSWORD")
                keyAlias = signingValue("keyAlias", "ANDROID_KEY_ALIAS")
                keyPassword = signingValue("keyPassword", "ANDROID_KEY_PASSWORD")
            }
        }
    }

    buildTypes {
        debug {
            applicationIdSuffix = ".debug" // debug and release can be installed side by side
        }
        release {
            isMinifyEnabled = false
            signingConfig = signingConfigs.findByName("release")
        }
    }

    // Bytecode for Java 21; builds with any JDK ≥ 21 (e.g. the JDK 25 inside Android Studio).
    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_21
        targetCompatibility = JavaVersion.VERSION_21
    }

    buildFeatures {
        compose = true
        buildConfig = true
    }

    androidResources {
        generateLocaleConfig = true // per-app language list in Android settings, from values-xx/
    }

    testOptions {
        animationsDisabled = true
    }

    // The real SDK adapter only compiles against the SDK; without it a placeholder is used.
    sourceSets["main"].kotlin.directories += if (hasBrainAccessSdk) "src/brainaccess/kotlin" else "src/nosdk/kotlin"
}

androidComponents {
    onVariants { variant ->
        variant.sources.assets?.addGeneratedSourceDirectory(copySdkNotices, CopySdkNotices::outputDir)
    }
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_21)
    }
}

dependencies {
    implementation(project(":core"))
    implementation(vendorSdk)
    if (hasBrainAccessSdk) {
        // The loose SDK artifacts carry no dependency metadata (BrainAccessKit README).
        implementation(libs.kotlinx.serialization.json)
        implementation(libs.nordic.ble)
        implementation(libs.nordic.ble.ktx)
    }

    implementation(libs.coroutines.android)
    implementation(libs.core.ktx)
    implementation(libs.appcompat)
    implementation(libs.activity.compose)
    implementation(libs.lifecycle.viewmodel.compose)
    implementation(libs.lifecycle.runtime.compose)
    implementation(platform(libs.compose.bom))
    implementation(libs.compose.ui)
    implementation(libs.compose.material3)
    implementation(libs.compose.ui.tooling.preview)
    debugImplementation(libs.compose.ui.tooling)
    debugImplementation(libs.compose.ui.test.manifest)

    androidTestImplementation(platform(libs.compose.bom))
    androidTestImplementation(libs.compose.ui.test.junit4)
    androidTestImplementation(libs.androidx.junit)
    androidTestImplementation(libs.androidx.test.runner)
}
