import SwiftUI

// MARK: - Login View (Face ID + P2P SN)
struct LoginView: View {
    @EnvironmentObject var api: NVRClient
    @State private var user: String = "admin"
    @State private var pass: String = ""
    @State private var showPass: Bool = false
    @State private var loading: Bool = false

    private var bioName: String { BiometricAuth.biometricType() }

    var body: some View {
        ZStack {
            LinearGradient(
                colors: [Color(red: 0.06, green: 0.09, blue: 0.15), Color(red: 0.03, green: 0.04, blue: 0.07)],
                startPoint: .top, endPoint: .bottom
            ).ignoresSafeArea()

            ScrollView {
                VStack(spacing: 18) {
                    Spacer(minLength: 26)
                    HStack(spacing: 10) {
                        Image(systemName: "video.badge.checkmark")
                            .font(.system(size: 32)).foregroundColor(.blue)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("NVR PRO").font(.title2.bold()).foregroundColor(.white)
                            Text("Native iOS · Custom H.265/H.264 Player").font(.caption2).foregroundColor(.gray)
                        }
                    }

                    if api.hasSavedSession && api.faceIDEnabled && !bioName.isEmpty {
                        Button(action: { Task { await api.unlockWithFaceID() } }) {
                            HStack(spacing: 10) {
                                Image(systemName: bioName == "Face ID" ? "faceid" : "touchid").font(.title2)
                                Text("Mở khóa nhanh bằng \(bioName)").font(.headline)
                            }
                            .frame(maxWidth: .infinity).padding(14)
                            .background(Color.green.opacity(0.18))
                            .overlay(RoundedRectangle(cornerRadius: 12).stroke(Color.green, lineWidth: 1))
                            .foregroundColor(.green).cornerRadius(12)
                        }
                    }

                    VStack(alignment: .leading, spacing: 12) {
                        Toggle("Kết nối qua P2P (SN / WebRTC)", isOn: $api.useP2P)
                            .tint(.blue).font(.subheadline.bold())

                        Text("Máy chủ NVR / Signaling").font(.caption).foregroundColor(.gray)
                        TextField("http://192.168.1.100:8000", text: $api.serverURL)
                            .textInputAutocapitalization(.never).autocorrectionDisabled()
                            .padding(11).background(Color(white: 0.12)).cornerRadius(8)

                        if api.useP2P {
                            Text("Số Serial NVR (P2P SN)").font(.caption).foregroundColor(.gray)
                            TextField("NVR-PY-XXXXXXXX", text: $api.p2pSN)
                                .textInputAutocapitalization(.characters).autocorrectionDisabled()
                                .padding(11).background(Color(white: 0.12)).cornerRadius(8)
                        }

                        Text("Tài khoản").font(.caption).foregroundColor(.gray)
                        TextField("admin", text: $user)
                            .textInputAutocapitalization(.never).autocorrectionDisabled()
                            .padding(11).background(Color(white: 0.12)).cornerRadius(8)

                        Text("Mật khẩu").font(.caption).foregroundColor(.gray)
                        HStack {
                            if showPass { TextField("Nhập mật khẩu", text: $pass) }
                            else { SecureField("Nhập mật khẩu", text: $pass) }
                            Button(action: { showPass.toggle() }) {
                                Image(systemName: showPass ? "eye.slash.fill" : "eye.fill").foregroundColor(.gray)
                            }
                        }
                        .padding(11).background(Color(white: 0.12)).cornerRadius(8)
                    }
                    .padding(16).background(Color(white: 0.08)).cornerRadius(14)

                    if !api.errorMessage.isEmpty {
                        Text(api.errorMessage).foregroundColor(.red).font(.caption)
                    }

                    Button(action: {
                        loading = true
                        Task { await api.login(user: user, pass: pass); loading = false }
                    }) {
                        Text(loading ? "Đang kết nối..." : "Đăng nhập NVR")
                            .bold().frame(maxWidth: .infinity).padding(14)
                            .background(Color.blue).foregroundColor(.white).cornerRadius(10)
                    }
                    .disabled(loading)
                }
                .padding(20)
            }
        }
        .task {
            if api.hasSavedSession && api.faceIDEnabled && !bioName.isEmpty {
                await api.unlockWithFaceID()
            }
        }
    }
}

// MARK: - Main Navigation with Custom Spaced Bottom Dock (Auto-hides in Landscape Live)
enum NVRTab: Int, CaseIterable {
    case live, playback, preview, events, settings

    var title: String {
        switch self {
        case .live: return "Trực tiếp"
        case .playback: return "Xem lại"
        case .preview: return "AI CĐ"
        case .events: return "Sự kiện"
        case .settings: return "Cài đặt"
        }
    }

    var icon: String {
        switch self {
        case .live: return "video.fill"
        case .playback: return "play.rectangle.fill"
        case .preview: return "figure.walk.motion"
        case .events: return "bell.badge.fill"
        case .settings: return "gearshape.fill"
        }
    }
}

struct MainTabView: View {
    @EnvironmentObject var api: NVRClient
    @State private var tab: NVRTab = .live

    var body: some View {
        GeometryReader { geo in
            let isLandscape = geo.size.width > geo.size.height
            let hideDock = isLandscape && tab == .live

            VStack(spacing: 0) {
                Group {
                    switch tab {
                    case .live: LiveViewScreen(isLandscape: isLandscape)
                    case .playback: PlaybackScreen()
                    case .preview: MotionPreviewScreen()
                    case .events: EventsScreen()
                    case .settings: SettingsScreen()
                    }
                }
                .frame(maxWidth: .infinity, maxHeight: .infinity)

                if !hideDock {
                    // Spaced, comfortable bottom dock bar (no cramped buttons!)
                    HStack(spacing: 10) {
                        ForEach(NVRTab.allCases, id: \.self) { item in
                            let active = (tab == item)
                            Button(action: { tab = item }) {
                                VStack(spacing: 4) {
                                    Image(systemName: item.icon)
                                        .font(.system(size: 18, weight: active ? .bold : .regular))
                                    Text(item.title)
                                        .font(.system(size: 10, weight: active ? .semibold : .regular))
                                        .lineLimit(1)
                                }
                                .frame(maxWidth: .infinity)
                                .padding(.vertical, 8)
                                .background(active ? Color.blue.opacity(0.22) : Color.clear)
                                .foregroundColor(active ? .blue : .gray)
                                .cornerRadius(10)
                            }
                            .buttonStyle(.plain)
                        }
                    }
                    .padding(.horizontal, 10)
                    .padding(.top, 6)
                    .padding(.bottom, 6)
                    .background(Color(red: 0.08, green: 0.1, blue: 0.14))
                    .overlay(Divider().background(Color.gray.opacity(0.3)), alignment: .top)
                }
            }
            .background(Color(red: 0.04, green: 0.05, blue: 0.08).ignoresSafeArea())
            .overlay(alignment: .top) {
                if let ev = api.activeBannerEvent {
                    HStack(spacing: 10) {
                        Image(systemName: "figure.walk.motion")
                            .font(.title2)
                            .foregroundColor(.yellow)
                        VStack(alignment: .leading, spacing: 2) {
                            Text("🚨 \(ev.camera_name ?? "Camera") · \(String(ev.timestamp.suffix(8)))")
                                .font(.caption.bold()).foregroundColor(.white)
                            Text(ev.message)
                                .font(.caption2).foregroundColor(.white.opacity(0.9)).lineLimit(2)
                        }
                        Spacer()
                        Button(action: { withAnimation { api.activeBannerEvent = nil } }) {
                            Image(systemName: "xmark.circle.fill").foregroundColor(.white.opacity(0.7))
                        }
                    }
                    .padding(12)
                    .background(Color.red.opacity(0.92))
                    .cornerRadius(14)
                    .shadow(radius: 10)
                    .padding(.horizontal, 12)
                    .padding(.top, 8)
                    .transition(.move(edge: .top).combined(with: .opacity))
                    .onTapGesture {
                        withAnimation { api.activeBannerEvent = nil }
                        tab = .preview
                    }
                }
            }
        }
        .task {
            await api.fetchCameras()
            api.startMotionMonitor()
        }
    }
}

// MARK: - 1. Portrait & Landscape Native Live View
struct LiveViewScreen: View {
    @EnvironmentObject var api: NVRClient
    let isLandscape: Bool
    @State private var selectedCam: NVRCamera?
    @State private var columnsCount: Int = 2
    @State private var fillMode: Bool = false
    @State private var reloadToken: Int = 0
    @State private var showLandscapeHUD: Bool = true
    @State private var showOverlayBadges: Bool = true
    @State private var badgeHideTask: Task<Void, Never>?

    private func pingOverlayBadges() {
        badgeHideTask?.cancel()
        withAnimation(.easeIn(duration: 0.15)) { showOverlayBadges = true }
        badgeHideTask = Task {
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            if !Task.isCancelled {
                await MainActor.run {
                    withAnimation(.easeOut(duration: 0.35)) { showOverlayBadges = false }
                }
            }
        }
    }

    var body: some View {
        let activeCams = api.cameras.filter { $0.enabled == 1 }
        // In 1x1 mode, show ALL active cameras stacked vertically so user can scroll through every camera!
        let displayCams = activeCams

        if isLandscape {
            // Full-screen immersive Landscape mode
            ZStack {
                Color.black.ignoresSafeArea()
                if displayCams.isEmpty {
                    Text("Chưa có camera nào").foregroundColor(.gray)
                } else {
                    let cols = Array(repeating: GridItem(.flexible(), spacing: 3), count: columnsCount)
                    LazyVGrid(columns: cols, spacing: 3) {
                        ForEach(displayCams) { cam in
                            liveCell(cam: cam, height: columnsCount == 1 ? UIScreen.main.bounds.height : UIScreen.main.bounds.height / 2 - 4)
                        }
                    }
                    .onTapGesture { withAnimation { showLandscapeHUD.toggle() } }
                }

                if showLandscapeHUD {
                    VStack {
                        HStack(spacing: 10) {
                            Text("NVR LIVE (NGANG)").font(.caption.bold()).foregroundColor(.white)
                                .padding(.horizontal, 8).padding(.vertical, 4).background(Color.black.opacity(0.7)).cornerRadius(6)
                            Spacer()
                            Button(columnsCount == 1 ? "2x2" : "1x1") { columnsCount = (columnsCount == 1 ? 2 : 1) }
                                .buttonStyle(.borderedProminent).font(.caption)
                            Button(fillMode ? "Vừa khung" : "Phủ kín") { fillMode.toggle() }
                                .buttonStyle(.bordered).font(.caption)
                            Button(action: { reloadToken += 1 }) { Image(systemName: "arrow.clockwise") }
                                .buttonStyle(.bordered).font(.caption)
                        }
                        .padding(.horizontal, 16).padding(.top, 10)
                        Spacer()
                    }
                }
            }
        } else {
            // Portrait mode
            NavigationStack {
                VStack(spacing: 10) {
                    if activeCams.isEmpty {
                        VStack(spacing: 10) {
                            Image(systemName: "video.slash").font(.largeTitle).foregroundColor(.gray)
                            Text("Chưa có camera nào").foregroundColor(.gray)
                        }.frame(maxHeight: .infinity)
                    } else {
                        let cols = Array(repeating: GridItem(.flexible(), spacing: 6), count: columnsCount)
                        ScrollView {
                            LazyVGrid(columns: cols, spacing: 6) {
                                ForEach(displayCams) { cam in
                                    liveCell(cam: cam, height: columnsCount == 1 ? 260 : 145)
                                }
                            }
                            .padding(.horizontal, 8)
                        }

                        if let cam = selectedCam ?? activeCams.first {
                            VStack(spacing: 10) {
                                HStack(spacing: 14) {
                                    Button(action: { Task { await api.sendPTZ(cameraId: cam.id, action: "left") } }) { Image(systemName: "arrow.left") }
                                    Button(action: { Task { await api.sendPTZ(cameraId: cam.id, action: "up") } }) { Image(systemName: "arrow.up") }
                                    Button(action: { Task { await api.sendPTZ(cameraId: cam.id, action: "home") } }) { Image(systemName: "house.fill") }
                                    Button(action: { Task { await api.sendPTZ(cameraId: cam.id, action: "down") } }) { Image(systemName: "arrow.down") }
                                    Button(action: { Task { await api.sendPTZ(cameraId: cam.id, action: "right") } }) { Image(systemName: "arrow.right") }
                                }
                                .buttonStyle(.bordered)

                                HStack(spacing: 10) {
                                    Button(action: { Task { await api.toggleManualRecord(cameraId: cam.id) } }) {
                                        Label(cam.is_recording == 1 ? "Dừng ghi" : "Ghi hình", systemImage: cam.is_recording == 1 ? "stop.circle.fill" : "record.circle")
                                    }
                                    .tint(cam.is_recording == 1 ? .red : .blue)
                                    Button(action: { Task { await api.takeSnapshot(cameraId: cam.id) } }) {
                                        Label("Chụp ảnh", systemImage: "camera.fill")
                                    }
                                    Button(action: { fillMode.toggle() }) {
                                        Image(systemName: fillMode ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")
                                    }
                                }
                                .buttonStyle(.borderedProminent).font(.caption)
                            }
                            .padding(10).background(Color(white: 0.09)).cornerRadius(12).padding(.horizontal, 8)
                        }
                    }
                }
                .navigationTitle("Trực tiếp (Xoay ngang để xem lớn)")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .topBarLeading) {
                        Button(action: { reloadToken += 1; Task { await api.fetchCameras() } }) {
                            Image(systemName: "arrow.clockwise")
                        }
                    }
                    ToolbarItem(placement: .topBarTrailing) {
                        Button(columnsCount == 1 ? "2x2" : "1x1") {
                            columnsCount = (columnsCount == 1 ? 2 : 1)
                        }
                    }
                }
            }
        }
    }

    @ViewBuilder
    private func liveCell(cam: NVRCamera, height: CGFloat) -> some View {
        ZStack(alignment: .topLeading) {
            NativeMJPEGView(url: api.liveStreamURL(cameraId: cam.id), reloadToken: reloadToken, fillMode: fillMode)
                .frame(height: height)
                .cornerRadius(isLandscape ? 2 : 8)
                .overlay(
                    RoundedRectangle(cornerRadius: isLandscape ? 2 : 8)
                        .stroke(selectedCam?.id == cam.id ? Color.blue : Color.gray.opacity(0.25), lineWidth: 2)
                )

            if showOverlayBadges {
                HStack(spacing: 4) {
                    Text("CH\(cam.channel) · \(cam.name)")
                        .font(.caption2.bold()).lineLimit(1)
                        .padding(.horizontal, 6).padding(.vertical, 3)
                        .background(Color.black.opacity(0.7)).cornerRadius(5)
                    if cam.is_recording == 1 {
                        Text("● REC")
                            .font(.caption2.bold())
                            .padding(.horizontal, 5).padding(.vertical, 3)
                            .background(Color.red.opacity(0.85)).cornerRadius(5)
                    }
                }
                .padding(6)
                .transition(.opacity)
            }
        }
        .onAppear { pingOverlayBadges() }
        .onTapGesture {
            selectedCam = cam
            pingOverlayBadges()
        }
        .onTapGesture(count: 2) {
            selectedCam = cam
            columnsCount = (columnsCount == 1 ? 2 : 1)
            pingOverlayBadges()
        }
    }
}

// MARK: - 2. Custom Hardware H.265/H.264 Playback + Visual Calendar (Green Video / Red Motion)
struct PlaybackScreen: View {
    @EnvironmentObject var api: NVRClient
    @State private var selectedCamId: Int = 0
    @State private var selectedDateStr: String = ""
    @State private var activeRec: NVRRecording?
    @State private var showCalendar: Bool = false
    @State private var calYear: Int = Calendar.current.component(.year, from: Date())
    @State private var calMonth: Int = Calendar.current.component(.month, from: Date())

    private var monthStr: String { String(format: "%04d-%02d", calYear, calMonth) }

    private static func todayIso() -> String {
        let f = DateFormatter()
        f.dateFormat = "yyyy-MM-dd"
        return f.string(from: Date())
    }

    private func daysInMonthGrid() -> [Int] {
        var comps = DateComponents(year: calYear, month: calMonth, day: 1)
        let cal = Calendar.current
        guard let first = cal.date(from: comps),
              let range = cal.range(of: .day, in: .month, for: first) else { return [] }
        let weekday = (cal.component(.weekday, from: first) + 5) % 7 // Mon=0..Sun=6
        return Array(repeating: 0, count: weekday) + Array(range)
    }

    var body: some View {
        NavigationStack {
            VStack(spacing: 10) {
                CustomHardwareVideoPlayer(url: activeRec.flatMap { api.recordingHardwareURL(recId: $0.id) })
                    .frame(height: 235)
                    .cornerRadius(12)
                    .padding(.horizontal, 10)

                // Sleek Filter Bar
                HStack(spacing: 8) {
                    Picker("Camera", selection: $selectedCamId) {
                        ForEach(api.cameras) { cam in
                            Text("CH\(cam.channel) · \(cam.name)").tag(cam.id)
                        }
                    }
                    .pickerStyle(.menu)
                    .padding(.horizontal, 8).padding(.vertical, 6)
                    .background(Color(white: 0.12)).cornerRadius(8)
                    .onChange(of: selectedCamId) { newId in
                        Task {
                            await api.fetchCalendar(cameraId: newId, month: monthStr)
                            await api.fetchRecordings(cameraId: newId, date: selectedDateStr)
                        }
                    }

                    Spacer()

                    Button(action: {
                        withAnimation(.easeInOut(duration: 0.2)) { showCalendar.toggle() }
                        if showCalendar {
                            Task { await api.fetchCalendar(cameraId: selectedCamId, month: monthStr) }
                        }
                    }) {
                        HStack(spacing: 5) {
                            Image(systemName: "calendar")
                            Text(selectedDateStr.isEmpty ? Self.todayIso() : selectedDateStr)
                                .font(.caption.monospacedDigit().bold())
                        }
                        .padding(.horizontal, 10).padding(.vertical, 8)
                        .background(Color.blue.opacity(0.2))
                        .overlay(RoundedRectangle(cornerRadius: 8).stroke(Color.blue, lineWidth: 1))
                        .cornerRadius(8)
                    }
                }
                .padding(.horizontal, 12)

                // Custom Month Calendar with Green (Video) & Red (Motion/AI) dots
                if showCalendar {
                    VStack(spacing: 8) {
                        HStack {
                            Button(action: { shiftMonth(-1) }) { Image(systemName: "chevron.left").padding(6) }
                            Spacer()
                            Text("Tháng \(calMonth) / \(calYear)").font(.subheadline.bold())
                            Spacer()
                            Button(action: { shiftMonth(1) }) { Image(systemName: "chevron.right").padding(6) }
                        }

                        let dows = ["T2", "T3", "T4", "T5", "T6", "T7", "CN"]
                        LazyVGrid(columns: Array(repeating: GridItem(.flexible(), spacing: 4), count: 7), spacing: 5) {
                            ForEach(dows, id: \.self) { d in
                                Text(d).font(.caption2).foregroundColor(.gray)
                            }
                            ForEach(Array(daysInMonthGrid().enumerated()), id: \.offset) { _, day in
                                if day == 0 {
                                    Color.clear.frame(height: 34)
                                } else {
                                    let iso = String(format: "%04d-%02d-%02d", calYear, calMonth, day)
                                    let hasVid = api.videoDays.contains(iso)
                                    let hasMot = api.motionDays.contains(iso)
                                    let isSel = (iso == selectedDateStr)
                                    Button(action: {
                                        selectedDateStr = iso
                                        withAnimation { showCalendar = false }
                                        Task { await api.fetchRecordings(cameraId: selectedCamId, date: iso) }
                                    }) {
                                        VStack(spacing: 2) {
                                            Text("\(day)").font(.caption.bold())
                                                .foregroundColor(isSel ? .white : .primary)
                                            HStack(spacing: 3) {
                                                if hasVid { Circle().fill(Color.green).frame(width: 5, height: 5) }
                                                if hasMot { Circle().fill(Color.red).frame(width: 5, height: 5) }
                                            }
                                            .frame(height: 6)
                                        }
                                        .frame(maxWidth: .infinity).frame(height: 34)
                                        .background(isSel ? Color.blue : Color(white: 0.14))
                                        .cornerRadius(6)
                                    }
                                    .buttonStyle(.plain)
                                }
                            }
                        }

                        HStack(spacing: 14) {
                            HStack(spacing: 4) { Circle().fill(Color.green).frame(width: 6, height: 6); Text("Có video").font(.caption2).foregroundColor(.gray) }
                            HStack(spacing: 4) { Circle().fill(Color.red).frame(width: 6, height: 6); Text("Có chuyển động/AI").font(.caption2).foregroundColor(.gray) }
                        }
                    }
                    .padding(12)
                    .background(Color(white: 0.09))
                    .cornerRadius(12)
                    .padding(.horizontal, 12)
                }

                // Recordings List
                if api.recordings.isEmpty {
                    VStack(spacing: 6) {
                        Image(systemName: "film").font(.title2).foregroundColor(.gray)
                        Text("Không có bản ghi ngày \(selectedDateStr)").font(.caption).foregroundColor(.gray)
                    }
                    .frame(maxHeight: .infinity)
                } else {
                    List(api.recordings) { rec in
                        Button(action: { activeRec = rec }) {
                            HStack(spacing: 10) {
                                Circle()
                                    .fill(rec.record_type == "motion" ? Color.orange : Color.blue)
                                    .frame(width: 8, height: 8)
                                VStack(alignment: .leading, spacing: 3) {
                                    Text("\(String(rec.start_time.suffix(8))) → \(String(rec.end_time.suffix(8)))")
                                        .font(.subheadline.bold())
                                    Text("\(rec.record_type.uppercased()) · \(rec.file_size / 1024) KB")
                                        .font(.caption2).foregroundColor(.gray)
                                }
                                Spacer()
                                if activeRec?.id == rec.id {
                                    Image(systemName: "play.circle.fill").foregroundColor(.blue).font(.title3)
                                }
                            }
                        }
                    }
                    .listStyle(.plain)
                }
            }
            .navigationTitle("Xem lại")
            .navigationBarTitleDisplayMode(.inline)
            .task {
                if selectedDateStr.isEmpty { selectedDateStr = Self.todayIso() }
                if selectedCamId == 0, let first = api.cameras.first {
                    selectedCamId = first.id
                    await api.fetchCalendar(cameraId: first.id, month: monthStr)
                    await api.fetchRecordings(cameraId: first.id, date: selectedDateStr)
                }
            }
        }
    }

    private func shiftMonth(_ delta: Int) {
        calMonth += delta
        if calMonth < 1 { calMonth = 12; calYear -= 1 }
        if calMonth > 12 { calMonth = 1; calYear += 1 }
        Task { await api.fetchCalendar(cameraId: selectedCamId, month: monthStr) }
    }
}

// MARK: - 3. Motion Preview Gallery
struct MotionPreviewScreen: View {
    @EnvironmentObject var api: NVRClient

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(spacing: 12) {
                    ForEach(api.previews) { ev in
                        VStack(alignment: .leading, spacing: 8) {
                            if let imgURL = api.snapshotURL(ev.snapshot_path) {
                                AsyncImage(url: imgURL) { img in
                                    img.resizable().scaledToFill()
                                } placeholder: {
                                    Color.black.opacity(0.5)
                                }
                                .frame(height: 185).clipped().cornerRadius(8)
                            }
                            HStack {
                                Text(ev.camera_name ?? "Camera").bold()
                                Spacer()
                                Text(ev.timestamp).font(.caption).foregroundColor(.gray)
                            }
                            Text(ev.message).font(.subheadline).foregroundColor(.secondary)
                        }
                        .padding(12).background(Color(white: 0.11)).cornerRadius(12)
                    }
                }
                .padding()
            }
            .navigationTitle("Xem trước Chuyển động")
            .navigationBarTitleDisplayMode(.inline)
            .task { await api.fetchMotionPreviews() }
            .refreshable { await api.fetchMotionPreviews() }
        }
    }
}

// MARK: - 4. Events & Alarms
struct EventsScreen: View {
    @EnvironmentObject var api: NVRClient

    var body: some View {
        NavigationStack {
            List(api.events) { ev in
                VStack(alignment: .leading, spacing: 4) {
                    HStack {
                        Text(ev.camera_name ?? "SYSTEM").bold()
                        Spacer()
                        Text(ev.timestamp).font(.caption2).foregroundColor(.gray)
                    }
                    Text(ev.message).font(.subheadline)
                }
            }
            .navigationTitle("Sự kiện & Cảnh báo")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button("Xác nhận hết") { Task { await api.ackAllEvents() } }
                }
            }
            .task { await api.fetchEvents() }
            .refreshable { await api.fetchEvents() }
        }
    }
}

// MARK: - 5. Full Native Settings (Face ID, P2P, Disks, Record Config, AI, Camera Reboot)
struct SettingsScreen: View {
    @EnvironmentObject var api: NVRClient
    @State private var cfgCamId: Int = 0
    @State private var recMode: String = "continuous"
    @State private var recCodec: String = "copy"
    @State private var aiOn: Bool = true
    @State private var aiPerson: Bool = true
    @State private var aiVehicle: Bool = true
    @State private var aiAntiWind: Bool = true
    @State private var aiPreviewDays: Int = 7
    @State private var savedNote: String = ""

    var body: some View {
        NavigationStack {
            Form {
                Section("Bảo mật iPhone") {
                    Toggle("Đăng nhập bằng Face ID / Touch ID", isOn: $api.faceIDEnabled).tint(.green)
                }

                Section("Hệ thống NVR & P2P") {
                    if let s = api.sysInfo {
                        Text("OS: \(s.os)")
                        Text(String(format: "CPU: %.1f%% · RAM: %.1f%%", s.cpu_percent, s.ram_percent))
                        Text("FFmpeg: \(s.ffmpeg_available ? "✓ Sẵn sàng" : "⚠ Chưa có")")
                    }
                    Text("Giao thức: \(api.useP2P ? "P2P (SN: \(api.p2pSN))" : "LAN trực tiếp")")
                    if api.useP2P {
                        Text("P2P Signaling: \(api.p2pConnected ? "● Online" : "○ Offline")")
                            .foregroundColor(api.p2pConnected ? .green : .orange)
                    }
                }

                Section("Ổ cứng Hệ thống (\(api.disks.count))") {
                    ForEach(api.disks) { d in
                        VStack(alignment: .leading, spacing: 4) {
                            Text("\(d.device) (\(d.fstype))").font(.subheadline.bold())
                            Text("\(d.mountpoint) · \(d.used_human) / \(d.total_human) (\(String(format: "%.0f%%", d.percent)))")
                                .font(.caption2).foregroundColor(.gray)
                        }
                    }
                }

                Section("Cấu hình Ghi hình & Nén") {
                    Picker("Chọn Camera", selection: $cfgCamId) {
                        ForEach(api.cameras) { c in Text("CH\(c.channel) \(c.name)").tag(c.id) }
                    }
                    Picker("Chế độ ghi", selection: $recMode) {
                        Text("Liên tục").tag("continuous")
                        Text("Chuyển động").tag("motion")
                        Text("Thủ công").tag("manual")
                        Text("Tắt ghi").tag("off")
                    }
                    Picker("Chuẩn nén", selection: $recCodec) {
                        Text("Copy gốc (Nhẹ CPU)").tag("copy")
                        Text("H.265 (Tiết kiệm 50%)").tag("h265")
                        Text("H.264 (Chuẩn)").tag("h264")
                    }
                    Button("Lưu cấu hình ghi hình") {
                        Task {
                            await api.saveRecordConfig(cameraId: cfgCamId, mode: recMode, codec: recCodec, crf: 28)
                            savedNote = "Đã lưu cấu hình ghi hình"
                        }
                    }
                }

                Section("AI Phát hiện & Chống gió/ruồi muỗi") {
                    Toggle("Bật AI SMD Plus", isOn: $aiOn)
                    Toggle("Phát hiện Người (Person)", isOn: $aiPerson)
                    Toggle("Phát hiện Xe cộ (Vehicle)", isOn: $aiVehicle)
                    Toggle("Chống gió, lá cây & ruồi muỗi", isOn: $aiAntiWind)
                    Stepper("Lưu xem trước: \(aiPreviewDays) ngày", value: $aiPreviewDays, in: 1...60)
                    Button("Lưu cấu hình AI") {
                        Task {
                            await api.saveAIConfig(cameraId: cfgCamId, enabled: aiOn, person: aiPerson, vehicle: aiVehicle, antiWind: aiAntiWind, previewDays: aiPreviewDays)
                            savedNote = "Đã lưu cấu hình AI"
                        }
                    }
                }

                if !savedNote.isEmpty {
                    Section { Text("✓ \(savedNote)").foregroundColor(.green).font(.caption) }
                }

                Section("Quản lý Camera (\(api.cameras.count))") {
                    ForEach(api.cameras) { cam in
                        HStack {
                            VStack(alignment: .leading) {
                                Text("CH\(cam.channel) · \(cam.name)").font(.subheadline.bold())
                                Text("\(cam.protocolType) · \(cam.record_mode)").font(.caption2).foregroundColor(.gray)
                            }
                            Spacer()
                            Button("Khởi động lại") { Task { await api.rebootCamera(cameraId: cam.id) } }
                                .buttonStyle(.bordered).font(.caption2)
                        }
                    }
                }

                Section {
                    Button("Đăng xuất", role: .destructive) { api.logout() }
                }
            }
            .navigationTitle("Cài đặt NVR")
            .navigationBarTitleDisplayMode(.inline)
            .task {
                await api.fetchSystemAndDisks()
                if cfgCamId == 0, let first = api.cameras.first { cfgCamId = first.id }
            }
        }
    }
}
