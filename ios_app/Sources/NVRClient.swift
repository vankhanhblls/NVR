import Foundation
import SwiftUI

struct NVRCamera: Identifiable, Codable {
    let id: Int
    let channel: Int
    let name: String
    let protocolType: String
    let enabled: Int
    let record_mode: String
    let is_recording: Int
    let resolution: String?
    let ptz_enabled: Int?

    enum CodingKeys: String, CodingKey {
        case id, channel, name, enabled, record_mode, is_recording, resolution, ptz_enabled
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

struct NVRSystemInfo: Codable {
    let os: String
    let hostname: String
    let ffmpeg_available: Bool
    let cpu_percent: Double
    let ram_percent: Double
    let camera_count: Int
    let recording_count: Int
}

@MainActor
class NVRClient: ObservableObject {
    @AppStorage("nvr_server_url") var serverURL: String = "http://192.168.1.100:8000"
    @AppStorage("nvr_p2p_sn") var p2pSN: String = ""
    @AppStorage("nvr_use_p2p") var useP2P: Bool = true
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
    @Published var events: [NVREvent] = []
    @Published var disks: [NVRDisk] = []
    @Published var sysInfo: NVRSystemInfo?
    @Published var errorMessage: String = ""
    @Published var toastMessage: String = ""

    private var p2pSocket: URLSessionWebSocketTask?

    init() {
        // If Face ID is enabled and token exists, require Face ID on LoginView instead of auto-bypassing
        self.isLoggedIn = !token.isEmpty && !faceIDEnabled
    }

    var hasSavedSession: Bool { !token.isEmpty }

    var cleanBaseURL: String {
        serverURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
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

    func logout() {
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

    func fetchRecordings(cameraId: Int, date: String) async {
        let month = String(date.prefix(7))
        if let calReq = authedRequest("/api/recordings/calendar?camera_id=\(cameraId)&month=\(month)") {
            if let (calData, _) = try? await URLSession.shared.data(for: calReq) {
                struct CalRes: Codable { let video_days: [String]; let motion_days: [String] }
                if let c = try? JSONDecoder().decode(CalRes.self, from: calData) {
                    self.videoDays = Set(c.video_days)
                    self.motionDays = Set(c.motion_days)
                }
            }
        }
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
            struct Res: Codable { let previews: [NVREvent] }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.previews = decoded.previews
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
    }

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
    }

    func saveRecordConfig(cameraId: Int, mode: String, codec: String, crf: Int) async {
        let body: [String: Any] = [
            "record_mode": mode,
            "compress_codec": codec,
            "compress_crf": crf,
            "compress_preset": "veryfast",
        ]
        guard let req = authedRequest("/api/cameras/\(cameraId)/record-config", method: "PUT", body: body) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchCameras()
    }

    func saveAIConfig(cameraId: Int, enabled: Bool, person: Bool, vehicle: Bool, antiWind: Bool, previewDays: Int) async {
        let body: [String: Any] = [
            "ai_enabled": enabled ? 1 : 0,
            "ai_detect_person": person ? 1 : 0,
            "ai_detect_vehicle": vehicle ? 1 : 0,
            "ai_anti_wind": antiWind ? 1 : 0,
            "motion_preview_retention_days": previewDays,
        ]
        guard let req = authedRequest("/api/cameras/\(cameraId)/ai-config", method: "PUT", body: body) else { return }
        _ = try? await URLSession.shared.data(for: req)
        await fetchCameras()
    }

    func liveStreamURL(cameraId: Int) -> URL? {
        URL(string: "\(cleanBaseURL)/api/stream/\(cameraId)?token=\(token)")
    }

    /// Raw H.265/H.264 MP4 stream so iPhone decodes H.265/H.264 natively in hardware (0% server CPU)
    func recordingHardwareURL(recId: Int) -> URL? {
        URL(string: "\(cleanBaseURL)/api/recordings/\(recId)/media?token=\(token)&download=1")
    }

    func snapshotURL(_ path: String?) -> URL? {
        guard let p = path, !p.isEmpty else { return nil }
        return URL(string: "\(cleanBaseURL)\(p)")
    }
}
