import java.util.Base64

plugins {
    id("com.android.application")
    // The Flutter Gradle Plugin must be applied after the Android and Kotlin Gradle plugins.
    id("dev.flutter.flutter-gradle-plugin")
    id("com.google.gms.google-services")
}

// The Firebase project's settings for this app (for the desk's push to the phone). Kept out of git: download it from
// the Firebase console (Project settings, the Android app com.petercorrigan.lightdesk_remote) and put it here.
if (!file("google-services.json").exists()) {
    throw GradleException(
        "app/android/app/google-services.json is missing. Download it from the Firebase console (Project settings, " +
            "Your apps, the Android app com.petercorrigan.lightdesk_remote) and save it as " +
            "app/android/app/google-services.json, then build again."
    )
}

// The house's addresses for the power widget, from house.json: scripts/install-app.ps1 builds with
// --dart-define-from-file, and Flutter hands each key=value to Gradle in base64 ("dart-defines", comma separated).
// The app's own code reads the same ones (lib/desk.dart), so the two never differ.
val houseFacts: Map<String, String> = ((project.findProperty("dart-defines") as String?) ?: "")
    .split(",").filter { it.isNotEmpty() }
    .map { String(Base64.getDecoder().decode(it), Charsets.UTF_8) }
    .filter { "=" in it }
    .associate { it.substringBefore("=") to it.substringAfter("=") }

fun houseFact(key: String): String = houseFacts[key]?.takeIf { it.isNotEmpty() } ?: throw GradleException(
    "The build has no \"$key\" address. Build with scripts/install-app.ps1, or add " +
        "--dart-define-from-file=<the desk's folder>/house.json (house.example.json shows every key)."
)

android {
    namespace = "com.petercorrigan.lightdesk_remote"
    compileSdk = flutter.compileSdkVersion
    ndkVersion = flutter.ndkVersion

    compileOptions {
        sourceCompatibility = JavaVersion.VERSION_17
        targetCompatibility = JavaVersion.VERSION_17
    }

    defaultConfig {
        applicationId = "com.petercorrigan.lightdesk_remote"
        // You can update the following values to match your application needs.
        // For more information, see: https://flutter.dev/to/review-gradle-config.
        minSdk = flutter.minSdkVersion
        targetSdk = flutter.targetSdkVersion
        // Uses the version code from pubspec.yaml. When using split APKs, 1000 * ABI_VERSION
        // is added automatically by Flutter. (https://developer.android.com/studio/build/configure-apk-splits#configure-APK-versions)
        // You can force using the value of versionCode by specifying the `-P force-version-code-ignoring-abi=true`
        // flag during build.
        versionCode = flutter.versionCode
        versionName = flutter.versionName
        buildConfigField("String", "DESK_WIFI", "\"${houseFact("desk_wifi")}\"")
        buildConfigField("String", "DESK_CABLE", "\"${houseFact("desk_cable")}\"")
        buildConfigField("String", "DESK_TAILSCALE", "\"${houseFact("desk_tailscale")}\"")
    }

    buildFeatures {
        buildConfig = true
    }

    buildTypes {
        release {
            // Signed with this computer's debug key: a personal app, never published. A different key means the phone
            // has to uninstall the app before a new build will install.
            signingConfig = signingConfigs.getByName("debug")
            proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"), "proguard-rules.pro")
        }
    }
}

kotlin {
    compilerOptions {
        jvmTarget = org.jetbrains.kotlin.gradle.dsl.JvmTarget.JVM_17
    }
}

flutter {
    source = "../.."
}

dependencies {
    // The desk's message to the phone when the room goes on or off (Firebase Cloud Messaging; no Analytics).
    implementation(platform("com.google.firebase:firebase-bom:35.1.0"))
    implementation("com.google.firebase:firebase-messaging")
}
