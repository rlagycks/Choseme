# Keep Kotlin serialization metadata and generated serializers for DTOs in :core
-keepattributes *Annotation*,Signature,InnerClasses,EnclosingMethod
-keepclassmembers class com.gorumi.core.** {
    *** Companion;
}
-keep,includedescriptorclasses class com.gorumi.core.**$$serializer { *; }
-keepclassmembers class com.gorumi.core.** {
    *** write$Self*(...);
}

# Keep Retrofit service interfaces and HTTP method annotations
-keep,allowobfuscation,allowshrinking interface com.gorumi.core.ProductApi { *; }
-keep,allowobfuscation,allowshrinking interface com.gorumi.core.RecommendationApi { *; }
-keepclassmembers,allowshrinking,allowobfuscation interface * {
    @retrofit2.http.* <methods>;
}

# Keep Google Credential Manager & GoogleId public types
-keep class androidx.credentials.** { *; }
-keep class com.google.android.libraries.identity.googleid.** { *; }

# Keep Kakao SDK public types
-keep class com.kakao.sdk.** { *; }
