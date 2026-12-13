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

struct NVREvent: Identifiable, Codable {
    let id: Int
    let timestamp: String
    let camera_name: String?
    let event_type: String
    let severity: String
    let message: String
    let snapshot_path: String?
}

@MainActor
class NVRClient: ObservableObject {
    @AppStorage("nvr_server_url") var serverURL: String = "http://192.168.1.100:8000"
    @AppStorage("nvr_p2p_sn") var p2pSN: String = ""
    @AppStorage("nvr_use_p2p") var useP2P: Bool = true
    @AppStorage("nvr_token") var token: String = ""
    @AppStorage("nvr_username") var username: String = "admin"

    @Published var isLoggedIn: Bool = false
    @Published var p2pConnected: Bool = false
    @Published var cameras: [NVRCamera] = []
    @Published var previews: [NVREvent] = []
    @Published var events: [NVREvent] = []
    @Published var errorMessage: String = ""

    private var p2pSocket: URLSessionWebSocketTask?

    init() {
        self.isLoggedIn = !token.isEmpty
    }

    var cleanBaseURL: String {
        serverURL.trimmingCharacters(in: .whitespacesAndNewlines).trimmingCharacters(in: CharacterSet(charactersIn: "/"))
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

    func fetchMotionPreviews() async {
        guard let req = authedRequest("/api/motion-previews?limit=40") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            struct Res: Codable { let previews: [NVREvent] }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.previews = decoded.previews
            }
        } catch {}
    }

    func fetchEvents() async {
        guard let req = authedRequest("/api/events?limit=60") else { return }
        do {
            let (data, _) = try await URLSession.shared.data(for: req)
            struct Res: Codable { let events: [NVREvent] }
            if let decoded = try? JSONDecoder().decode(Res.self, from: data) {
                self.events = decoded.events
            }
        } catch {}
    }

    func sendPTZ(cameraId: Int, action: String) async {
        guard let req = authedRequest("/api/cameras/\(cameraId)/ptz", method: "POST", body: ["action": action, "speed": 5]) else { return }
        _ = try? await URLSession.shared.data(for: req)
    }

    func takeSnapshot(cameraId: Int) async {
        guard let req = authedRequest("/api/cameras/\(cameraId)/snapshot", method: "POST") else { return }
        _ = try? await URLSession.shared.data(for: req)
    }

    func liveStreamURL(cameraId: Int) -> URL? {
        URL(string: "\(cleanBaseURL)/api/stream/\(cameraId)?token=\(token)")
    }

    func snapshotURL(_ path: String?) -> URL? {
        guard let p = path, !p.isEmpty else { return nil }
        return URL(string: "\(cleanBaseURL)\(p)")
    }
}

