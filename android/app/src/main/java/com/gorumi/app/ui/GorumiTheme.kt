package com.gorumi.app.ui

import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Typography
import androidx.compose.material3.lightColorScheme
import androidx.compose.runtime.Composable
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.sp

internal val Celadon = Color(0xFFA8C9BB)
internal val CeladonLight = Color(0xFFEAF1EA)
internal val Ink = Color(0xFF263D38)
internal val QuietInk = Color(0xFF5A6E64)
internal val Paper = Color(0xFFF7F8F3)
internal val CardBorder = Color(0xFFDDE6DE)

@Composable
fun GorumiTheme(content: @Composable () -> Unit) {
    MaterialTheme(
        colorScheme = lightColorScheme(
            primary = Color(0xFF47786C),
            onPrimary = Color.White,
            primaryContainer = CeladonLight,
            onPrimaryContainer = Ink,
            secondary = Color(0xFF52756A),
            secondaryContainer = Color(0xFFDBEBE1),
            onSecondaryContainer = Ink,
            background = Paper,
            onBackground = Ink,
            surface = Color.White,
            onSurface = Ink,
            surfaceVariant = CeladonLight,
            onSurfaceVariant = QuietInk,
            outline = Color(0xFF82968B),
            outlineVariant = CardBorder,
            error = Color(0xFFAC4437),
            errorContainer = Color(0xFFFFEDE7),
            onErrorContainer = Color(0xFF6F2C24),
        ),
        typography = Typography(
            headlineLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 30.sp, lineHeight = 39.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.7).sp),
            headlineMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 26.sp, lineHeight = 35.sp, fontWeight = FontWeight.Bold, letterSpacing = (-0.5).sp),
            titleLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 22.sp, lineHeight = 30.sp, fontWeight = FontWeight.Bold),
            titleMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 17.sp, lineHeight = 25.sp, fontWeight = FontWeight.SemiBold),
            bodyLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 16.sp, lineHeight = 25.sp),
            bodyMedium = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 14.sp, lineHeight = 22.sp),
            labelLarge = TextStyle(fontFamily = FontFamily.SansSerif, fontSize = 14.sp, lineHeight = 20.sp, fontWeight = FontWeight.SemiBold),
        ),
        content = content,
    )
}
