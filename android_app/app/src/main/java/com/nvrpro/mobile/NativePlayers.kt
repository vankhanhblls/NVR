package com.nvrpro.mobile

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.Text
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.sp
import androidx.compose.ui.viewinterop.AndroidView
import androidx.media3.common.MediaItem
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.ui.PlayerView
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.isActive
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import java.net.HttpURLConnection
import java.net.URL

@Composable
fun NativeMjpegPlayer(
    url: String,
    reloadToken: Int,
    fillMode: Boolean,
    modifier: Modifier = Modifier
) {
    var bitmap by remember { mutableStateOf<Bitmap?>(null) }
    var hasError by remember { mutableStateOf(false) }

    LaunchedEffect(url, reloadToken) {
        while (isActive) {
            var conn: HttpURLConnection? = null
            try {
                withContext(Dispatchers.IO) {
                    conn = (URL(url).openConnection() as HttpURLConnection).apply {
                        connectTimeout = 10000
                        readTimeout = 15000
                        useCaches = false
                    }
                    val input = conn!!.inputStream
                    val buf = ByteArray(16384)
                    val frameOut = ByteArrayOutputStream()
                    var inFrame = false
                    var prevByte = -1

                    while (isActive) {
                        val n = input.read(buf)
                        if (n <= 0) break
                        for (i in 0 until n) {
                            val b = buf[i].toInt() and 0xFF
                            if (!inFrame) {
                                if (prevByte == 0xFF && b == 0xD8) {
                                    frameOut.reset()
                                    frameOut.write(0xFF)
                                    frameOut.write(0xD8)
                                    inFrame = true
                                }
                            } else {
                                frameOut.write(b)
                                if (frameOut.size() > 4_000_000) {
                                    frameOut.reset()
                                    inFrame = false
                                } else if (prevByte == 0xFF && b == 0xD9) {
                                    val bytes = frameOut.toByteArray()
                                    val bmp = BitmapFactory.decodeByteArray(bytes, 0, bytes.size)
                                    if (bmp != null) {
                                        withContext(Dispatchers.Main) {
                                            bitmap = bmp
                                            hasError = false
                                        }
                                    }
                                    frameOut.reset()
                                    inFrame = false
                                }
                            }
                            prevByte = b
                        }
                    }
                }
            } catch (_: Exception) {
                hasError = true
            } finally {
                try { conn?.disconnect() } catch (_: Exception) {}
            }
            // Auto-reconnect after 2.5s
            delay(2500)
        }
    }

    Box(
        modifier = modifier.background(Color.Black),
        contentAlignment = Alignment.Center
    ) {
        val bmp = bitmap
        if (bmp != null) {
            Image(
                bitmap = bmp.asImageBitmap(),
                contentDescription = null,
                contentScale = if (fillMode) ContentScale.Crop else ContentScale.Fit,
                modifier = Modifier.fillMaxSize()
            )
        } else if (hasError) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text("Đang kết nối lại...", color = Color(0xFFF59E0B), fontSize = 11.sp)
            }
        } else {
            CircularProgressIndicator(color = Color(0xFF3B82F6))
        }
    }
}

@Composable
fun NativeExoPlayer(
    url: String?,
    modifier: Modifier = Modifier
) {
    val context = LocalContext.current
    val player = remember {
        ExoPlayer.Builder(context).build()
    }

    LaunchedEffect(url) {
        if (!url.isNullOrBlank()) {
            player.setMediaItem(MediaItem.fromUri(url))
            player.prepare()
            player.playWhenReady = true
        } else {
            player.stop()
            player.clearMediaItems()
        }
    }

    DisposableEffect(Unit) {
        onDispose { player.release() }
    }

    Box(modifier = modifier.background(Color.Black), contentAlignment = Alignment.Center) {
        if (!url.isNullOrBlank()) {
            AndroidView(
                factory = { ctx ->
                    PlayerView(ctx).apply {
                        this.player = player
                        useController = true
                    }
                },
                modifier = Modifier.fillMaxSize()
            )
        } else {
            Text("Chọn đoạn ghi hình để phát (H.265/H.264 HW)", color = Color.Gray, fontSize = 12.sp)
        }
    }
}
