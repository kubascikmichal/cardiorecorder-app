// Pure Kotlin: domain types and ports. No Android dependency is allowed here.
plugins {
    alias(libs.plugins.kotlin.jvm)
}

// Bytecode for Java 21; builds with any JDK ≥ 21 (e.g. the JDK 25 inside Android Studio).
java {
    sourceCompatibility = JavaVersion.VERSION_21
    targetCompatibility = JavaVersion.VERSION_21
}

kotlin {
    compilerOptions {
        jvmTarget.set(org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_21)
    }
}

dependencies {
    api(libs.coroutines.core)
    testImplementation(libs.junit)
}
