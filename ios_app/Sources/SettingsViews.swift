import SwiftUI

// MARK: - 1. Quản lý Camera (Add / Edit / Delete / ONVIF Scan / Probe / Reboot)
struct CameraManagementSettingsView: View {
    @EnvironmentObject var api: NVRClient
    @State private var showAddSheet: Bool = false
    @State private var editingCam: NVRCamera?
    @State private var scanning: Bool = false

    var body: some View {
        Form {
            Section {
                Button(action: {
                    scanning = true
                    Task { await api.discoverOnvif(); scanning = false }
                }) {
                    Label(scanning ? "Đang quét ONVIF LAN..." : "Quét Camera ONVIF trong mạng LAN", systemImage: "antenna.radiowaves.left.and.right")
                }
                .disabled(scanning)

                if !api.discoveredDevices.isEmpty {
                    ForEach(api.discoveredDevices) { dev in
                        HStack {
                            VStack(alignment: .leading) {
                                Text(dev.name).font(.subheadline.bold())
                                Text("\(dev.ip):\(dev.port) · \(dev.protocolType)").font(.caption2).foregroundColor(.gray)
                            }
                            Spacer()
                            Button("Chọn") {
                                editingCam = nil
                                showAddSheet = true
                            }.buttonStyle(.bordered).font(.caption2)
                        }
                    }
                }
            } header: { Text("Quét thiết bị LAN") }

            Section("Danh sách Camera (\(api.cameras.count))") {
                ForEach(api.cameras) { cam in
                    VStack(alignment: .leading, spacing: 6) {
                        HStack {
                            Circle()
                                .fill((cam.status ?? "online") == "online" ? Color.green : ((cam.status ?? "") == "reconnecting" ? Color.orange : Color.red))
                                .frame(width: 8, height: 8)
                            Text("CH\(cam.channel) · \(cam.name)").font(.subheadline.bold())
                            Spacer()
                            Text(cam.protocolType).font(.caption2).padding(.horizontal, 6).padding(.vertical, 2)
                                .background(Color.blue.opacity(0.2)).cornerRadius(4)
                        }
                        Text("\(cam.resolution ?? "1080P") · \(cam.fps ?? 25)fps · Ghi: \(cam.record_mode)")
                            .font(.caption2).foregroundColor(.gray)
                        HStack(spacing: 8) {
                            Button("Sửa") {
                                editingCam = cam
                                showAddSheet = true
                            }.buttonStyle(.bordered).font(.caption2)
                            Button("Reboot") {
                                Task { await api.rebootCamera(cameraId: cam.id) }
                            }.buttonStyle(.bordered).font(.caption2)
                            Spacer()
                            Button("Xóa", role: .destructive) {
                                Task { await api.deleteCamera(cameraId: cam.id) }
                            }.buttonStyle(.bordered).font(.caption2)
                        }
                    }
                    .padding(.vertical, 4)
                }
            }
        }
        .navigationTitle("Quản lý Camera")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button(action: { editingCam = nil; showAddSheet = true }) {
                    Image(systemName: "plus")
                }
            }
        }
        .sheet(isPresented: $showAddSheet) {
            CameraEditorSheet(cam: editingCam)
                .environmentObject(api)
        }
        .task { await api.fetchCameras() }
    }
}

struct CameraEditorSheet: View {
    @EnvironmentObject var api: NVRClient
    @Environment(\.dismiss) var dismiss
    let cam: NVRCamera?

    @State private var channel: Int = 1
    @State private var name: String = ""
    @State private var proto: String = "RTSP"
    @State private var ip: String = ""
    @State private var port: Int = 554
    @State private var username: String = "admin"
    @State private var password: String = ""
    @State private var rtspUrl: String = ""
    @State private var subRtspUrl: String = ""
    @State private var p2pUid: String = ""
    @State private var enabled: Bool = true
    @State private var ptzEnabled: Bool = false
    @State private var recordMode: String = "continuous"
    @State private var probing: Bool = false
    @State private var statusMsg: String = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("Thông tin cơ bản") {
                    Stepper("Kênh (Channel): \(channel)", value: $channel, in: 1...64)
                    TextField("Tên Camera", text: $name)
                    Picker("Giao thức", selection: $proto) {
                        Text("RTSP").tag("RTSP")
                        Text("ONVIF").tag("ONVIF")
                        Text("HTTP_MJPEG").tag("HTTP_MJPEG")
                        Text("HTTP_SNAPSHOT").tag("HTTP_SNAPSHOT")
                        Text("P2P").tag("P2P")
                    }
                    Toggle("Kích hoạt Camera", isOn: $enabled)
                    Toggle("Hỗ trợ PTZ", isOn: $ptzEnabled)
                }

                Section("Kết nối & Xác thực") {
                    TextField("Địa chỉ IP", text: $ip).textInputAutocapitalization(.never)
                    TextField("Port", value: $port, format: .number).keyboardType(.numberPad)
                    TextField("Tài khoản", text: $username).textInputAutocapitalization(.never)
                    SecureField(cam == nil ? "Mật khẩu" : "Mật khẩu (để trống nếu giữ nguyên)", text: $password)
                    Button(probing ? "Đang dò RTSP..." : "🔍 Dò & Lấy RTSP tự động") {
                        probing = true
                        Task {
                            if let url = await api.probeCamera(ip: ip, port: port, username: username, password: password, proto: proto) {
                                rtspUrl = url
                                statusMsg = "Đã tìm thấy luồng RTSP!"
                            } else {
                                statusMsg = "Không dò được luồng tự động"
                            }
                            probing = false
                        }
                    }
                    .disabled(ip.isEmpty || probing)
                }

                Section("Đường dẫn luồng") {
                    TextField("RTSP URL (Chính)", text: $rtspUrl).textInputAutocapitalization(.never)
                    TextField("Sub RTSP URL (Phụ)", text: $subRtspUrl).textInputAutocapitalization(.never)
                    TextField("P2P UID (nếu có)", text: $p2pUid).textInputAutocapitalization(.never)
                }

                if !statusMsg.isEmpty {
                    Section { Text(statusMsg).font(.caption).foregroundColor(.blue) }
                }
            }
            .navigationTitle(cam == nil ? "Thêm Camera" : "Sửa Camera")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Hủy") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Lưu") {
                        let payload: [String: Any] = [
                            "channel": channel,
                            "name": name.isEmpty ? "Camera CH\(channel)" : name,
                            "protocol": proto,
                            "ip": ip,
                            "port": port,
                            "username": username,
                            "password": password,
                            "rtsp_url": rtspUrl,
                            "sub_rtsp_url": subRtspUrl,
                            "p2p_uid": p2pUid,
                            "enabled": enabled ? 1 : 0,
                            "record_mode": recordMode,
                            "ptz_enabled": ptzEnabled ? 1 : 0,
                        ]
                        Task {
                            let ok = await api.saveCamera(id: cam?.id, payload: payload)
                            if ok { dismiss() } else { statusMsg = "Lỗi lưu camera (trùng kênh?)" }
                        }
                    }
                }
            }
            .onAppear {
                if let c = cam {
                    channel = c.channel; name = c.name; proto = c.protocolType
                    ip = c.ip ?? ""; port = c.port ?? 554; username = c.username ?? "admin"
                    rtspUrl = c.rtsp_url ?? ""; subRtspUrl = c.sub_rtsp_url ?? ""; p2pUid = c.p2p_uid ?? ""
                    enabled = c.enabled == 1; ptzEnabled = (c.ptz_enabled ?? 0) == 1; recordMode = c.record_mode
                } else {
                    channel = (api.cameras.map(\.channel).max() ?? 0) + 1
                }
            }
        }
    }
}

// MARK: - 2. Cấu hình Ghi hình chi tiết (Full Web Parity)
struct RecordConfigSettingsView: View {
    @EnvironmentObject var api: NVRClient
    @State private var camId: Int = 0
    @State private var mode: String = "continuous"
    @State private var resolution: String = "1920x1080"
    @State private var fps: Int = 25
    @State private var bitrate: Int = 2048
    @State private var segSec: Int = 300
    @State private var audio: Bool = true
    @State private var preSec: Int = 5
    @State private var postSec: Int = 10
    @State private var motionSens: Int = 60
    @State private var codec: String = "h265"
    @State private var crf: Int = 28
    @State private var preset: String = "veryfast"
    @State private var savedMsg: String = ""

    private func loadFromCamera(_ id: Int) {
        guard let c = api.cameras.first(where: { $0.id == id }) else { return }
        mode = c.record_mode
        resolution = c.resolution ?? "1920x1080"
        fps = c.fps ?? 25
        bitrate = c.bitrate_kbps ?? 2048
        segSec = c.segment_sec ?? 300
        audio = (c.record_audio ?? 1) == 1
        preSec = c.pre_record_sec ?? 5
        postSec = c.post_record_sec ?? 10
        motionSens = c.motion_sensitivity ?? 60
        codec = c.compress_codec ?? "copy"
        crf = c.compress_crf ?? 28
        preset = c.compress_preset ?? "veryfast"
    }

    var body: some View {
        Form {
            Section("Chọn Camera") {
                Picker("Camera", selection: $camId) {
                    ForEach(api.cameras) { c in Text("CH\(c.channel) · \(c.name)").tag(c.id) }
                }
                .onChange(of: camId) { newId in loadFromCamera(newId) }
            }

            Section("Chế độ & Thông số video") {
                Picker("Chế độ ghi", selection: $mode) {
                    Text("Liên tục (24/7)").tag("continuous")
                    Text("Chuyển động (Motion)").tag("motion")
                    Text("Theo lịch (Schedule)").tag("schedule")
                    Text("Thủ công (Manual)").tag("manual")
                    Text("Tắt ghi (Off)").tag("off")
                }
                Picker("Độ phân giải", selection: $resolution) {
                    Text("4K (3840x2160)").tag("3840x2160")
                    Text("2K (2560x1440)").tag("2560x1440")
                    Text("1080P (1920x1080)").tag("1920x1080")
                    Text("720P (1280x720)").tag("1280x720")
                }
                Stepper("FPS: \(fps)", value: $fps, in: 1...60)
                Stepper("Bitrate: \(bitrate) kbps", value: $bitrate, in: 256...16384, step: 256)
                Stepper("Thời lượng tệp: \(segSec) giây", value: $segSec, in: 30...3600, step: 30)
                Toggle("Ghi âm thanh (AAC)", isOn: $audio)
            }

            Section("Sự kiện & Độ nhạy") {
                Stepper("Pre-record: \(preSec) giây", value: $preSec, in: 0...30)
                Stepper("Post-record: \(postSec) giây", value: $postSec, in: 0...120, step: 5)
                Stepper("Độ nhạy chuyển động: \(motionSens)%", value: $motionSens, in: 1...100, step: 5)
            }

            Section("Chuẩn nén Video") {
                Picker("Codec", selection: $codec) {
                    Text("H.265 / HEVC (Tiết kiệm 50%)").tag("h265")
                    Text("H.264 / AVC (Chuẩn)").tag("h264")
                    Text("Copy gốc (Nhẹ CPU nhất)").tag("copy")
                }
                Picker("Mức nén CRF", selection: $crf) {
                    Text("18 - Rất nét").tag(18)
                    Text("23 - Cân bằng").tag(23)
                    Text("28 - Tiết kiệm").tag(28)
                    Text("32 - Siêu nén").tag(32)
                }
                Picker("Tốc độ nén (Preset)", selection: $preset) {
                    Text("Ultrafast").tag("ultrafast")
                    Text("Veryfast (Khuyên dùng)").tag("veryfast")
                    Text("Fast").tag("fast")
                    Text("Medium").tag("medium")
                }
            }

            Section {
                Button("💾 Lưu cấu hình & nén ghi hình") {
                    Task {
                        await api.saveRecordConfig(
                            cameraId: camId, mode: mode, resolution: resolution, fps: fps,
                            bitrate: bitrate, audio: audio, segSec: segSec, preSec: preSec,
                            postSec: postSec, motionSens: motionSens, codec: codec, crf: crf, preset: preset
                        )
                        savedMsg = "Đã lưu cấu hình ghi hình!"
                    }
                }
                if !savedMsg.isEmpty { Text("✓ \(savedMsg)").foregroundColor(.green).font(.caption) }
            }
        }
        .navigationTitle("Cấu hình Ghi hình")
        .onAppear {
            if camId == 0, let first = api.cameras.first {
                camId = first.id
                loadFromCamera(first.id)
            }
        }
    }
}

// MARK: - 3. AI SMD Plus (Full Web Parity)
struct AIConfigSettingsView: View {
    @EnvironmentObject var api: NVRClient
    @State private var camId: Int = 0
    @State private var aiOn: Bool = true
    @State private var person: Bool = true
    @State private var vehicle: Bool = true
    @State private var animal: Bool = false
    @State private var sens: Int = 60
    @State private var cooldown: Int = 15
    @State private var antiWind: Bool = true
    @State private var minArea: Double = 2.5
    @State private var minFrames: Int = 3
    @State private var previewDays: Int = 7
    @State private var zx1: Int = 10
    @State private var zy1: Int = 15
    @State private var zx2: Int = 90
    @State private var zy2: Int = 90
    @State private var schedPreset: String = "keep"
    @State private var savedMsg: String = ""

    private func loadFromCamera(_ id: Int) {
        guard let c = api.cameras.first(where: { $0.id == id }) else { return }
        aiOn = (c.ai_enabled ?? 1) == 1
        person = (c.ai_detect_person ?? 1) == 1
        vehicle = (c.ai_detect_vehicle ?? 1) == 1
        animal = (c.ai_detect_animal ?? 0) == 1
        sens = c.motion_sensitivity ?? 60
        cooldown = c.ai_cooldown_sec ?? 15
        antiWind = (c.ai_anti_wind ?? 1) == 1
        minArea = c.ai_min_area_pct ?? 2.5
        minFrames = c.ai_min_frames ?? 3
        previewDays = api.previewRetentionDays
        if let zStr = c.ai_zone_json, let data = zStr.data(using: .utf8),
           let dict = try? JSONSerialization.jsonObject(with: data) as? [String: Int] {
            zx1 = dict["x1"] ?? 10; zy1 = dict["y1"] ?? 15; zx2 = dict["x2"] ?? 90; zy2 = dict["y2"] ?? 90
        }
    }

    private func buildScheduleJson(_ preset: String) -> String? {
        if preset == "keep" { return nil }
        var sched: [String: [Int]] = [:]
        for d in 0..<7 {
            var hrs = Array(repeating: 0, count: 24)
            for h in 0..<24 {
                if preset == "all" { hrs[h] = 1 }
                else if preset == "night" { hrs[h] = (h >= 18 || h < 6) ? 1 : 0 }
                else if preset == "offhours" { hrs[h] = (d == 0 || d == 6 || h < 8 || h >= 17) ? 1 : 0 }
            }
            sched[String(d)] = hrs
        }
        if let data = try? JSONSerialization.data(withJSONObject: sched),
           let str = String(data: data, encoding: .utf8) {
            return str
        }
        return nil
    }

    var body: some View {
        Form {
            Section("Chọn Camera") {
                Picker("Camera", selection: $camId) {
                    ForEach(api.cameras) { c in Text("CH\(c.channel) · \(c.name)").tag(c.id) }
                }
                .onChange(of: camId) { newId in loadFromCamera(newId) }
            }

            Section("Đối tượng nhận diện") {
                Toggle("Bật AI SMD Plus", isOn: $aiOn)
                Toggle("Phát hiện Người (Person)", isOn: $person)
                Toggle("Phát hiện Xe cộ (Vehicle)", isOn: $vehicle)
                Toggle("Phát hiện Động vật / Khác", isOn: $animal)
            }

            Section("Chống báo giả (Gió / Lá cây / Côn trùng)") {
                Toggle("Lọc nhiễu Gió / Lá cây", isOn: $antiWind)
                Stepper("Độ nhạy: \(sens)%", value: $sens, in: 10...100, step: 5)
                Stepper("Giãn cách cảnh báo: \(cooldown)s", value: $cooldown, in: 5...300, step: 5)
                Stepper(String(format: "Kích thước tối thiểu: %.1f%%", minArea), value: $minArea, in: 0.5...30, step: 0.5)
                Stepper("Số khung hình liên tiếp: \(minFrames)", value: $minFrames, in: 1...10)
                Stepper("Lưu xem trước CĐ: \(previewDays) ngày", value: $previewDays, in: 1...90)
            }

            Section("Vùng giám sát xâm nhập (%)") {
                Stepper("Trái (X1): \(zx1)%", value: $zx1, in: 0...95, step: 5)
                Stepper("Trên (Y1): \(zy1)%", value: $zy1, in: 0...95, step: 5)
                Stepper("Phải (X2): \(zx2)%", value: $zx2, in: 5...100, step: 5)
                Stepper("Dưới (Y2): \(zy2)%", value: $zy2, in: 5...100, step: 5)
            }

            Section("Lịch kích hoạt AI") {
                Picker("Áp dụng nhanh lịch AI", selection: $schedPreset) {
                    Text("Giữ nguyên lịch hiện tại").tag("keep")
                    Text("24/7 (Cả ngày)").tag("all")
                    Text("Chỉ ban đêm (18h - 06h)").tag("night")
                    Text("Ngoài giờ hành chính").tag("offhours")
                    Text("Tắt hết").tag("none")
                }
            }

            Section {
                Button("💾 Lưu cấu hình & lịch AI") {
                    let zoneJson = "{\"x1\":\(zx1),\"y1\":\(zy1),\"x2\":\(zx2),\"y2\":\(zy2)}"
                    Task {
                        await api.saveAIConfig(
                            cameraId: camId, enabled: aiOn, person: person, vehicle: vehicle, animal: animal,
                            sensitivity: sens, cooldown: cooldown, antiWind: antiWind, minArea: minArea,
                            minFrames: minFrames, zoneJson: zoneJson, scheduleJson: buildScheduleJson(schedPreset),
                            previewDays: previewDays
                        )
                        savedMsg = "Đã lưu cấu hình AI SMD Plus!"
                    }
                }
                if !savedMsg.isEmpty { Text("✓ \(savedMsg)").foregroundColor(.green).font(.caption) }
            }
        }
        .navigationTitle("AI Phát hiện SMD Plus")
        .onAppear {
            if camId == 0, let first = api.cameras.first {
                camId = first.id
                loadFromCamera(first.id)
            }
        }
    }
}

// MARK: - 4. Lưu trữ & Ổ cứng (Disks & Storage Pools)
struct StorageSettingsView: View {
    @EnvironmentObject var api: NVRClient
    @State private var basePath: String = "/mnt"
    @State private var folderName: String = "nvr_recordings"
    @State private var maxUsage: Int = 90
    @State private var policy: String = "overwrite"
    @State private var msg: String = ""

    var body: some View {
        Form {
            Section("Ổ cứng Hệ thống (\(api.disks.count))") {
                ForEach(api.disks) { d in
                    VStack(alignment: .leading, spacing: 4) {
                        Text("\(d.device) (\(d.fstype))").font(.subheadline.bold())
                        Text("\(d.mountpoint) · \(d.used_human) / \(d.total_human) (\(String(format: "%.0f%%", d.percent)))")
                            .font(.caption2).foregroundColor(.gray)
                    }
                }
            }

            Section("Kho lưu trữ NVR (\(api.pools.count))") {
                ForEach(api.pools) { p in
                    HStack {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(p.name).font(.subheadline.bold())
                            Text(p.path).font(.caption2).foregroundColor(.gray)
                            Text("Giới hạn: \(p.max_usage_percent)% · \(p.overwrite_policy)")
                                .font(.caption2).foregroundColor(.blue)
                        }
                        Spacer()
                        Button("Xóa", role: .destructive) {
                            Task { await api.deleteStoragePool(poolId: p.id) }
                        }.buttonStyle(.bordered).font(.caption2)
                    }
                }
            }

            Section("Tạo thư mục lưu trữ mới") {
                TextField("Thư mục gốc (vd: /mnt hoặc D:\\)", text: $basePath).textInputAutocapitalization(.never)
                TextField("Tên thư mục mới", text: $folderName).textInputAutocapitalization(.never)
                Stepper("Giới hạn dung lượng: \(maxUsage)%", value: $maxUsage, in: 50...98, step: 2)
                Picker("Khi đầy ổ", selection: $policy) {
                    Text("Ghi đè video cũ nhất").tag("overwrite")
                    Text("Dừng ghi hình").tag("stop")
                }
                Button("📂 Tạo thư mục & Thêm Pool") {
                    Task {
                        let ok = await api.createStoragePoolDir(basePath: basePath, folderName: folderName, maxUsage: maxUsage, overwritePolicy: policy)
                        msg = ok ? "Đã tạo thư mục lưu trữ!" : "Lỗi tạo thư mục (kiểm tra đường dẫn)"
                    }
                }
                if !msg.isEmpty { Text(msg).font(.caption).foregroundColor(.blue) }
            }
        }
        .navigationTitle("Lưu trữ & Ổ cứng")
        .task { await api.fetchSystemAndDisks() }
    }
}

// MARK: - 5. Truyền dẫn P2P (WebRTC / Cloud SN)
struct P2PSettingsView: View {
    @EnvironmentObject var api: NVRClient
    @State private var enabled: Bool = true
    @State private var accessCode: String = ""
    @State private var stun: String = "stun:stun.l.google.com:19302"
    @State private var turn: String = ""
    @State private var savedMsg: String = ""

    var body: some View {
        Form {
            Section("Cấu hình P2P Server") {
                Toggle("Bật truyền dẫn P2P", isOn: $enabled)
                HStack {
                    Text("Số Serial (SN)")
                    Spacer()
                    Text(api.p2pConfig?.device_sn ?? "—").font(.caption.monospaced()).foregroundColor(.blue)
                }
                TextField("Mã xác thực (Access Code)", text: $accessCode).textInputAutocapitalization(.never)
                TextField("STUN Server", text: $stun).textInputAutocapitalization(.never)
                TextField("TURN Server (tùy chọn)", text: $turn).textInputAutocapitalization(.never)
                HStack {
                    Text("Thiết bị đang kết nối")
                    Spacer()
                    Text("\(api.p2pConfig?.connected_peers ?? 0)").foregroundColor(.green)
                }
            }

            Section {
                Button("💾 Lưu cấu hình P2P") {
                    Task {
                        await api.saveP2PConfig(enabled: enabled, accessCode: accessCode, stun: stun, turn: turn)
                        savedMsg = "Đã lưu cấu hình P2P!"
                    }
                }
                if !savedMsg.isEmpty { Text("✓ \(savedMsg)").foregroundColor(.green).font(.caption) }
            }
        }
        .navigationTitle("Truyền dẫn P2P")
        .task {
            await api.fetchP2PConfig()
            if let cfg = api.p2pConfig {
                enabled = cfg.enabled
                accessCode = cfg.access_code
                stun = cfg.stun_server
                turn = cfg.turn_server
            }
        }
    }
}

// MARK: - 6. Lịch ghi hình 24/7
struct ScheduleSettingsView: View {
    @EnvironmentObject var api: NVRClient
    @State private var camId: Int = 0
    @State private var days: [String: [String]] = [:]
    @State private var selectedDay: String = "1"
    @State private var savedMsg: String = ""

    private let dayNames = [("0", "Chủ Nhật"), ("1", "Thứ 2"), ("2", "Thứ 3"), ("3", "Thứ 4"), ("4", "Thứ 5"), ("5", "Thứ 6"), ("6", "Thứ 7")]

    private func cycleMode(_ m: String) -> String {
        switch m {
        case "continuous": return "motion"
        case "motion": return "off"
        default: return "continuous"
        }
    }

    private func colorFor(_ m: String) -> Color {
        switch m {
        case "continuous": return .green
        case "motion": return .orange
        default: return Color(white: 0.2)
        }
    }

    var body: some View {
        Form {
            Section("Chọn Camera & Ngày") {
                Picker("Camera", selection: $camId) {
                    ForEach(api.cameras) { c in Text("CH\(c.channel) · \(c.name)").tag(c.id) }
                }
                .onChange(of: camId) { newId in
                    Task { days = await api.fetchSchedule(cameraId: newId) }
                }

                Picker("Ngày trong tuần", selection: $selectedDay) {
                    ForEach(dayNames, id: \.0) { item in Text(item.1).tag(item.0) }
                }
            }

            Section("Áp dụng nhanh cả tuần") {
                HStack {
                    Button("24/7 Liên tục") {
                        for d in 0..<7 { days[String(d)] = Array(repeating: "continuous", count: 24) }
                    }.buttonStyle(.bordered).tint(.green).font(.caption)
                    Button("Chuyển động") {
                        for d in 0..<7 { days[String(d)] = Array(repeating: "motion", count: 24) }
                    }.buttonStyle(.bordered).tint(.orange).font(.caption)
                    Button("Tắt hết") {
                        for d in 0..<7 { days[String(d)] = Array(repeating: "off", count: 24) }
                    }.buttonStyle(.bordered).tint(.gray).font(.caption)
                }
            }

            Section("Khung giờ 00h - 23h (Nhấn để đổi: Xanh=Liên tục, Cam=CĐ, Xám=Tắt)") {
                let hours = days[selectedDay] ?? Array(repeating: "continuous", count: 24)
                LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 6), count: 6), spacing: 6) {
                    ForEach(0..<24, id: \.self) { h in
                        let mode = h < hours.count ? hours[h] : "continuous"
                        Button(action: {
                            var arr = hours
                            while arr.count < 24 { arr.append("continuous") }
                            arr[h] = cycleMode(arr[h])
                            days[selectedDay] = arr
                        }) {
                            Text(String(format: "%02dh", h))
                                .font(.caption2.bold())
                                .frame(maxWidth: .infinity).padding(.vertical, 8)
                                .background(colorFor(mode))
                                .foregroundColor(.white).cornerRadius(6)
                        }
                        .buttonStyle(.plain)
                    }
                }
                .padding(.vertical, 4)
            }

            Section {
                Button("💾 Lưu lịch ghi hình") {
                    Task {
                        await api.saveSchedule(cameraId: camId, days: days)
                        savedMsg = "Đã lưu lịch ghi hình!"
                    }
                }
                if !savedMsg.isEmpty { Text("✓ \(savedMsg)").foregroundColor(.green).font(.caption) }
            }
        }
        .navigationTitle("Lịch ghi hình 24/7")
        .task {
            if camId == 0, let first = api.cameras.first {
                camId = first.id
                days = await api.fetchSchedule(cameraId: first.id)
            }
        }
    }
}

// MARK: - 7. Hệ thống, Mạng & Tài khoản RBAC (Full Web Parity)
struct SystemAndUsersSettingsView: View {
    @EnvironmentObject var api: NVRClient
    @State private var deviceName: String = ""
    @State private var segDur: Int = 300
    @State private var retentionDays: Int = 30
    @State private var liveQuality: String = "hd"
    @State private var ffmpegPath: String = ""
    @State private var savedMsg: String = ""
    @State private var showAddUser: Bool = false

    var body: some View {
        Form {
            if let s = api.sysInfo {
                Section("Thông số Hệ thống") {
                    Text("OS: \(s.os)")
                    Text(String(format: "CPU: %.1f%% · RAM: %.1f%%", s.cpu_percent, s.ram_percent))
                    Text("Camera: \(s.camera_count) · Bản ghi: \(s.recording_count)")
                    Text("FFmpeg: \(s.ffmpeg_available ? "✓ Sẵn sàng" : "⚠ Chưa cài")")
                }
            }

            Section("Cài đặt chung & Chất lượng Live") {
                TextField("Tên đầu ghi (Device Name)", text: $deviceName)
                Stepper("Thời lượng tệp ghi: \(segDur)s", value: $segDur, in: 30...3600, step: 30)
                Stepper("Lưu giữ tối đa: \(retentionDays) ngày", value: $retentionDays, in: 1...365)
                Picker("Chất lượng xem trực tiếp", selection: $liveQuality) {
                    Text("SD (800px - Nhẹ mạng)").tag("sd")
                    Text("HD (1280px - Sắc nét)").tag("hd")
                    Text("Full HD (1920px - Siêu nét)").tag("fhd")
                }
                Button("💾 Lưu cài đặt hệ thống") {
                    Task {
                        await api.saveSystemSettings(deviceName: deviceName, segDur: segDur, retentionDays: retentionDays, liveQuality: liveQuality)
                        savedMsg = "Đã lưu cài đặt hệ thống!"
                    }
                }
                if !savedMsg.isEmpty { Text("✓ \(savedMsg)").foregroundColor(.green).font(.caption) }
            }

            Section("FFmpeg Engine") {
                TextField("Đường dẫn FFmpeg (để trống = tự dò)", text: $ffmpegPath).textInputAutocapitalization(.never)
                Button("🔍 Dò tự động FFmpeg") {
                    Task { await api.detectFfmpeg(customPath: ffmpegPath) }
                }
            }

            if let ifaces = api.sysInfo?.network_interfaces, !ifaces.isEmpty {
                Section("Giao diện mạng") {
                    ForEach(ifaces) { n in
                        HStack {
                            Text(n.interface).font(.caption.bold())
                            Spacer()
                            Text(n.ip).font(.caption.monospaced()).foregroundColor(.blue)
                        }
                    }
                }
            }

            Section("Tài khoản & Phân quyền RBAC (\(api.users.count))") {
                ForEach(api.users) { u in
                    NavigationLink(destination: UserPermissionEditorView(user: u)) {
                        HStack {
                            VStack(alignment: .leading) {
                                Text(u.username).font(.subheadline.bold())
                                Text("\(u.role.uppercased()) · \(u.full_name)").font(.caption2).foregroundColor(.gray)
                            }
                            Spacer()
                            Text("\(u.permissions?.count ?? 0) quyền").font(.caption2).foregroundColor(.blue)
                        }
                    }
                }
            }
        }
        .navigationTitle("Hệ thống & Tài khoản")
        .toolbar {
            ToolbarItem(placement: .topBarTrailing) {
                Button(action: { showAddUser = true }) { Image(systemName: "person.badge.plus") }
            }
        }
        .sheet(isPresented: $showAddUser) {
            AddUserSheet().environmentObject(api)
        }
        .task {
            await api.fetchSystemAndDisks()
            await api.fetchRbacMatrix()
            if let st = api.sysInfo?.settings {
                deviceName = st["device_name"] ?? "NVR-PRO-16CH"
                segDur = Int(st["segment_duration_sec"] ?? "300") ?? 300
                retentionDays = Int(st["retention_days"] ?? "30") ?? 30
                liveQuality = st["live_quality"] ?? "hd"
            }
            ffmpegPath = api.sysInfo?.ffmpeg_path ?? ""
        }
    }
}

struct UserPermissionEditorView: View {
    @EnvironmentObject var api: NVRClient
    @Environment(\.dismiss) var dismiss
    let user: NVRUser
    @State private var role: String = "operator"
    @State private var selectedPerms: Set<String> = []

    var body: some View {
        Form {
            Section("Vai trò") {
                Picker("Role", selection: $role) {
                    Text("Admin (Toàn quyền)").tag("admin")
                    Text("Operator").tag("operator")
                    Text("Viewer").tag("viewer")
                }
            }
            Section("Ma trận Phân quyền") {
                ForEach(api.permissionDefs) { p in
                    Toggle(p.label, isOn: Binding(
                        get: { role == "admin" || selectedPerms.contains(p.key) },
                        set: { on in
                            if on { selectedPerms.insert(p.key) } else { selectedPerms.remove(p.key) }
                        }
                    ))
                    .disabled(role == "admin")
                }
            }
            Section {
                Button("💾 Lưu phân quyền") {
                    Task {
                        await api.updateUserPermissions(userId: user.id, role: role, permissions: Array(selectedPerms))
                        dismiss()
                    }
                }
                if user.username != api.username {
                    Button("Xóa tài khoản", role: .destructive) {
                        Task { await api.deleteUser(userId: user.id); dismiss() }
                    }
                }
            }
        }
        .navigationTitle("Quyền: \(user.username)")
        .onAppear {
            role = user.role
            selectedPerms = Set(user.permissions ?? [])
        }
    }
}

struct AddUserSheet: View {
    @EnvironmentObject var api: NVRClient
    @Environment(\.dismiss) var dismiss
    @State private var username: String = ""
    @State private var password: String = ""
    @State private var fullName: String = ""
    @State private var role: String = "operator"
    @State private var err: String = ""

    var body: some View {
        NavigationStack {
            Form {
                TextField("Tên đăng nhập (tối thiểu 3 ký tự)", text: $username).textInputAutocapitalization(.never)
                SecureField("Mật khẩu (tối thiểu 6 ký tự)", text: $password)
                TextField("Họ tên", text: $fullName)
                Picker("Vai trò", selection: $role) {
                    Text("Admin").tag("admin")
                    Text("Operator").tag("operator")
                    Text("Viewer").tag("viewer")
                }
                if !err.isEmpty { Text(err).foregroundColor(.red).font(.caption) }
            }
            .navigationTitle("Thêm tài khoản")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("Hủy") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("Tạo") {
                        Task {
                            let ok = await api.createUser(username: username, password: password, role: role, fullName: fullName)
                            if ok { dismiss() } else { err = "Không thể tạo tài khoản (kiểm tra độ dài hoặc trùng tên)" }
                        }
                    }
                }
            }
        }
    }
}
