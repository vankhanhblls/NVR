import Foundation
import SwiftUI
import UserNotifications

struct NVRCamera: Identifiable, Codable {
    let id: Int
    let channel: Int
    let name: String
    let protocolType: String
    let ip: String?
    let port: Int?
    let username: String?
    let rtsp_url: String?
    let sub_rtsp_url: String?
    let p2p_uid: String?
    let enabled: Int
    let record_mode: String
    let is_recording: Int
    let status: String?
    let resolution: String?
    let fps: Int?
    let bitrate_kbps: Int?
    let record_audio: Int?
    let segment_sec: Int?
    let pre_record_sec: Int?
    let post_record_sec: Int?
    let motion_sensitivity: Int?
    let compress_codec: String?
    let compress_crf: Int?
    let compress_preset: String?
    let ptz_enabled: Int?
    let ai_enabled: Int?
    let ai_detect_person: Int?
    let ai_detect_vehicle: Int?
    let ai_detect_animal: Int?
    let ai_min_confidence: Int?
    let ai_cooldown_sec: Int?
    let ai_zone_json: String?
    let ai_anti_wind: Int?
    let ai_min_area_pct: Double?
    let ai_min_frames: Int?
    let ai_schedule_json: String?

    enum CodingKeys: String, CodingKey {
        case id, channel, name, ip, port, username, rtsp_url, sub_rtsp_url, p2p_uid
        case enabled, record_mode, is_recording, status, resolution, fps, bitrate_kbps
        case record_audio, segment_sec, pre_record_sec, post_record_sec, motion_sensitivity
        case compress_codec, compress_crf, compress_preset, ptz_enabled
        case ai_enabled, ai_detect_person, ai_detect_vehicle, ai_detect_animal
        case ai_min_confidence, ai_cooldown_sec, ai_zone_json, ai_anti_wind
        case ai_min_area_pct, ai_min_frames, ai_schedule_json
        case protocolType = "protocol"
    }
}

struct NVRRecording: Identifiable, Codable {
    let id: Int
    let camera_id: Int
    let channel: Int
    let camera_name: String?
    let file_path: String
    let start_time: String
    let end_time: String
    let duration_sec: Int
    let file_size: Int
    let record_type: String
}

struct NVREvent: Identifiable, Codable {
    let id: Int
    let timestamp: String
    let camera_id: Int?
    let camera_name: String?
    let event_type: String
    let severity: String
    let message: String
    let snapshot_path: String?
}

struct NVRDisk: Identifiable, Codable {
    var id: String { device + mountpoint }
    let device: String
    let model: String
    let fstype: String
    let mountpoint: String
    let total_human: String
    let used_human: String
    let free_human: String
    let percent: Double
}

struct NVRStoragePool: Identifiable, Codable {
    let id: Int
    let name: String
    let path: String
    let max_usage_percent: Int
    let overwrite_policy: String
    let is_active: Int
    let priority: Int
    let used_human: String?
    let total_human: String?
    let percent: Double?
}

struct NVRNetworkIface: Identifiable, Codable {
    var id: String { interface + ip }
    let interface: String
    let ip: String
    let netmask: String?
}

struct NVRSystemInfo: Codable {
    let os: String
    let hostname: String
    let ffmpeg_available: Bool
    let ffmpeg_path: String?
    let ffmpeg_version: String?
    let cpu_percent: Double
    let ram_percent: Double
    let camera_count: Int
    let recording_count: Int
    let network_interfaces: [NVRNetworkIface]?
    let settings: [String: String]?
}

struct NVRP2PConfig: Codable {
    var enabled: Bool
    var device_sn: String
    var access_code: String
    var stun_server: String
    var turn_server: String
    var connected_peers: Int?
}

struct NVRPermissionDef: Identifiable, Codable {
    var id: String { key }
    let key: String
    let label: String
}

struct NVRUser: Identifiable, Codable {
    let id: Int
    let username: String
    let role: String
    let full_name: String
    let enabled: Int
    let created_at: String
    let permissions: [String]?
}

struct NVRDiscoveredDevice: Identifiable, Codable {
    var id: String { ip }
    let ip: String
    let port: Int
    let protocolType: String
    let xaddr: String
    let name: String

    enum CodingKeys: String, CodingKey {
        case ip, port, xaddr, name
        case protocolType = "protocol"
    }
}

@MainActor
class NVRClient: ObservableObject {
    // Hardcoded & hidden NVR server endpoint
    private let fixedServerURL: String = "https://nvr.vankhanh2001.io.vn"

    @AppStorage("nvr_p2p_sn") var p2pSN: String = ""
    @AppStorage("nvr_use_p2p") var useP2P: Bool = false
    @AppStorage("nvr_faceid_enabled") var faceIDEnabled: Bool = true
    @AppStorage("nvr_token") var token: String = ""
    @AppStorage("nvr_username") var username: String = "admin"

    @Published var isLoggedIn: Bool = false
    @Published var p2pConnected: Bool = false
    @Published var cameras: [NVRCamera] = []
    @Published var recordings: [NVRRecording] = []
    @Published var videoDays: Set<String> = []
    @Published var motionDays: Set<String> = []
    @Published var previews: [NVREvent] = []
    @Published var previewRetentionDays: Int = 7
    @Published var events: [NVREvent] = []
    @Published var disks: [NVRDisk] = []
    @Published var pools: [NVRStoragePool] = []
    @Published var sysInfo: NVRSystemInfo?
    @Published var p2pConfig: NVRP2PConfig?
    @Published var users: [NVRUser] = []
    @Published var permissionDefs: [NVRPermissionDef] = []
    @Published var discoveredDevices: [NVRDiscoveredDevice] = []
    @Published var activeBannerEvent: NVREvent?
    @Published var errorMessage: String = ""
    @Published var toastMessage: String = ""

    private var p2pSocket: URLSessionWebSocketTask?
    private var monitorTask: Task<Void, Never>?
    private var lastSeenEventId: Int = 0

    init() {
        self.isLoggedIn = !token.isEmpty && !faceIDEnabled
    }

    var hasSavedSession: Bool { !token.isEmpty }

    var cleanBaseURL: String {
        fixedServerURL
    }

    func unlockWithFaceID() async {
        guard hasSavedSession else { return }
        let ok = await BiometricAuth.authenticate(reason: "Mở khóa NVR Pro bằng Face ID")
        if ok {
            self.isLoggedIn = true
            if self.useP2P { self.connectP2PSignaling() }
            await fetchCameras()
        } else {
            self.errorMessage = "Xác thực Face ID thất bại"
        }
    }

    func connectP2PSignaling() {
        disconnectP2P()
        guard useP2P, !p2pSN.isEmpty else { return }
        let wsBase = cleanBaseURL
            .replacingOccurrences(of: "https://", with: "wss://")
            .replacingOccurrences(of: "http://", with: "ws://")
        guard let url = URL(string: "\(wsBase)/ws/p2p/\(p2pSN)?role=ios_client") else { return }
        let task = URLSession.shared.webSocketTask(with: url)
        self.p2pSocket = task
        task.resume()
        self.p2pConnected = true
        receiveP2PLoop(task)
    }

    private func receiveP2PLoop(_ task: URLSessionWebSocketTask) {
        task.receive { [weak self] result in
            switch result {
            case .success:
                Task { @MainActor in
                    self?.p2pConnected = true
                    self?.receiveP2PLoop(task)
                }
            case .failure:
                Task { @MainActor in
                    self?.p2pConnected = false
                }
            }
        }
    }

    func disconnectP2P() {
        p2pSocket?.cancel(with: .goingAway, reason: nil)
        p2pSocket = nil
        p2pConnected = false
    }

    func login(user: String, pass: String) async {
        errorMessage = ""
        guard let url = URL(string: "\(cleanBaseURL)/api/auth/login") else {
            errorMessage = "Địa chỉ máy chủ không hợp lệ"
            return
        }
        var req = URLRequest(url: url)
        req.httpMethod = "POST"
        req.setValue("application/json", forHTTPHeaderField: "Content-Type")
        req.httpBody = try? JSONSerialization.data(withJSONObject: ["username": user, "password": pass])

        do {
            let (data, resp) = try await URLSession.shared.data(for: req)
            guard let http = resp as? HTTPURLResponse, http.statusCode == 200 else {
                errorMessage = "Sai tài khoản/mật khẩu hoặc không kết nối được NVR"
                return
            }
            if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let tok = json["token"] as? String {
                self.token = tok
                self.username = user
                self.isLoggedIn = true
                if self.useP2P { self.connectP2PSignaling() }
                await fetchCameras()
            }
        } catch {
            errorMessage = "Lỗi kết nối: \(error.localizedDescription)"
        }
    }

    func startMotionMonitor() {
        monitorTask?.cancel()
        UNUserNotificationCenter.current().requestAuthorization(options: [.alert, .sound, .badge]) { _, _ in }
        monitorTask = Task { [weak self] in
            while !Task.isCancelled {
                guard let self = self, self.isLoggedIn else { break }
                if let req = self.authedRequest("/api/motion-previews?limit=1"),
                   let (data, _) = try? await URLSession.shared.data(for: req) {
                    struct Res: Codable { let previews: [NVREvent] }
                    if let decoded = try? JSONDecoder().decode(Res.self, from: data),
                       let latest = decoded.previews.first {
                        if self.lastSeenEventId == 0 {
                            self.lastSeenEventId = latest.id
                        } else if latest.id > self.lastSeenEventId {
                            self.lastSeenEventId = latest.id
                            self.triggerMotionAlert(latest)
                        }
                    }
                }
                try? await Task.sleep(nanoseconds: 6_000_000_000)
            }
        }
    }

    private func triggerMotionAlert(_ ev: NVREvent) {
        withAnimation(.spring()) {
            self.activeBannerEvent = ev
        }
        let content = UNMutableNotificationContent()
        content.title = "🚨 Cảnh báo \(ev.camera_name ?? "Camera")"
        content.body = ev.message
        content.sound = .default
        let req = UNNotificationRequest(identifier: "nvr_ev_\(ev.id)", content: content, trigger: nil)
        UNUserNotificationCenter.current().add(req)

        Task {
            try? await Task.sleep(nanoseconds: 5_000_000_000)
            if self.activeBannerEvent?.id == ev.id {
                withAnimation(.easeOut) { self.activeBannerEvent = nil }
            }
        }
    }

    func fetchCalendar(cameraId: Int, month: String) async {
        guard let calReq = authedRequest("/api/recordings/calendar?camera_id=\(cameraId)&month=\(month)"),
              let (calData, _) = try? await URLSession.shared.data(for: calReq) else { return }
        struct CalRes: Codable { let video_days: [String]; let motion_days: [String] }
        if let c = try? JSONDecoder().decode(CalRes.self, from: calData) {
            self.videoDays = Set(c.video_days)
            self.motionDays = Set(c.motion_days)
        }
    }

    func logout() {
        monitorTask?.cancel()
        monitorTask = nil
        disconnectP2P()
        token = ""
        isLoggedIn = false
        cameras = []
    }

    private func authedRequest(_ path: String, method: String = "GET", body: [String: Any]? = nil) -> URLRequest? {
        guard let url = URL(string: "\(cleanBaseURL)\(path)") else { return nil }
        var req = URLRequest(url: url)
        req.httpMethod = method
        req.setValue("Bearer \(token)", forHTTPHeaderField: "Authorization")
        if let body = body {
            req.setValue("application/json", forHTTPHeaderField: "Content-Type")
            req.httpBody = try? JSONSerialization.data(withJSONObject: body)
        }
        return req
    }

    // MARK: - Cameras
    func fetchCameras() async {
        guard let req = authedRequest("/api/cameras") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            struct Res: Codable { let cameras: [NVRCamera] }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.cameras = decoded.cameras
            }
        } catch {}
    }

    func saveCamera(id: Int?, payload: [String: Any]) async -> Bool {
        let path = id != nil ? "/api/cameras/\(id!)" : "/api/cameras"
        let method = id != nil ? "PUT" : "POST"
        guard let req = authedRequest(path, method: method, body: payload) else { return false }
        do {
            let (_, resp) = try await URLSession.shared.data(for: req)
            if let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode) {
                await fetchCameras()
                return true
            }
        } catch {}
        return false
    }

    func deleteCamera(cameraId: Int) async {
        guard let req = authedRequest("/api/cameras/\(cameraId)", method: "DELETE") else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchCameras()
    }

    func discoverOnvif() async {
        guard let req = authedRequest("/api/cameras/discover", method: "POST") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            struct Res: Codable { let devices: [NVRDiscoveredDevice] }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.discoveredDevices = decoded.devices
            }
        } catch {}
    }

    func probeCamera(ip: String, port: Int, username: String, password: String, proto: String) async -> String? {
        let body: [String: Any] = [
            "ip": ip, "port": port, "username": username, "password": password, "protocol": proto
        ]
        guard let req = authedRequest("/api/cameras/probe", method: "POST", body: body) else { return nil }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            if let json = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
               let url = json["rtsp_url"] as? String {
                return url
            }
        } catch {}
        return nil
    }

    // MARK: - Recordings & Events
    func fetchRecordings(cameraId: Int, date: String) async {
        let month = String(date.prefix(7))
        await fetchCalendar(cameraId: cameraId, month: month)
        guard let req = authedRequest("/api/recordings?camera_id=\(cameraId)&date=\(date)") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            struct Res: Codable { let recordings: [NVRRecording] }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.recordings = decoded.recordings
            }
        } catch {}
    }

    func fetchMotionPreviews() async {
        guard let req = authedRequest("/api/motion-previews?limit=50") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            struct Res: Codable { let previews: [NVREvent]; let retention_days: Int? }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.previews = decoded.previews
                if let d = decoded.retention_days { self.previewRetentionDays = d }
            }
        } catch {}
    }

    func fetchEvents() async {
        guard let req = authedRequest("/api/events?limit=80") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            struct Res: Codable { let events: [NVREvent] }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.events = decoded.events
            }
        } catch {}
    }

    func ackAllEvents() async {
        guard let req = authedRequest("/api/events/ack-all", method: "POST") else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchEvents()
    }

    func sendPTZ(cameraId: Int, action: String) async {
        guard let req = authedRequest("/api/cameras/\(cameraId)/ptz", method: "POST", body: ["action": action, "speed": 5]) else { return }
        _ = try? await URLSession.shared.data(for: req)
    }

    func takeSnapshot(cameraId: Int) async {
        guard let req = authedRequest("/api/cameras/\(cameraId)/snapshot", method: "POST") else { return }
        _ = try? await URLSession.shared.data(for: req)
    }

    func toggleManualRecord(cameraId: Int) async {
        guard let req = authedRequest("/api/cameras/\(cameraId)/manual-record", method: "POST") else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchCameras()
    }

    func rebootCamera(cameraId: Int) async {
        guard let req = authedRequest("/api/cameras/\(cameraId)/reboot", method: "POST") else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchCameras()
    }

    // MARK: - Storage & System
    func fetchSystemAndDisks() async {
        if let req = authedRequest("/api/system/info"),
           let (data, _) = try? await URLSession.shared.data(for: req),
           let info = try? JSONDecoder().decode(NVRSystemInfo.self, from: data) {
            self.sysInfo = info
        }
        if let req = authedRequest("/api/storage/disks"),
           let (data, _) = try? await URLSession.shared.data(for: req) {
            struct DiskRes: Codable { let disks: [NVRDisk] }
            if let d = try? JSONDecoder().decode(DiskRes.self, from: data) {
                self.disks = d.disks
            }
        }
        if let req = authedRequest("/api/storage/pools"),
           let (data, _) = try? await URLSession.shared.data(for: req) {
            struct PoolRes: Codable { let pools: [NVRStoragePool] }
            if let p = try? JSONDecoder().decode(PoolRes.self, from: data) {
                self.pools = p.pools
            }
        }
    }

    func createStoragePoolDir(basePath: String, folderName: String, maxUsage: Int, overwritePolicy: String) async -> Bool {
        let body: [String: Any] = [
            "base_path": basePath,
            "folder_name": folderName,
            "add_as_pool": true,
            "max_usage_percent": maxUsage,
            "overwrite_policy": overwritePolicy,
        ]
        guard let req = authedRequest("/api/storage/mkdir", method: "POST", body: body) else { return false }
        do {
            let (_, resp) = try await URLSession.shared.data(for: req)
            if let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode) {
                await fetchSystemAndDisks()
                return true
            }
        } catch {}
        return false
    }

    func deleteStoragePool(poolId: Int) async {
        guard let req = authedRequest("/api/storage/pools/\(poolId)", method: "DELETE") else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchSystemAndDisks()
    }

    func saveSystemSettings(deviceName: String, segDur: Int, retentionDays: Int, liveQuality: String) async {
        let body: [String: Any] = [
            "device_name": deviceName,
            "segment_duration_sec": String(segDur),
            "retention_days": String(retentionDays),
            "live_quality": liveQuality,
        ]
        guard let req = authedRequest("/api/system/settings", method: "PUT", body: body) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchSystemAndDisks()
    }

    func detectFfmpeg(customPath: String = "") async {
        guard let req = authedRequest("/api/system/ffmpeg/detect", method: "POST", body: ["path": customPath]) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchSystemAndDisks()
    }

    // MARK: - Record Config & AI Config (Full Web Parity)
    func saveRecordConfig(
        cameraId: Int, mode: String, resolution: String, fps: Int, bitrate: Int,
        audio: Bool, segSec: Int, preSec: Int, postSec: Int, motionSens: Int,
        codec: String, crf: Int, preset: String
    ) async {
        let body: [String: Any] = [
            "record_mode": mode,
            "resolution": resolution,
            "fps": fps,
            "bitrate_kbps": bitrate,
            "record_audio": audio ? 1 : 0,
            "segment_sec": segSec,
            "pre_record_sec": preSec,
            "post_record_sec": postSec,
            "motion_sensitivity": motionSens,
            "compress_codec": codec,
            "compress_crf": crf,
            "compress_preset": preset,
        ]
        guard let req = authedRequest("/api/cameras/\(cameraId)/record-config", method: "PUT", body: body) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchCameras()
    }

    func saveAIConfig(
        cameraId: Int, enabled: Bool, person: Bool, vehicle: Bool, animal: Bool,
        sensitivity: Int, cooldown: Int, antiWind: Bool, minArea: Double, minFrames: Int,
        zoneJson: String, scheduleJson: String?, previewDays: Int
    ) async {
        var body: [String: Any] = [
            "ai_enabled": enabled ? 1 : 0,
            "ai_detect_person": person ? 1 : 0,
            "ai_detect_vehicle": vehicle ? 1 : 0,
            "ai_detect_animal": animal ? 1 : 0,
            "motion_sensitivity": sensitivity,
            "ai_cooldown_sec": cooldown,
            "ai_anti_wind": antiWind ? 1 : 0,
            "ai_min_area_pct": minArea,
            "ai_min_frames": minFrames,
            "ai_zone_json": zoneJson,
            "motion_preview_retention_days": previewDays,
        ]
        if let sched = scheduleJson {
            body["ai_schedule_json"] = sched
        }
        guard let req = authedRequest("/api/cameras/\(cameraId)/ai-config", method: "PUT", body: body) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchCameras()
    }

    // MARK: - P2P Config
    func fetchP2PConfig() async {
        guard let req = authedRequest("/api/p2p/status"),
              let (data, _) = try? await URLSession.shared.data(for: req),
              let cfg = try? JSONDecoder().decode(NVRP2PConfig.self, from: data) else { return }
        self.p2pConfig = cfg
        self.p2pSN = cfg.device_sn
    }

    func saveP2PConfig(enabled: Bool, accessCode: String, stun: String, turn: String) async {
        let body: [String: Any] = [
            "enabled": enabled,
            "access_code": accessCode,
            "stun_server": stun,
            "turn_server": turn,
        ]
        guard let req = authedRequest("/api/p2p/config", method: "PUT", body: body) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchP2PConfig()
    }

    // MARK: - Recording Schedule 24/7
    func fetchSchedule(cameraId: Int) async -> [String: [String]] {
        guard let req = authedRequest("/api/schedules/\(cameraId)"),
              let (data, _) = try? await URLSession.shared.data(for: req) else { return [:] }
        struct Res: Codable { let days: [String: [String]] }
        if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
            return decoded.days
        }
        return [:]
    }

    func saveSchedule(cameraId: Int, days: [String: [String]]) async {
        guard let req = authedRequest("/api/schedules/\(cameraId)", method: "PUT", body: ["days": days]) else { return }
        _ = try? await URLSession.shared.data(for: req)
    }

    // MARK: - Users & RBAC Matrix
    func fetchRbacMatrix() async {
        guard let req = authedRequest("/api/rbac/matrix"),
              let (data, _) = try? await URLSession.shared.data(for: req) else { return }
        struct Res: Codable {
            let permission_defs: [NVRPermissionDef]
            let users: [NVRUser]
        }
        if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
            self.permissionDefs = decoded.permission_defs
            self.users = decoded.users
        }
    }

    func createUser(username: String, password: String, role: String, fullName: String) async -> Bool {
        let body: [String: Any] = [
            "username": username, "password": password, "role": role, "full_name": fullName
        ]
        guard let req = authedRequest("/api/users", method: "POST", body: body) else { return false }
        do {
            let (_, resp) = try await URLSession.shared.data(for: req)
            if let http = resp as? HTTPURLResponse, (200...299).contains(http.statusCode) {
                await fetchRbacMatrix()
                return true
            }
        } catch {}
        return false
    }

    func updateUserPermissions(userId: Int, role: String, permissions: [String]) async {
        let body: [String: Any] = ["role": role, "permissions": permissions]
        guard let req = authedRequest("/api/users/\(userId)/permissions", method: "PUT", body: body) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchRbacMatrix()
    }

    func deleteUser(userId: Int) async {
        guard let req = authedRequest("/api/users/\(userId)", method: "DELETE") else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchRbacMatrix()
    }

    // MARK: - Media URLs
    func liveStreamURL(cameraId: Int) -> URL? {
        URL(string: "\(cleanBaseURL)/api/stream/\(cameraId)?token=\(token)")
    }

    func recordingHardwareURL(recId: Int) -> URL? {
        URL(string: "\(cleanBaseURL)/api/recordings/\(recId)/media?token=\(token)&download=1")
    }

    func snapshotURL(_ path: String?) -> URL? {
        guard let p = path, !p.isEmpty else { return nil }
        return URL(string: "\(cleanBaseURL)\(p)")
    }
}
