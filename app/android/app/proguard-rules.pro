# The release build's shrinker (R8). Firebase Cloud Messaging (the desk's push to the phone) brings its own keep
# rules, and the app's own entry points (MainActivity, PowerWidget, DeskPushService) are kept because the manifest
# names them. WorkManager, whose Room database needed keeping (29 Oct crash on opening), is no longer used.
