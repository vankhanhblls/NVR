package com.nvrpro.mobile

import android.app.Application
import android.content.Context
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.setValue
import androidx.lifecycle.AndroidViewModel
import androidx.lifecycle.viewModelScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import org.json.JSONArray
import org.json.JSONObject
import java.io.BufferedReader
import java.io.InputStreamReader
import java.io.OutputStreamWriter
import java.net.HttpURLConnection
import java.net.URL

data class NVRCamera(
    val id: Int,
    val channel: Int,
    val name: String,
    val protocol: String,
    val ip: String = "",
    val port: Int = 554,
    val username: String = "admin",
    val rtspUrl: String = "",
    val subRtspUrl: String = "",
    val p2pUid: String = "",
    val enabled: Int = 1,
    val recordMode: String = "continuous",
    val isRecording: Int = 0,
    val status: String = "online",
    val resolution: String = "1920x1080",
    val fps: Int = 25,
    val bitrateKbps: Int = 2048,
    val recordAudio: Int = 1,
    val segmentSec: Int = 300,
    val preRecordSec: Int = 5,
    val postRecordSec: Int = 10,
    val motionSensitivity: Int = 60,
    val compressCodec: String = "copy",
    val compressCrf: Int = 28,
    val compressPreset: String = "veryfast",
    val ptzEnabled: Int = 0,
    val aiEnabled: Int = 1,
    val aiDetectPerson: Int = 1,
    val aiDetectVehicle: Int = 1,
    val aiDetectAnimal: Int = 0,
    val aiCooldownSec: Int = 15,
    val aiZoneJson: String = "{\"x1\":10,\"y1\":15,\"x2\":90,\"y2\":90}",
    val aiAntiWind: Int = 1,
    val aiMinAreaPct: Double = 2.5,
    val aiMinFrames: Int = 3
)

data class NVRRecording(
    val id: Int,
    val cameraId: Int,
    val channel: Int,
    val cameraName: String,
    val startTime: String,
    val endTime: String,
    val durationSec: Int,
    val fileSize: Int,
    val recordType: String
)

data class NVREvent(
    val id: Int,
    val timestamp: String,
    val cameraName: String,
    val eventType: String,
    val severity: String,
    val message: String,
    val snapshotPath: String
)

data class NVRDisk(
    val device: String,
    val fstype: String,
    val mountpoint: String,
    val totalHuman: String,
    val usedHuman: String,
    val percent: Double
)

data class NVRStoragePool(
    val id: Int,
    val name: String,
    val path: String,
    val maxUsagePercent: Int,
    val overwritePolicy: String
)

data class NVRSystemInfo(
    val os: String,
    val cpuPercent: Double,
    val ramPercent: Double,
    val cameraCount: Int,
    val recordingCount: Int,
    val ffmpegAvailable: Boolean,
    val ffmpegPath: String,
    val settings: Map<String, String>,
    val networkInterfaces: List<Pair<String, String>>
)

data class NVRP2PConfig(
    val enabled: Boolean,
    val deviceSn: String,
    val accessCode: String,
    val stunServer: String,
    val turnServer: String,
    val connectedPeers: Int
)

data class NVRUser(
    val id: Int,
    val username: String,
    val role: String,
    val fullName: String,
    val permissions: List<String>
)

data class NVRPermissionDef(val key: String, val label: String)

data class NVRDiscoveredDevice(
    val ip: String,
    val port: Int,
    val protocol: String,
    val name: String
)

class NVRViewModel(application: Application) : AndroidViewModel(application) {
    // Hardcoded & hidden server URL (matches iOS app)
    private val baseUrl = "https://nvr.vankhanh2001.io.vn"
    private val prefs = application.getSharedPreferences("nvr_pro_prefs", Context.MODE_PRIVATE)

    var token by mutableStateOf(prefs.getString("token", "") ?: "")
    var username by mutableStateOf(prefs.getString("username", "admin") ?: "admin")
    var isLoggedIn by mutableStateOf(token.isNotEmpty())
    var errorMessage by mutableStateOf("")
    var statusMessage by mutableStateOf("")

    var cameras by mutableStateOf<List<NVRCamera>>(emptyList())
    var recordings by mutableStateOf<List<NVRRecording>>(emptyList())
    var videoDays by mutableStateOf<Set<String>>(emptySet())
    var motionDays by mutableStateOf<Set<String>>(emptySet())
    var previews by mutableStateOf<List<NVREvent>>(emptyList())
    var previewRetentionDays by mutableStateOf(7)
    var events by mutableStateOf<List<NVREvent>>(emptyList())
    var disks by mutableStateOf<List<NVRDisk>>(emptyList())
    var pools by mutableStateOf<List<NVRStoragePool>>(emptyList())
    var sysInfo by mutableStateOf<NVRSystemInfo?>(null)
    var p2pConfig by mutableStateOf<NVRP2PConfig?>(null)
    var users by mutableStateOf<List<NVRUser>>(emptyList())
    var permissionDefs by mutableStateOf<List<NVRPermissionDef>>(emptyList())
    var discoveredDevices by mutableStateOf<List<NVRDiscoveredDevice>>(emptyList())

    fun liveStreamUrl(cameraId: Int): String = "$baseUrl/api/stream/$cameraId?token=$token"
    fun recordingUrl(recId: Int): String = "$baseUrl/api/recordings/$recId/media?token=$token&download=1"
    fun snapshotUrl(path: String): String? = if (path.isBlank()) null else "$baseUrl$path"

    private suspend fun request(
        path: String,
        method: String = "GET",
        body: JSONObject? = null,
        auth: Boolean = true
    ): Pair<Int, String> = withContext(Dispatchers.IO) {
        try {
            val conn = (URL("$baseUrl$path").openConnection() as HttpURLConnection).apply {
                requestMethod = method
                connectTimeout = 12000
                readTimeout = 15000
                if (auth && token.isNotEmpty()) {
                    setRequestProperty("Authorization", "Bearer $token")
                }
                if (body != null) {
                    setRequestProperty("Content-Type", "application/json")
                    doOutput = true
                    OutputStreamWriter(outputStream, Charsets.UTF_8).use { it.write(body.toString()) }
                }
            }
            val code = conn.responseCode
            val stream = if (code in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.let { BufferedReader(InputStreamReader(it)).use { r -> r.readText() } } ?: ""
            conn.disconnect()
            Pair(code, text)
        } catch (e: Exception) {
            Pair(-1, e.localizedMessage ?: "Lỗi kết nối")
        }
    }

    fun login(user: String, pass: String) {
        viewModelScope.launch {
            errorMessage = ""
            val body = JSONObject().put("username", user).put("password", pass)
            val (code, text) = request("/api/auth/login", "POST", body, auth = false)
            if (code == 200) {
                val json = JSONObject(text)
                val tok = json.optString("token", "")
                if (tok.isNotEmpty()) {
                    token = tok
                    username = user
                    prefs.edit().putString("token", tok).putString("username", user).apply()
                    isLoggedIn = true
                    fetchCameras()
                    return@launch
                }
            }
            errorMessage = "Sai tài khoản/mật khẩu hoặc không kết nối được máy chủ"
        }
    }

    fun logout() {
        token = ""
        isLoggedIn = false
        cameras = emptyList()
        prefs.edit().remove("token").apply()
    }

    fun fetchCameras() {
        viewModelScope.launch {
            val (code, text) = request("/api/cameras")
            if (code == 200) {
                val arr = JSONObject(text).optJSONArray("cameras") ?: JSONArray()
                val list = mutableListOf<NVRCamera>()
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    list.add(
                        NVRCamera(
                            id = o.getInt("id"),
                            channel = o.getInt("channel"),
                            name = o.optString("name", "Camera"),
                            protocol = o.optString("protocol", "RTSP"),
                            ip = o.optString("ip", ""),
                            port = o.optInt("port", 554),
                            username = o.optString("username", "admin"),
                            rtspUrl = o.optString("rtsp_url", ""),
                            subRtspUrl = o.optString("sub_rtsp_url", ""),
                            p2pUid = o.optString("p2p_uid", ""),
                            enabled = o.optInt("enabled", 1),
                            recordMode = o.optString("record_mode", "continuous"),
                            isRecording = o.optInt("is_recording", 0),
                            status = o.optString("status", "online"),
                            resolution = o.optString("resolution", "1920x1080"),
                            fps = o.optInt("fps", 25),
                            bitrateKbps = o.optInt("bitrate_kbps", 2048),
                            recordAudio = o.optInt("record_audio", 1),
                            segmentSec = o.optInt("segment_sec", 300),
                            preRecordSec = o.optInt("pre_record_sec", 5),
                            postRecordSec = o.optInt("post_record_sec", 10),
                            motionSensitivity = o.optInt("motion_sensitivity", 60),
                            compressCodec = o.optString("compress_codec", "copy"),
                            compressCrf = o.optInt("compress_crf", 28),
                            compressPreset = o.optString("compress_preset", "veryfast"),
                            ptzEnabled = o.optInt("ptz_enabled", 0),
                            aiEnabled = o.optInt("ai_enabled", 1),
                            aiDetectPerson = o.optInt("ai_detect_person", 1),
                            aiDetectVehicle = o.optInt("ai_detect_vehicle", 1),
                            aiDetectAnimal = o.optInt("ai_detect_animal", 0),
                            aiCooldownSec = o.optInt("ai_cooldown_sec", 15),
                            aiZoneJson = o.optString("ai_zone_json", "{\"x1\":10,\"y1\":15,\"x2\":90,\"y2\":90}"),
                            aiAntiWind = o.optInt("ai_anti_wind", 1),
                            aiMinAreaPct = o.optDouble("ai_min_area_pct", 2.5),
                            aiMinFrames = o.optInt("ai_min_frames", 3)
                        )
                    )
                }
                cameras = list
            }
        }
    }

    fun sendPtz(cameraId: Int, action: String) {
        viewModelScope.launch {
            request("/api/cameras/$cameraId/ptz", "POST", JSONObject().put("action", action).put("speed", 5))
        }
    }

    fun takeSnapshot(cameraId: Int) {
        viewModelScope.launch {
            request("/api/cameras/$cameraId/snapshot", "POST")
            statusMessage = "Đã chụp ảnh nhanh!"
        }
    }

    fun toggleManualRecord(cameraId: Int) {
        viewModelScope.launch {
            request("/api/cameras/$cameraId/manual-record", "POST")
            fetchCameras()
        }
    }

    fun rebootCamera(cameraId: Int) {
        viewModelScope.launch {
            request("/api/cameras/$cameraId/reboot", "POST")
            statusMessage = "Đã gửi lệnh khởi động lại camera"
            fetchCameras()
        }
    }

    fun deleteCamera(cameraId: Int) {
        viewModelScope.launch {
            request("/api/cameras/$cameraId", "DELETE")
            fetchCameras()
        }
    }

    fun saveCamera(id: Int?, payload: JSONObject, onDone: (Boolean) -> Unit) {
        viewModelScope.launch {
            val path = if (id != null) "/api/cameras/$id" else "/api/cameras"
            val method = if (id != null) "PUT" else "POST"
            val (code, _) = request(path, method, payload)
            if (code in 200..299) {
                fetchCameras()
                onDone(true)
            } else {
                onDone(false)
            }
        }
    }

    fun discoverOnvif() {
        viewModelScope.launch {
            val (code, text) = request("/api/cameras/discover", "POST")
            if (code == 200) {
                val arr = JSONObject(text).optJSONArray("devices") ?: JSONArray()
                val list = mutableListOf<NVRDiscoveredDevice>()
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    list.add(NVRDiscoveredDevice(o.optString("ip"), o.optInt("port", 554), o.optString("protocol", "ONVIF"), o.optString("name", "IP Camera")))
                }
                discoveredDevices = list
            }
        }
    }

    fun probeCamera(ip: String, port: Int, user: String, pass: String, proto: String, onResult: (String?) -> Unit) {
        viewModelScope.launch {
            val body = JSONObject().put("ip", ip).put("port", port).put("username", user).put("password", pass).put("protocol", proto)
            val (code, text) = request("/api/cameras/probe", "POST", body)
            if (code == 200) {
                onResult(JSONObject(text).optString("rtsp_url", ""))
            } else {
                onResult(null)
            }
        }
    }

    fun fetchRecordings(cameraId: Int, date: String) {
        viewModelScope.launch {
            val month = date.take(7)
            val (cCode, cText) = request("/api/recordings/calendar?camera_id=$cameraId&month=$month")
            if (cCode == 200) {
                val obj = JSONObject(cText)
                val vd = mutableSetOf<String>()
                val md = mutableSetOf<String>()
                val vArr = obj.optJSONArray("video_days") ?: JSONArray()
                val mArr = obj.optJSONArray("motion_days") ?: JSONArray()
                for (i in 0 until vArr.length()) vd.add(vArr.getString(i))
                for (i in 0 until mArr.length()) md.add(mArr.getString(i))
                videoDays = vd
                motionDays = md
            }
            val (code, text) = request("/api/recordings?camera_id=$cameraId&date=$date")
            if (code == 200) {
                val arr = JSONObject(text).optJSONArray("recordings") ?: JSONArray()
                val list = mutableListOf<NVRRecording>()
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    list.add(
                        NVRRecording(
                            id = o.getInt("id"),
                            cameraId = o.getInt("camera_id"),
                            channel = o.getInt("channel"),
                            cameraName = o.optString("camera_name", "Camera"),
                            startTime = o.optString("start_time", ""),
                            endTime = o.optString("end_time", ""),
                            durationSec = o.optInt("duration_sec", 0),
                            fileSize = o.optInt("file_size", 0),
                            recordType = o.optString("record_type", "continuous")
                        )
                    )
                }
                recordings = list
            }
        }
    }

    fun fetchMotionPreviews() {
        viewModelScope.launch {
            val (code, text) = request("/api/motion-previews?limit=50")
            if (code == 200) {
                val obj = JSONObject(text)
                previewRetentionDays = obj.optInt("retention_days", 7)
                previews = parseEvents(obj.optJSONArray("previews") ?: JSONArray())
            }
        }
    }

    fun fetchEvents() {
        viewModelScope.launch {
            val (code, text) = request("/api/events?limit=80")
            if (code == 200) {
                events = parseEvents(JSONObject(text).optJSONArray("events") ?: JSONArray())
            }
        }
    }

    fun ackAllEvents() {
        viewModelScope.launch {
            request("/api/events/ack-all", "POST")
            fetchEvents()
        }
    }

    private fun parseEvents(arr: JSONArray): List<NVREvent> {
        val list = mutableListOf<NVREvent>()
        for (i in 0 until arr.length()) {
            val o = arr.getJSONObject(i)
            list.add(
                NVREvent(
                    id = o.getInt("id"),
                    timestamp = o.optString("timestamp", ""),
                    cameraName = o.optString("camera_name", "SYSTEM"),
                    eventType = o.optString("event_type", "info"),
                    severity = o.optString("severity", "info"),
                    message = o.optString("message", ""),
                    snapshotPath = o.optString("snapshot_path", "")
                )
            )
        }
        return list
    }

    fun fetchSystemAndStorage() {
        viewModelScope.launch {
            val (sCode, sText) = request("/api/system/info")
            if (sCode == 200) {
                val o = JSONObject(sText)
                val settingsMap = mutableMapOf<String, String>()
                val sObj = o.optJSONObject("settings")
                sObj?.keys()?.forEach { k -> settingsMap[k] = sObj.optString(k, "") }
                val ifaces = mutableListOf<Pair<String, String>>()
                val nArr = o.optJSONArray("network_interfaces") ?: JSONArray()
                for (i in 0 until nArr.length()) {
                    val n = nArr.getJSONObject(i)
                    ifaces.add(n.optString("interface") to n.optString("ip"))
                }
                sysInfo = NVRSystemInfo(
                    os = o.optString("os", ""),
                    cpuPercent = o.optDouble("cpu_percent", 0.0),
                    ramPercent = o.optDouble("ram_percent", 0.0),
                    cameraCount = o.optInt("camera_count", 0),
                    recordingCount = o.optInt("recording_count", 0),
                    ffmpegAvailable = o.optBoolean("ffmpeg_available", false),
                    ffmpegPath = o.optString("ffmpeg_path", ""),
                    settings = settingsMap,
                    networkInterfaces = ifaces
                )
            }
            val (dCode, dText) = request("/api/storage/disks")
            if (dCode == 200) {
                val arr = JSONObject(dText).optJSONArray("disks") ?: JSONArray()
                val list = mutableListOf<NVRDisk>()
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    list.add(NVRDisk(o.optString("device"), o.optString("fstype"), o.optString("mountpoint"), o.optString("total_human"), o.optString("used_human"), o.optDouble("percent", 0.0)))
                }
                disks = list
            }
            val (pCode, pText) = request("/api/storage/pools")
            if (pCode == 200) {
                val arr = JSONObject(pText).optJSONArray("pools") ?: JSONArray()
                val list = mutableListOf<NVRStoragePool>()
                for (i in 0 until arr.length()) {
                    val o = arr.getJSONObject(i)
                    list.add(NVRStoragePool(o.getInt("id"), o.optString("name"), o.optString("path"), o.optInt("max_usage_percent", 90), o.optString("overwrite_policy", "overwrite")))
                }
                pools = list
            }
        }
    }

    fun saveRecordConfig(cameraId: Int, body: JSONObject) {
        viewModelScope.launch {
            request("/api/cameras/$cameraId/record-config", "PUT", body)
            statusMessage = "Đã lưu cấu hình ghi hình!"
            fetchCameras()
        }
    }

    fun saveAiConfig(cameraId: Int, body: JSONObject) {
        viewModelScope.launch {
            request("/api/cameras/$cameraId/ai-config", "PUT", body)
            statusMessage = "Đã lưu cấu hình AI SMD Plus!"
            fetchCameras()
        }
    }

    fun createStoragePool(basePath: String, folderName: String, maxUsage: Int, policy: String) {
        viewModelScope.launch {
            val body = JSONObject()
                .put("base_path", basePath)
                .put("folder_name", folderName)
                .put("add_as_pool", true)
                .put("max_usage_percent", maxUsage)
                .put("overwrite_policy", policy)
            val (code, _) = request("/api/storage/mkdir", "POST", body)
            statusMessage = if (code in 200..299) "Đã tạo thư mục lưu trữ!" else "Lỗi tạo thư mục"
            fetchSystemAndStorage()
        }
    }

    fun deleteStoragePool(poolId: Int) {
        viewModelScope.launch {
            request("/api/storage/pools/$poolId", "DELETE")
            fetchSystemAndStorage()
        }
    }

    fun fetchP2PConfig() {
        viewModelScope.launch {
            val (code, text) = request("/api/p2p/status")
            if (code == 200) {
                val o = JSONObject(text)
                p2pConfig = NVRP2PConfig(
                    enabled = o.optBoolean("enabled", true),
                    deviceSn = o.optString("device_sn", ""),
                    accessCode = o.optString("access_code", ""),
                    stunServer = o.optString("stun_server", ""),
                    turnServer = o.optString("turn_server", ""),
                    connectedPeers = o.optInt("connected_peers", 0)
                )
            }
        }
    }

    fun saveP2PConfig(enabled: Boolean, accessCode: String, stun: String, turn: String) {
        viewModelScope.launch {
            val body = JSONObject()
                .put("enabled", enabled)
                .put("access_code", accessCode)
                .put("stun_server", stun)
                .put("turn_server", turn)
            request("/api/p2p/config", "PUT", body)
            statusMessage = "Đã lưu cấu hình P2P!"
            fetchP2PConfig()
        }
    }

    fun fetchSchedule(cameraId: Int, onLoaded: (Map<String, List<String>>) -> Unit) {
        viewModelScope.launch {
            val (code, text) = request("/api/schedules/$cameraId")
            if (code == 200) {
                val daysObj = JSONObject(text).optJSONObject("days") ?: JSONObject()
                val map = mutableMapOf<String, List<String>>()
                daysObj.keys().forEach { k ->
                    val arr = daysObj.optJSONArray(k) ?: JSONArray()
                    val hrs = mutableListOf<String>()
                    for (i in 0 until arr.length()) hrs.add(arr.getString(i))
                    map[k] = hrs
                }
                onLoaded(map)
            }
        }
    }

    fun saveSchedule(cameraId: Int, days: Map<String, List<String>>) {
        viewModelScope.launch {
            val dObj = JSONObject()
            days.forEach { (k, v) -> dObj.put(k, JSONArray(v)) }
            request("/api/schedules/$cameraId", "PUT", JSONObject().put("days", dObj))
            statusMessage = "Đã lưu lịch ghi hình!"
        }
    }

    fun saveSystemSettings(deviceName: String, segDur: Int, retentionDays: Int, liveQuality: String) {
        viewModelScope.launch {
            val body = JSONObject()
                .put("device_name", deviceName)
                .put("segment_duration_sec", segDur.toString())
                .put("retention_days", retentionDays.toString())
                .put("live_quality", liveQuality)
            request("/api/system/settings", "PUT", body)
            statusMessage = "Đã lưu cài đặt hệ thống!"
            fetchSystemAndStorage()
        }
    }

    fun detectFfmpeg(customPath: String) {
        viewModelScope.launch {
            request("/api/system/ffmpeg/detect", "POST", JSONObject().put("path", customPath))
            fetchSystemAndStorage()
        }
    }

    fun fetchRbacMatrix() {
        viewModelScope.launch {
            val (code, text) = request("/api/rbac/matrix")
            if (code == 200) {
                val obj = JSONObject(text)
                val defs = mutableListOf<NVRPermissionDef>()
                val dArr = obj.optJSONArray("permission_defs") ?: JSONArray()
                for (i in 0 until dArr.length()) {
                    val d = dArr.getJSONObject(i)
                    defs.add(NVRPermissionDef(d.optString("key"), d.optString("label")))
                }
                permissionDefs = defs

                val uList = mutableListOf<NVRUser>()
                val uArr = obj.optJSONArray("users") ?: JSONArray()
                for (i in 0 until uArr.length()) {
                    val u = uArr.getJSONObject(i)
                    val perms = mutableListOf<String>()
                    val pArr = u.optJSONArray("permissions") ?: JSONArray()
                    for (j in 0 until pArr.length()) perms.add(pArr.getString(j))
                    uList.add(NVRUser(u.getInt("id"), u.optString("username"), u.optString("role"), u.optString("full_name"), perms))
                }
                users = uList
            }
        }
    }

    fun createUser(user: String, pass: String, role: String, fullName: String, onDone: (Boolean) -> Unit) {
        viewModelScope.launch {
            val body = JSONObject().put("username", user).put("password", pass).put("role", role).put("full_name", fullName)
            val (code, _) = request("/api/users", "POST", body)
            if (code in 200..299) {
                fetchRbacMatrix()
                onDone(true)
            } else onDone(false)
        }
    }

    fun updateUserPermissions(userId: Int, role: String, perms: List<String>) {
        viewModelScope.launch {
            val body = JSONObject().put("role", role).put("permissions", JSONArray(perms))
            request("/api/users/$userId/permissions", "PUT", body)
            fetchRbacMatrix()
        }
    }

    fun deleteUser(userId: Int) {
        viewModelScope.launch {
            request("/api/users/$userId", "DELETE")
            fetchRbacMatrix()
        }
    }
}
