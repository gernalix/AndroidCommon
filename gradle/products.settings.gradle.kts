pluginManagement.apply {
    repositories {
        google {
            content {
                includeGroupByRegex("com\\.android.*")
                includeGroupByRegex("com\\.google.*")
                includeGroupByRegex("androidx.*")
            }
        }
        if (System.getenv("GITHUB_ACTIONS") == "true") {
            maven("https://maven-central.storage-download.googleapis.com/maven2/")
        }
        mavenCentral()
        gradlePluginPortal()
    }
}
dependencyResolutionManagement {
    repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)
    repositories {
        google()
        if (System.getenv("GITHUB_ACTIONS") == "true") {
            maven("https://maven-central.storage-download.googleapis.com/maven2/")
        }
        mavenCentral()
    }
}
// The consumer owns the root and its products. All libraries retain their own project directories.
val external = rootDir.resolve("shared/android-common").isDirectory
val common = if (external) rootDir.resolve("shared/android-common") else rootDir
if (external) {
    require(common.resolve("build.gradle.kts").isFile) { "Initialize the pinned dependency." }
    rootProject.buildFileName = "shared/android-common/build.gradle.kts"
} else include(":qa")
listOf("storage", "backup", "settings-ui", "personal").forEach { module ->
    include(":" + module)
    project(":" + module).projectDir = common.resolve(module)
}
rootDir.resolve("apps").listFiles().orEmpty().filter { it.resolve("product.properties").isFile }
    .sortedBy { it.name }
    .forEach { directory ->
        require(directory.name.matches(Regex("[a-z][a-z0-9_]*")))
        include(":apps:" + directory.name)
    }
