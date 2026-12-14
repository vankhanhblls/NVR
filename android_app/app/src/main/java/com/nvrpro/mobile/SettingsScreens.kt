package com.nvrpro.mobile

import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.*
import androidx.compose.foundation.lazy.LazyColumn
import androidx.compose.foundation.lazy.items
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.filled.*
import androidx.compose.material3.*
import androidx.compose.runtime.*
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.draw.clip
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import org.json.JSONObject

private val CardBg2 = Color(0xFF141B29)

@Composable
fun SettingsRootScreen(vm: NVRViewModel) {
    var activeSub by remember { mutableStateOf<String?>(null) }

    LaunchedEffect(Unit) { vm.fetchSystemAndStorage() }

    if (activeSub == null) {
        LazyColumn(
            modifier = Modifier.fillMaxSize().padding(12.dp),
            verticalArrangement = Arrangement.spacedBy(10.dp)
        ) {
            item {
                Text("Cài đặt NVR (Đồng bộ 100% Web & iOS)", fontWeight = FontWeight.Bold, fontSize = 17.sp)
            }
            vm.sysInfo?.let { s ->
                item {
                    Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                        Text("Trạng thái Đầu ghi", fontWeight = FontWeight.Bold, fontSize = 13.sp, color = Color(0xFF38BDF8))
                        Text("OS: ${s.os}", fontSize = 12.sp)
                        Text(String.format("CPU: %.1f%% · RAM: %.1f%% · %d cam · %d tệp", s.cpuPercent, s.ramPercent, s.cameraCount, s.recordingCount), fontSize = 12.sp, color = Color.Gray)
                        Text("FFmpeg: ${if (s.ffmpegAvailable) "✓ Sẵn sàng" else "⚠ Chưa cài"}", fontSize = 12.sp, color = if (s.ffmpegAvailable) Color(0xFF22C55E) else Color(0xFFF59E0B))
                    }
                }
            }
            val menus = listOf(
                "cameras" to "🎥 Quản lý Camera (Thêm/Sửa/ONVIF/Reboot)",
                "recconfig" to "🎬 Cấu hình Ghi hình & Nén (H.265/H.264)",
                "ai" to "🤖 AI Phát hiện SMD Plus (Người/Xe/Vùng)",
                "storage" to "💾 Lưu trữ & Ổ cứng (Disks / Pools)",
                "p2p" to "🌐 Truyền dẫn P2P (WebRTC / SN)",
                "schedule" to "📅 Lịch ghi hình 24/7",
                "system" to "🖥️ Hệ thống, Live HD, Mạng & Tài khoản RBAC"
            )
            items(menus) { (key, title) ->
                Row(
                    modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg2).clickable { activeSub = key }.padding(14.dp),
                    verticalAlignment = Alignment.CenterVertically,
                    horizontalArrangement = Arrangement.SpaceBetween
                ) {
                    Text(title, fontSize = 13.sp, fontWeight = FontWeight.Medium)
                    Icon(Icons.Default.ChevronRight, contentDescription = null, tint = Color.Gray)
                }
            }
            item {
                Button(
                    onClick = { vm.logout() },
                    colors = ButtonDefaults.buttonColors(containerColor = Color(0xFFEF4444)),
                    modifier = Modifier.fillMaxWidth()
                ) { Text("Đăng xuất (${vm.username})") }
            }
        }
    } else {
        Column(modifier = Modifier.fillMaxSize()) {
            Row(
                modifier = Modifier.fillMaxWidth().background(CardBg2).padding(horizontal = 8.dp, vertical = 6.dp),
                verticalAlignment = Alignment.CenterVertically
            ) {
                IconButton(onClick = { activeSub = null; vm.statusMessage = "" }) {
                    Icon(Icons.Default.ArrowBack, contentDescription = "Quay lại")
                }
                Text(
                    when (activeSub) {
                        "cameras" -> "Quản lý Camera"
                        "recconfig" -> "Cấu hình Ghi hình"
                        "ai" -> "AI SMD Plus"
                        "storage" -> "Lưu trữ & Ổ cứng"
                        "p2p" -> "Truyền dẫn P2P"
                        "schedule" -> "Lịch ghi hình 24/7"
                        else -> "Hệ thống & Tài khoản"
                    },
                    fontWeight = FontWeight.Bold, fontSize = 16.sp
                )
            }
            if (vm.statusMessage.isNotEmpty()) {
                Text("✓ ${vm.statusMessage}", color = Color(0xFF22C55E), fontSize = 12.sp, modifier = Modifier.padding(horizontal = 14.dp, vertical = 4.dp))
            }
            Box(modifier = Modifier.weight(1f)) {
                when (activeSub) {
                    "cameras" -> CameraSettingsSubScreen(vm)
                    "recconfig" -> RecordConfigSubScreen(vm)
                    "ai" -> AiConfigSubScreen(vm)
                    "storage" -> StorageSubScreen(vm)
                    "p2p" -> P2PSubScreen(vm)
                    "schedule" -> ScheduleSubScreen(vm)
                    "system" -> SystemAndUsersSubScreen(vm)
                }
            }
        }
    }
}

@Composable
private fun CameraSettingsSubScreen(vm: NVRViewModel) {
    var name by remember { mutableStateOf("") }
    var ip by remember { mutableStateOf("") }
    var rtsp by remember { mutableStateOf("") }
    var user by remember { mutableStateOf("admin") }
    var pass by remember { mutableStateOf("") }

    LazyColumn(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Button(onClick = { vm.discoverOnvif() }, modifier = Modifier.fillMaxWidth()) {
                Text("📡 Quét Camera ONVIF LAN")
            }
        }
        items(vm.discoveredDevices) { dev ->
            Row(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(8.dp)).background(CardBg2).padding(10.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Column {
                    Text(dev.name, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                    Text("${dev.ip}:${dev.port}", fontSize = 11.sp, color = Color.Gray)
                }
                TextButton(onClick = { ip = dev.ip; name = dev.name }) { Text("Chọn") }
            }
        }
        item {
            Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Thêm Camera mới", fontWeight = FontWeight.Bold, fontSize = 14.sp)
                OutlinedTextField(value = name, onValueChange = { name = it }, label = { Text("Tên Camera") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = ip, onValueChange = { ip = it }, label = { Text("Địa chỉ IP") }, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedTextField(value = user, onValueChange = { user = it }, label = { Text("User") }, modifier = Modifier.weight(1f))
                    OutlinedTextField(value = pass, onValueChange = { pass = it }, label = { Text("Pass") }, modifier = Modifier.weight(1f))
                }
                OutlinedTextField(value = rtsp, onValueChange = { rtsp = it }, label = { Text("RTSP URL") }, modifier = Modifier.fillMaxWidth())
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = {
                        vm.probeCamera(ip, 554, user, pass, "ONVIF") { url -> if (!url.isNullOrBlank()) rtsp = url }
                    }, modifier = Modifier.weight(1f)) { Text("🔍 Dò RTSP", fontSize = 12.sp) }
                    Button(onClick = {
                        val nextCh = (vm.cameras.maxOfOrNull { it.channel } ?: 0) + 1
                        val body = JSONObject()
                            .put("channel", nextCh)
                            .put("name", name.ifBlank { "Camera CH$nextCh" })
                            .put("protocol", "RTSP")
                            .put("ip", ip).put("port", 554)
                            .put("username", user).put("password", pass)
                            .put("rtsp_url", rtsp).put("enabled", 1).put("record_mode", "continuous")
                        vm.saveCamera(null, body) { ok -> if (ok) { name = ""; ip = ""; rtsp = ""; pass = "" } }
                    }, modifier = Modifier.weight(1f)) { Text("+ Thêm", fontSize = 12.sp) }
                }
            }
        }
        items(vm.cameras, key = { it.id }) { cam ->
            Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text("CH${cam.channel} · ${cam.name} [${cam.status}]", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                Text("${cam.protocol} · ${cam.resolution} · Ghi: ${cam.recordMode}", fontSize = 11.sp, color = Color.Gray)
                Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    OutlinedButton(onClick = { vm.rebootCamera(cam.id) }) { Text("Reboot", fontSize = 11.sp) }
                    OutlinedButton(onClick = { vm.deleteCamera(cam.id) }, colors = ButtonDefaults.outlinedButtonColors(contentColor = Color(0xFFEF4444))) { Text("Xóa", fontSize = 11.sp) }
                }
            }
        }
    }
}

@Composable
private fun RecordConfigSubScreen(vm: NVRViewModel) {
    val firstCam = vm.cameras.firstOrNull()
    var camId by remember { mutableIntStateOf(firstCam?.id ?: 0) }
    var mode by remember { mutableStateOf(firstCam?.recordMode ?: "continuous") }
    var codec by remember { mutableStateOf(firstCam?.compressCodec ?: "copy") }
    var crf by remember { mutableStateOf((firstCam?.compressCrf ?: 28).toString()) }
    var segSec by remember { mutableStateOf((firstCam?.segmentSec ?: 300).toString()) }
    var audio by remember { mutableStateOf((firstCam?.recordAudio ?: 1) == 1) }

    LazyColumn(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                vm.cameras.forEach { c ->
                    FilterChip(selected = camId == c.id, onClick = {
                        camId = c.id; mode = c.recordMode; codec = c.compressCodec; crf = c.compressCrf.toString(); segSec = c.segmentSec.toString(); audio = c.recordAudio == 1
                    }, label = { Text("CH${c.channel}") })
                }
            }
        }
        item {
            Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Chế độ ghi", fontSize = 12.sp, color = Color.Gray)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("continuous" to "Liên tục", "motion" to "CĐ", "off" to "Tắt").forEach { (k, lbl) ->
                        FilterChip(selected = mode == k, onClick = { mode = k }, label = { Text(lbl, fontSize = 11.sp) })
                    }
                }
                Text("Chuẩn nén Video", fontSize = 12.sp, color = Color.Gray)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("copy" to "Copy gốc", "h265" to "H.265", "h264" to "H.264").forEach { (k, lbl) ->
                        FilterChip(selected = codec == k, onClick = { codec = k }, label = { Text(lbl, fontSize = 11.sp) })
                    }
                }
                OutlinedTextField(value = crf, onValueChange = { crf = it }, label = { Text("Mức nén CRF (18-32)") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = segSec, onValueChange = { segSec = it }, label = { Text("Thời lượng mỗi tệp (giây)") }, modifier = Modifier.fillMaxWidth())
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.SpaceBetween, modifier = Modifier.fillMaxWidth()) {
                    Text("Ghi âm thanh (AAC)")
                    Switch(checked = audio, onCheckedChange = { audio = it })
                }
                Button(onClick = {
                    val body = JSONObject()
                        .put("record_mode", mode).put("compress_codec", codec)
                        .put("compress_crf", crf.toIntOrNull() ?: 28)
                        .put("segment_sec", segSec.toIntOrNull() ?: 300)
                        .put("record_audio", if (audio) 1 else 0)
                    vm.saveRecordConfig(camId, body)
                }, modifier = Modifier.fillMaxWidth()) { Text("💾 Lưu cấu hình ghi hình") }
            }
        }
    }
}

@Composable
private fun AiConfigSubScreen(vm: NVRViewModel) {
    val firstCam = vm.cameras.firstOrNull()
    var camId by remember { mutableIntStateOf(firstCam?.id ?: 0) }
    var aiOn by remember { mutableStateOf((firstCam?.aiEnabled ?: 1) == 1) }
    var person by remember { mutableStateOf((firstCam?.aiDetectPerson ?: 1) == 1) }
    var vehicle by remember { mutableStateOf((firstCam?.aiDetectVehicle ?: 1) == 1) }
    var animal by remember { mutableStateOf((firstCam?.aiDetectAnimal ?: 0) == 1) }
    var antiWind by remember { mutableStateOf((firstCam?.aiAntiWind ?: 1) == 1) }
    var sens by remember { mutableStateOf((firstCam?.motionSensitivity ?: 60).toString()) }
    var previewDays by remember { mutableStateOf(vm.previewRetentionDays.toString()) }

    LazyColumn(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                vm.cameras.forEach { c ->
                    FilterChip(selected = camId == c.id, onClick = {
                        camId = c.id; aiOn = c.aiEnabled == 1; person = c.aiDetectPerson == 1; vehicle = c.aiDetectVehicle == 1; animal = c.aiDetectAnimal == 1; antiWind = c.aiAntiWind == 1; sens = c.motionSensitivity.toString()
                    }, label = { Text("CH${c.channel}") })
                }
            }
        }
        item {
            Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                ToggleRow("Bật AI SMD Plus", aiOn) { aiOn = it }
                ToggleRow("Phát hiện Người (Person)", person) { person = it }
                ToggleRow("Phát hiện Xe cộ (Vehicle)", vehicle) { vehicle = it }
                ToggleRow("Phát hiện Động vật / Khác", animal) { animal = it }
                ToggleRow("Chống gió / lá cây / ruồi muỗi", antiWind) { antiWind = it }
                OutlinedTextField(value = sens, onValueChange = { sens = it }, label = { Text("Độ nhạy (10-100%)") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = previewDays, onValueChange = { previewDays = it }, label = { Text("Lưu xem trước CĐ (ngày)") }, modifier = Modifier.fillMaxWidth())
                Button(onClick = {
                    val body = JSONObject()
                        .put("ai_enabled", if (aiOn) 1 else 0)
                        .put("ai_detect_person", if (person) 1 else 0)
                        .put("ai_detect_vehicle", if (vehicle) 1 else 0)
                        .put("ai_detect_animal", if (animal) 1 else 0)
                        .put("ai_anti_wind", if (antiWind) 1 else 0)
                        .put("motion_sensitivity", sens.toIntOrNull() ?: 60)
                        .put("motion_preview_retention_days", previewDays.toIntOrNull() ?: 7)
                    vm.saveAiConfig(camId, body)
                }, modifier = Modifier.fillMaxWidth()) { Text("💾 Lưu cấu hình AI") }
            }
        }
    }
}

@Composable
private fun StorageSubScreen(vm: NVRViewModel) {
    var basePath by remember { mutableStateOf("/mnt") }
    var folderName by remember { mutableStateOf("nvr_recordings") }
    LazyColumn(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item { Text("Ổ cứng Hệ thống (${vm.disks.size})", fontWeight = FontWeight.Bold) }
        items(vm.disks) { d ->
            Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(CardBg2).padding(10.dp)) {
                Text("${d.device} (${d.fstype})", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                Text("${d.mountpoint} · ${d.usedHuman} / ${d.totalHuman} (${d.percent.toInt()}%)", fontSize = 11.sp, color = Color.Gray)
            }
        }
        item { Text("Kho lưu trữ Pools (${vm.pools.size})", fontWeight = FontWeight.Bold) }
        items(vm.pools, key = { it.id }) { p ->
            Row(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(CardBg2).padding(10.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Column(modifier = Modifier.weight(1f)) {
                    Text(p.name, fontWeight = FontWeight.Bold, fontSize = 13.sp)
                    Text(p.path, fontSize = 11.sp, color = Color.Gray)
                }
                TextButton(onClick = { vm.deleteStoragePool(p.id) }) { Text("Xóa", color = Color(0xFFEF4444)) }
            }
        }
        item {
            Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Tạo thư mục lưu trữ mới", fontWeight = FontWeight.Bold)
                OutlinedTextField(value = basePath, onValueChange = { basePath = it }, label = { Text("Thư mục gốc") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = folderName, onValueChange = { folderName = it }, label = { Text("Tên thư mục") }, modifier = Modifier.fillMaxWidth())
                Button(onClick = { vm.createStoragePool(basePath, folderName, 90, "overwrite") }, modifier = Modifier.fillMaxWidth()) { Text("📂 Tạo & Thêm Pool") }
            }
        }
    }
}

@Composable
private fun P2PSubScreen(vm: NVRViewModel) {
    LaunchedEffect(Unit) { vm.fetchP2PConfig() }
    val cfg = vm.p2pConfig
    var enabled by remember(cfg) { mutableStateOf(cfg?.enabled ?: true) }
    var code by remember(cfg) { mutableStateOf(cfg?.accessCode ?: "") }
    var stun by remember(cfg) { mutableStateOf(cfg?.stunServer ?: "stun:stun.l.google.com:19302") }
    var turn by remember(cfg) { mutableStateOf(cfg?.turnServer ?: "") }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp).clip(RoundedCornerShape(12.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
        ToggleRow("Bật truyền dẫn P2P", enabled) { enabled = it }
        Text("Số Serial (SN): ${cfg?.deviceSn ?: "—"}", fontSize = 13.sp, color = Color(0xFF38BDF8))
        OutlinedTextField(value = code, onValueChange = { code = it }, label = { Text("Mã xác thực (Access Code)") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = stun, onValueChange = { stun = it }, label = { Text("STUN Server") }, modifier = Modifier.fillMaxWidth())
        OutlinedTextField(value = turn, onValueChange = { turn = it }, label = { Text("TURN Server") }, modifier = Modifier.fillMaxWidth())
        Button(onClick = { vm.saveP2PConfig(enabled, code, stun, turn) }, modifier = Modifier.fillMaxWidth()) { Text("💾 Lưu cấu hình P2P") }
    }
}

@Composable
private fun ScheduleSubScreen(vm: NVRViewModel) {
    var camId by remember { mutableIntStateOf(vm.cameras.firstOrNull()?.id ?: 0) }
    var days by remember { mutableStateOf<Map<String, List<String>>>(emptyMap()) }

    LaunchedEffect(camId) {
        if (camId > 0) vm.fetchSchedule(camId) { days = it }
    }

    Column(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            vm.cameras.forEach { c -> FilterChip(selected = camId == c.id, onClick = { camId = c.id }, label = { Text("CH${c.channel}") }) }
        }
        Text("Áp dụng nhanh lịch ghi hình 7x24:", fontWeight = FontWeight.Bold, fontSize = 13.sp)
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = {
                val m = (0..6).associate { it.toString() to List(24) { "continuous" } }
                days = m; vm.saveSchedule(camId, m)
            }) { Text("24/7 Liên tục", fontSize = 12.sp) }
            Button(onClick = {
                val m = (0..6).associate { it.toString() to List(24) { "motion" } }
                days = m; vm.saveSchedule(camId, m)
            }) { Text("Chuyển động", fontSize = 12.sp) }
            OutlinedButton(onClick = {
                val m = (0..6).associate { it.toString() to List(24) { "off" } }
                days = m; vm.saveSchedule(camId, m)
            }) { Text("Tắt hết", fontSize = 12.sp) }
        }
    }
}

@Composable
private fun SystemAndUsersSubScreen(vm: NVRViewModel) {
    LaunchedEffect(Unit) { vm.fetchRbacMatrix() }
    val st = vm.sysInfo?.settings ?: emptyMap()
    var devName by remember(st) { mutableStateOf(st["device_name"] ?: "NVR-PRO-16CH") }
    var segDur by remember(st) { mutableStateOf(st["segment_duration_sec"] ?: "300") }
    var retDays by remember(st) { mutableStateOf(st["retention_days"] ?: "30") }
    var liveQ by remember(st) { mutableStateOf(st["live_quality"] ?: "hd") }

    LazyColumn(modifier = Modifier.fillMaxSize().padding(12.dp), verticalArrangement = Arrangement.spacedBy(10.dp)) {
        item {
            Column(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(12.dp)).background(CardBg2).padding(12.dp), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text("Cài đặt chung & Chất lượng Live", fontWeight = FontWeight.Bold)
                OutlinedTextField(value = devName, onValueChange = { devName = it }, label = { Text("Tên đầu ghi") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = segDur, onValueChange = { segDur = it }, label = { Text("Thời lượng tệp (giây)") }, modifier = Modifier.fillMaxWidth())
                OutlinedTextField(value = retDays, onValueChange = { retDays = it }, label = { Text("Lưu giữ tối đa (ngày)") }, modifier = Modifier.fillMaxWidth())
                Text("Chất lượng xem trực tiếp:", fontSize = 12.sp, color = Color.Gray)
                Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    listOf("sd" to "SD", "hd" to "HD (Nét)", "fhd" to "Full HD").forEach { (k, lbl) ->
                        FilterChip(selected = liveQ == k, onClick = { liveQ = k }, label = { Text(lbl, fontSize = 11.sp) })
                    }
                }
                Button(onClick = {
                    vm.saveSystemSettings(devName, segDur.toIntOrNull() ?: 300, retDays.toIntOrNull() ?: 30, liveQ)
                }, modifier = Modifier.fillMaxWidth()) { Text("💾 Lưu cài đặt hệ thống") }
            }
        }
        item { Text("Tài khoản & RBAC (${vm.users.size})", fontWeight = FontWeight.Bold) }
        items(vm.users, key = { it.id }) { u ->
            Row(modifier = Modifier.fillMaxWidth().clip(RoundedCornerShape(10.dp)).background(CardBg2).padding(10.dp), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
                Column {
                    Text("${u.username} (${u.role.uppercase()})", fontWeight = FontWeight.Bold, fontSize = 13.sp)
                    Text("${u.permissions.size} quyền · ${u.fullName}", fontSize = 11.sp, color = Color.Gray)
                }
                if (u.username != vm.username) {
                    TextButton(onClick = { vm.deleteUser(u.id) }) { Text("Xóa", color = Color(0xFFEF4444)) }
                }
            }
        }
    }
}

@Composable
private fun ToggleRow(label: String, checked: Boolean, onChange: (Boolean) -> Unit) {
    Row(modifier = Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.SpaceBetween, verticalAlignment = Alignment.CenterVertically) {
        Text(label, fontSize = 13.sp)
        Switch(checked = checked, onCheckedChange = onChange)
    }
}
