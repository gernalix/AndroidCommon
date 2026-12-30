plugins {
    id("com.android.library")
    id("org.jetbrains.kotlin.plugin.compose")
}
fun revision(property: String, directory: File, fallback: String?): String {
    val result = providers.gradleProperty(property).orNull ?: fallback
        ?: directory.resolve("source-revision.txt").takeIf { it.isFile }?.readText()?.trim()
        ?: if (directory.resolve(".git").exists()) providers.exec {
            workingDir(directory)
            commandLine("git", "rev-parse", "--verify", "HEAD")
        }.standardOutput.asText.get().trim() else ""
    require(result.isEmpty() || result.matches(Regex("[a-f0-9]{40}")))
    return result
}
val libraryRoot = projectDir.parentFile
val appRevision = revision("appRevision", rootDir, System.getenv("GITHUB_SHA"))
val commonRevision = revision("commonRevision", libraryRoot, appRevision.takeIf { libraryRoot == rootDir })
if (System.getenv("GITHUB_ACTIONS") == "true") {
    require(appRevision == System.getenv("GITHUB_SHA") && commonRevision.isNotEmpty())
    if (libraryRoot != rootDir) require(providers.gradleProperty("commonRevision").isPresent)
}
android {
    namespace = "com.gernalix.common.settings"
    buildFeatures {
        compose = true
        buildConfig = true
    }
    defaultConfig {
        buildConfigField("String", "APP_REVISION", "\"$appRevision\"")
        buildConfigField("String", "COMMON_REVISION", "\"$commonRevision\"")
    }
}
dependencies {
    api(project(":backup"))
    implementation(platform("androidx.compose:compose-bom:2026.11.01"))
    implementation("androidx.activity:activity-compose:1.13.0")
    implementation("androidx.compose.foundation:foundation")
    implementation("androidx.compose.material3:material3")
    implementation("androidx.compose.material:material-icons-core")
    implementation("androidx.compose.ui:ui")
    implementation("androidx.lifecycle:lifecycle-runtime-compose:2.11.1")
    implementation("androidx.lifecycle:lifecycle-viewmodel-ktx:2.11.1")
    implementation("org.jetbrains.kotlinx:kotlinx-coroutines-android:1.11.0")
}
