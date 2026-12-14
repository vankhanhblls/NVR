package com.nvrpro.mobile

import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.setContent
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.grid.GridCells
import androidx.compose.foundation.lazy.grid.LazyVerticalGrid
import androidx.compose.foundation.lazy.grid.items
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.CircleShape
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.text.input.VisualTransformation
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.lifecycle.viewmodel.compose.viewModel
import coil.compose.AsyncImage
import java.text.SimpleDateFormat
import java.util.*

private val DarkBg = Color(0xFF0A0E17)
private val CardBg = Color(0xFF141B29)
private val AccentBlue = Color(0xFF3B82F6)

class MainActivity : ComponentActivity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        setContent {
            MaterialTheme(
                colorScheme = darkColorScheme(
                    primary = AccentBlue,
                    background = DarkBg,
                    surface = CardBg,
                    onBackground = Color.White,
                    onSurface = Color.White
                )
            ) {
                Surface(modifier = Modifier.fillMaxSize(), color = DarkBg) {
                    val vm: NVRViewModel = viewModel()
                    if (vm.isLoggedIn) {
                        MainAppShell(vm)
                    } else {
                        LoginScreen(vm)
                    }
                }
            }
        }
    }
}

@Composable
fun LoginScreen(vm: NVRViewModel) {
    var user by remember { mutableStateOf(vm.username) }
    var pass by remember { mutableStateOf("") }
    var showPass by remember { mutableStateOf(false) }

    Box(
        modifier = Modifier.fillMaxSize().background(DarkBg).padding(24.dp),
        contentAlignment = Alignment.Center
    ) {
        Column(
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(16.dp)).background(CardBg).padding(20.dp),
            verticalArrangement = Arrangement.spacedBy(12.dp)
        ) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                Icon(Icons.Default.Videocam, contentDescription = null, tint = AccentBlue, modifier = Modifier.size(36.dp))
                Column {
                    Text("NVR PRO", fontSize = 22.sp, fontWeight = FontWeight.Bold, color = Color.White)
                    Text("Native Android · HD Live & H.265/H.264", fontSize = 11.sp, color = Color.Gray)
                }
            }

            OutlinedTextField(
                value = user,
                onValueChange = { user = it },
                label = { Text("Tài khoản") },
                singleLine = true,
                modifier = Modifier.fillMaxWidth()
            )

            OutlinedTextField(
                value = pass,
                onValueChange = { pass = it },
                label = { Text("Mật khẩu") },
                singleLine = true,
                visualTransformation = if (showPass) VisualTransformation.None else PasswordVisualTransformation(),
                trailingIcon = {
                    IconButton(onClick = { showPass = !showPass }) {
                        Icon(if (showPass) Icons.Default.VisibilityOff else Icons.Default.Visibility, contentDescription = null)
                    }
                },
                modifier = Modifier.fillMaxWidth()
            )

            if (vm.errorMessage.isNotEmpty()) {
                Text(vm.errorMessage, color = Color(0xFFEF4444), fontSize = 12.sp)
            }

            Button(
                onClick = { vm.login(user.trim(), pass) },
                modifier = Modifier.fillMaxWidth().height(48.dp)
            ) {
                Text("Đăng nhập NVR", fontWeight = FontWeight.Bold)
            }
        }
    }
}

@Composable
fun MainAppShell(vm: NVRViewModel) {
    var selectedTab by remember { mutableIntStateOf(0) }

    LaunchedEffect(Unit) {
        vm.fetchCameras()
    }

    Scaffold(
        containerColor = DarkBg,
        bottomBar = {
            NavigationBar(containerColor = CardBg) {
                val items = listOf(
                    Triple(0, "Trực tiếp", Icons.Default.Videocam),
                    Triple(1, "Xem lại", Icons.Default.PlayCircle),
                    Triple(2, "AI CĐ", Icons.Default.DirectionsWalk),
                    Triple(3, "Sự kiện", Icons.Default.Notifications),
                    Triple(4, "Cài đặt", Icons.Default.Settings)
                )
                items.forEach { (idx, label, icon) ->
                    NavigationBarItem(
                        selected = selectedTab == idx,
                        onClick = { selectedTab = idx },
                        icon = { Icon(icon, contentDescription = label) },
                        label = { Text(label, fontSize = 10.sp) }
                    )
                }
            }
        }
    ) { padding ->
        Box(modifier = Modifier.fillMaxSize().padding(padding)) {
            when (selectedTab) {
                0 -> LiveViewScreen(vm)
                1 -> PlaybackScreen(vm)
                2 -> MotionPreviewScreen(vm)
                3 -> EventsScreen(vm)
                4 -> SettingsRootScreen(vm)
            }
        }
    }
}

@Composable
fun LiveViewScreen(vm: NVRViewModel) {
    var columns by remember { mutableIntStateOf(2) }
    var fillMode by remember { mutableStateOf(false) }
    var reloadToken by remember { mutableIntStateOf(0) }
    var selectedCam by remember { mutableStateOf<NVRCamera?>(null) }

    val activeCams = vm.cameras.filter { it.enabled == 1 }
    val currentCam = selectedCam ?: activeCams.firstOrNull()

    Column(modifier = Modifier.fillMaxSize().padding(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        // Top Toolbar
        Row(
            modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(CardBg).padding(horizontal = 10.dp, vertical = 6.dp),
            verticalAlignment = Alignment.CenterVertically,
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text("NVR LIVE (${activeCams.size})", fontWeight = FontWeight.Bold, fontSize = 14.sp)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                FilledTonalButton(onClick = { columns = if (columns == 1) 2 else 1 }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                    Text(if (columns == 1) "2x2" else "1x1", fontSize = 12.sp)
                }
                FilledTonalButton(onClick = { fillMode = !fillMode }, contentPadding = PaddingValues(horizontal = 10.dp, vertical = 4.dp)) {
                    Text(if (fillMode) "Vừa khung" else "Phủ kín", fontSize = 12.sp)
                }
                IconButton(onClick = { reloadToken++; vm.fetchCameras() }) {
                    Icon(Icons.Default.Refresh, contentDescription = "Tải lại")
                }
            }
        }

        if (activeCams.isEmpty()) {
            Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                Text("Chưa có camera nào được bật", color = Color.Gray)
            }
        } else {
            LazyVerticalGrid(
                columns = GridCells.Fixed(columns),
                modifier = Modifier.weight(1f).fillMaxWidth(),
                horizontalArrangement = Arrangement.spacedBy(6.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                items(activeCams, key = { it.id }) { cam ->
                    val isSelected = currentCam?.id == cam.id
                    Box(
                        modifier = Modifier
                            .fillMaxWidth()
                            .height(if (columns == 1) 250.dp else 145.dp)
                            .clip(RoundedCornerShape(8.dp))
                            .border(2.dp, if (isSelected) AccentBlue else Color(0xFF263044), RoundedCornerShape(8.dp))
                            .clickable { selectedCam = cam }
                    ) {
                        NativeMjpegPlayer(
                            url = vm.liveStreamUrl(cam.id),
                            reloadToken = reloadToken,
                            fillMode = fillMode,
                            modifier = Modifier.fillMaxSize()
                        )
                        Row(
                            modifier = Modifier.align(Alignment.TopStart).padding(6.dp),
                            horizontalArrangement = Arrangement.spacedBy(4.dp)
                        ) {
                            Text(
                                "CH${cam.channel} · ${cam.name}",
                                fontSize = 10.sp,
                                fontWeight = FontWeight.Bold,
                                color = Color.White,
                                modifier = Modifier.clip(RoundedCornerShape(4.dp)).background(Color.Black.copy(alpha = 0.7f)).padding(horizontal = 6.dp, vertical = 2.dp)
                            )
                            if (cam.isRecording == 1) {
                                Text(
                                    "● REC",
                                    fontSize = 10.sp,
                                    fontWeight = FontWeight.Bold,
                                    color = Color.White,
                                    modifier = Modifier.clip(RoundedCornerShape(4.dp)).background(Color(0xFFEF4444)).padding(horizontal = 5.dp, vertical = 2.dp)
                                )
                            }
                        }
                    }
                }
            }
        }

        // PTZ & Quick Actions Bar
        if (currentCam != null) {
            Column(
                modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg).padding(8.dp),
                verticalArrangement = Arrangement.spacedBy(6.dp)
            ) {
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceEvenly) {
                    IconButton(onClick = { vm.sendPtz(currentCam.id, "left") }) { Icon(Icons.Default.ArrowBack, null) }
                    IconButton(onClick = { vm.sendPtz(currentCam.id, "up") }) { Icon(Icons.Default.ArrowUpward, null) }
                    IconButton(onClick = { vm.sendPtz(currentCam.id, "home") }) { Icon(Icons.Default.Home, null) }
                    IconButton(onClick = { vm.sendPtz(currentCam.id, "down") }) { Icon(Icons.Default.ArrowDownward, null) }
                    IconButton(onClick = { vm.sendPtz(currentCam.id, "right") }) { Icon(Icons.Default.ArrowForward, null) }
                }
                Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Button(
                        onClick = { vm.toggleManualRecord(currentCam.id) },
                        colors = ButtonDefaults.buttonColors(containerColor = if (currentCam.isRecording == 1) Color(0xFFEF4444) else AccentBlue),
                        modifier = Modifier.weight(1f)
                    ) {
                        Text(if (currentCam.isRecording == 1) "Dừng ghi" else "Ghi hình", fontSize = 12.sp)
                    }
                    Button(
                        onClick = { vm.takeSnapshot(currentCam.id) },
                        modifier = Modifier.weight(1f)
                    ) {
                        Text("Chụp ảnh", fontSize = 12.sp)
                    }
                }
            }
        }
    }
}

@Composable
fun PlaybackScreen(vm: NVRViewModel) {
    val today = remember { SimpleDateFormat("yyyy-MM-dd", Locale.US).format(Date()) }
    var selectedCamId by remember { mutableIntStateOf(vm.cameras.firstOrNull()?.id ?: 0) }
    var selectedDate by remember { mutableStateOf(today) }
    var activeRec by remember { mutableStateOf<NVRRecording?>(null) }

    LaunchedEffect(vm.cameras) {
        if (selectedCamId == 0 && vm.cameras.isNotEmpty()) {
            selectedCamId = vm.cameras.first().id
            vm.fetchRecordings(selectedCamId, selectedDate)
        }
    }

    Column(modifier = Modifier.fillMaxSize().padding(8.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        NativeExoPlayer(
            url = activeRec?.let { vm.recordingUrl(it.id) },
            modifier = Modifier.fillMaxWidth().height(230.dp).clip(RoundedCornerShape(12.dp))
        )

        Row(
            modifier = Modifier.fillMaxWidth(),
            horizontalArrangement = Arrangement.spacedBy(8.dp),
            verticalAlignment = Alignment.CenterVertically
        ) {
            OutlinedTextField(
                value = selectedDate,
                onValueChange = { selectedDate = it },
                label = { Text("Ngày (YYYY-MM-DD)") },
                singleLine = true,
                modifier = Modifier.weight(1f)
            )
            Button(onClick = { if (selectedCamId > 0) vm.fetchRecordings(selectedCamId, selectedDate) }) {
                Text("Tìm")
            }
        }

        // Quick camera chips
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            vm.cameras.take(4).forEach { cam ->
                FilterChip(
                    selected = selectedCamId == cam.id,
                    onClick = {
                        selectedCamId = cam.id
                        vm.fetchRecordings(cam.id, selectedDate)
                    },
                    label = { Text("CH${cam.channel}", fontSize = 11.sp) }
                )
            }
        }

        if (vm.recordings.isEmpty()) {
            Box(modifier = Modifier.weight(1f).fillMaxWidth(), contentAlignment = Alignment.Center) {
                Text("Không có bản ghi ngày $selectedDate", color = Color.Gray)
            }
        } else {
            LazyColumn(modifier = Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                items(vm.recordings, key = { it.id }) { rec ->
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .clip(RoundedCornerShape(10.dp))
                            .background(if (activeRec?.id == rec.id) AccentBlue.copy(alpha = 0.25f) else CardBg)
                            .clickable { activeRec = rec }
                            .padding(12.dp),
                        verticalAlignment = Alignment.CenterVertically,
                        horizontalArrangement = Arrangement.SpaceBetween
                    ) {
                        Column {
                            Text("${rec.startTime.takeLast(8)} → ${rec.endTime.takeLast(8)}", fontWeight = FontWeight.Bold, fontSize = 14.sp)
                            Text("${rec.recordType.uppercase()} · ${rec.fileSize / 1024} KB", fontSize = 11.sp, color = Color.Gray)
                        }
                        Icon(Icons.Default.PlayArrow, contentDescription = null, tint = AccentBlue)
                    }
                }
            }
        }
    }
}

@Composable
fun MotionPreviewScreen(vm: NVRViewModel) {
    LaunchedEffect(Unit) { vm.fetchMotionPreviews() }
    Column(modifier = Modifier.fillMaxSize().padding(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text("Xem trước Chuyển động AI (${vm.previews.size})", fontWeight = FontWeight.Bold, fontSize = 16.sp)
            IconButton(onClick = { vm.fetchMotionPreviews() }) { Icon(Icons.Default.Refresh, null) }
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(10.dp)) {
            items(vm.previews, key = { it.id }) { ev ->
                Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg).padding(10.dp), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    vm.snapshotUrl(ev.snapshotPath)?.let { url ->
                        AsyncImage(
                            model = url,
                            contentDescription = null,
                            contentScale = ContentScale.Crop,
                            modifier = Modifier.fillMaxWidth().height(180.dp).clip(RoundedCornerShape(8.dp))
                        )
                    }
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(ev.cameraName, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                        Text(ev.timestamp, fontSize = 11.sp, color = Color.Gray)
                    }
                    Text(ev.message, fontSize = 12.sp, color = Color(0xFFCBD5E1))
                }
            }
        }
    }
}

@Composable
fun EventsScreen(vm: NVRViewModel) {
    LaunchedEffect(Unit) { vm.fetchEvents() }
    Column(modifier = Modifier.fillMaxSize().padding(10.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
            Text("Sự kiện & Cảnh báo", fontWeight = FontWeight.Bold, fontSize = 16.sp)
            Row {
                TextButton(onClick = { vm.ackAllEvents() }) { Text("Xác nhận hết") }
                IconButton(onClick = { vm.fetchEvents() }) { Icon(Icons.Default.Refresh, null) }
            }
        }
        LazyColumn(verticalArrangement = Arrangement.spacedBy(6.dp)) {
            items(vm.events, key = { it.id }) { ev ->
                Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(CardBg).padding(12.dp)) {
                    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween) {
                        Text(ev.cameraName, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                        Text(ev.timestamp, fontSize = 11.sp, color = Color.Gray)
                    }
                    Spacer(Modifier.height(4.dp))
                    Text(ev.message, fontSize = 12.sp, color = Color(0xFFCBD5E1))
                }
            }
        }
    }
}
