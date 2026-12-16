# WebRTC invokes Java callbacks through JNI.
-keep class org.webrtc.** { *; }
-keep class org.jni_zero.JniZero {
    private static java.lang.Object[] init();
    private static void crashIfMultiplexingMisaligned(long, long);
}
-keep class org.jni_zero.CommonApis { *; }
# Paho loads its logging and connection providers by name.
-keep class org.eclipse.paho.client.mqttv3.logging.JSR47Logger { *; }
-keep class org.eclipse.paho.client.mqttv3.internal.ResourceBundleCatalog { *; }
-keep interface org.eclipse.paho.client.mqttv3.spi.NetworkModuleFactory { *; }
-keep class * implements org.eclipse.paho.client.mqttv3.spi.NetworkModuleFactory { *; }
