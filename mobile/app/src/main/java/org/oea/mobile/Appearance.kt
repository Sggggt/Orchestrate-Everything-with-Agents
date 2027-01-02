package org.oea.mobile

import androidx.compose.animation.core.Animatable
import androidx.compose.animation.core.FastOutSlowInEasing
import androidx.compose.animation.core.tween
import androidx.compose.foundation.isSystemInDarkTheme
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.CompositingStrategy
import androidx.compose.ui.graphics.graphicsLayer
import androidx.compose.ui.text.TextStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp

private val day = lightColorScheme(
    primary = Color(0xff09618c), onPrimary = Color.White,
    primaryContainer = Color(0xffe0f0f8), onPrimaryContainer = Color(0xff123f58),
    secondary = Color(0xff476170), onSecondary = Color.White,
    secondaryContainer = Color(0xffe2eff5), onSecondaryContainer = Color(0xff134964),
    tertiary = Color(0xff08786a), onTertiary = Color.White,
    tertiaryContainer = Color(0xffd7f4ea), onTertiaryContainer = Color(0xff005344),
    background = Color(0xfff3f6f8), onBackground = Color(0xff202b34),
    surface = Color.White, onSurface = Color(0xff202b34),
    surfaceContainerLowest = Color.White, surfaceContainerLow = Color(0xfff6f9fb),
    surfaceContainer = Color(0xffeff4f7), surfaceContainerHigh = Color(0xffeaf0f4),
    surfaceContainerHighest = Color(0xffe1e9ee), surfaceVariant = Color(0xffe9eff3),
    onSurfaceVariant = Color(0xff536674), surfaceTint = Color.Transparent,
    inverseSurface = Color(0xff203039), inverseOnSurface = Color(0xfff1f6f8),
    inversePrimary = Color(0xff94d6fb), outlineVariant = Color(0xffdbe4e9), outline = Color(0xff758c99)
)
private val night = darkColorScheme(
    primary = Color(0xff80cef9), onPrimary = Color(0xff092e43),
    primaryContainer = Color(0xff203e50), onPrimaryContainer = Color(0xffdcf2ff),
    secondary = Color(0xffb5d3e3), onSecondary = Color(0xff15282f),
    secondaryContainer = Color(0xff283e49), onSecondaryContainer = Color(0xffdceef8),
    tertiary = Color(0xff60d7bd), onTertiary = Color(0xff07362b),
    tertiaryContainer = Color(0xff123e37), onTertiaryContainer = Color(0xffadf2df),
    background = Color(0xff141a1e), onBackground = Color(0xfff1f3f2),
    surface = Color(0xff1d252b), onSurface = Color(0xfff1f3f2),
    surfaceContainerLowest = Color(0xff101619), surfaceContainerLow = Color(0xff1b2227),
    surfaceContainer = Color(0xff212b31), surfaceContainerHigh = Color(0xff273238),
    surfaceContainerHighest = Color(0xff303e46), surfaceVariant = Color(0xff28343b),
    onSurfaceVariant = Color(0xffb0bec8), surfaceTint = Color.Transparent,
    inverseSurface = Color(0xffe3edf1), inverseOnSurface = Color(0xff142128),
    inversePrimary = Color(0xff145677), outlineVariant = Color(0xff35434a), outline = Color(0xff81949e)
)

private fun type(size: Int, height: Int, weight: FontWeight = FontWeight.Normal) =
    TextStyle(fontWeight = weight, fontSize = size.sp, lineHeight = height.sp, letterSpacing = 0.sp)

private val typeScale = Typography(
    headlineSmall = type(22, 30, FontWeight.SemiBold), titleLarge = type(20, 28, FontWeight.SemiBold),
    titleMedium = type(16, 23, FontWeight.SemiBold), titleSmall = type(14, 20, FontWeight.Medium),
    bodyLarge = type(16, 25), bodyMedium = type(14, 22), bodySmall = type(12, 18),
    labelLarge = type(14, 20, FontWeight.Medium), labelMedium = type(13, 18, FontWeight.Medium),
    labelSmall = type(11, 16, FontWeight.Medium)
)

@Composable
internal fun WorkbenchTheme(content: @Composable () -> Unit) {
    MaterialTheme(colorScheme = if (isSystemInDarkTheme()) night else day,
        typography = typeScale, shapes = Shapes(
            extraSmall = RoundedCornerShape(7.dp), small = RoundedCornerShape(10.dp),
            medium = RoundedCornerShape(14.dp), large = RoundedCornerShape(18.dp),
            extraLarge = RoundedCornerShape(22.dp)
        )) { LanguageResources(content) }
}

// Animate a single layer. Retain one interactive tree and follow the system motion scale.
@Composable
internal fun EnterContent(identity: Any, modifier: Modifier = Modifier, content: @Composable () -> Unit) {
    val progress = remember(identity) { Animatable(0f) }
    LaunchedEffect(progress) { progress.animateTo(1f, tween(125, easing = FastOutSlowInEasing)) }
    Box(modifier.graphicsLayer {
        compositingStrategy = CompositingStrategy.ModulateAlpha
        val fraction = progress.value
        alpha = .72f + fraction * .28f
        translationY = (1f - fraction) * 5.dp.toPx()
    }) { content() }
}
