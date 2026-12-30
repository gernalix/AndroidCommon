#!/usr/bin/env bash
set -euo pipefail
[[ "$RUNNER_ENVIRONMENT" == github-hosted && "$GITHUB_REPOSITORY" == gernalix/AndroidCommon ]]
[[ "$(jq -r '.repository.visibility' "$GITHUB_EVENT_PATH")" == public ]]
consumer="$(mktemp -d "$RUNNER_TEMP/consumer.XXXXXX")"
mkdir -p "$consumer/shared/android-common"
git archive "$GITHUB_SHA" -- gradle/wrapper gradlew gradle.properties apps/alpha | tar -xf - -C "$consumer"
git archive "$GITHUB_SHA" -- build.gradle.kts gradle/products.settings.gradle.kts storage backup settings-ui personal app-template third_party | tar -xf - -C "$consumer/shared/android-common"
cd "$consumer"
printf '%s\n' 'rootProject.name = "ExternalClient"' 'apply(from = "shared/android-common/gradle/products.settings.gradle.kts")' > settings.gradle.kts
./gradlew --no-daemon --console=plain --max-workers=2 -PcommonRevision="$GITHUB_SHA" \
    :apps:alpha:assemblePersonalDebug :apps:alpha:bundlePlayRelease :apps:alpha:assemblePersonalDebugAndroidTest
test -s apps/alpha/build/outputs/apk/personal/debug/*.apk
test -s apps/alpha/build/outputs/bundle/playRelease/*.aab
test ! -e shared/android-common/apps
test ! -e shared/android-common/qa
