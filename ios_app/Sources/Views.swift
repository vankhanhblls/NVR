import SwiftUI
import WebKit

struct MJPEGWebView: UIViewRepresentable {
    let url: URL?

    func makeUIView(context: Context) -> WKWebView {
        let wv = WKWebView()
        wv.isOpaque = false
        wv.backgroundColor = .black
        wv.scrollView.isScrollEnabled = false
        return wv
    }

    func updateUIView(_ uiView: WKWebView, context: Context) {
        guard let url = url else { return }
        let html = """
        <html><body style="margin:0;padding:0;background:#000;display:flex;align-items:center;justify-content:center;height:100vh;overflow:hidden;">
        <img src="\(url.absoluteString)" style="width:100%;height:100%;object-fit:contain;" />
        </body></html>
        """
        uiView.loadHTMLString(html, baseURL: url)
    }
}

struct LoginView: View {
    @EnvironmentObject var api: NVRClient
    @State private var user: String = "admin"
    @State private var pass: String = "admin123"
    @State private var showPass: Bool = false
    @State private var loading: Bool = false

    var body: some View {
        ZStack {
            Color(red: 0.05, green: 0.07, blue: 0.1).ignoresSafeArea()
            VStack(spacing: 16) {
                HStack(spacing: 8) {
                    Text("NVR")
                        .font(.headline.bold())
                        .padding(.horizontal, 10).padding(.vertical, 4)
                        .background(Color.red).cornerRadius(4)
                    Text("PRO MOBILE")
                        .font(.title2.bold())
                }
                .foregroundColor(.white)

                VStack(alignment: .leading, spacing: 10) {
                    Toggle("Kết nối qua giao thức P2P (SN / WebRTC)", isOn: $api.useP2P)
                        .tint(.blue)
                        .font(.subheadline)

                    Text("Máy chủ NVR / Signaling").font(.caption).foregroundColor(.gray)
                    TextField("http://192.168.1.100:8000", text: $api.serverURL)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .padding(10).background(Color(white: 0.12)).cornerRadius(6)

                    if api.useP2P {
                        Text("Số Serial NVR (P2P SN)").font(.caption).foregroundColor(.gray)
                        TextField("NVR-PY-XXXXXXXX", text: $api.p2pSN)
                            .textInputAutocapitalization(.characters)
                            .autocorrectionDisabled()
                            .padding(10).background(Color(white: 0.12)).cornerRadius(6)
                    }

                    Text("Tài khoản").font(.caption).foregroundColor(.gray)
                    TextField("admin", text: $user)
                        .textInputAutocapitalization(.never)
                        .autocorrectionDisabled()
                        .padding(10).background(Color(white: 0.12)).cornerRadius(6)

                    Text("Mật khẩu").font(.caption).foregroundColor(.gray)
                    HStack {
                        if showPass {
                            TextField("Mật khẩu", text: $pass)
                        } else {
                            SecureField("Mật khẩu", text: $pass)
                        }
                        Button(action: { showPass.toggle() }) {
                            Image(systemName: showPass ? "eye.slash" : "eye")
                                .foregroundColor(.gray)
                        }
                    }
                    .padding(10).background(Color(white: 0.12)).cornerRadius(6)
                }

                if !api.errorMessage.isEmpty {
                    Text(api.errorMessage).foregroundColor(.red).font(.caption)
                }

                Button(action: {
                    loading = true
                    Task {
                        await api.login(user: user, pass: pass)
                        loading = false
                    }
                }) {
                    Text(loading ? "Đang kết nối..." : "Đăng nhập NVR")
                        .bold().frame(maxWidth: .infinity).padding(12)
                        .background(Color.blue).foregroundColor(.white).cornerRadius(8)
                }
                .disabled(loading)
            }
            .padding(24)
        }
    }
}

struct MainTabView: View {
    @EnvironmentObject var api: NVRClient

    var body: some View {
        TabView {
            LiveViewScreen()
                .tabItem { Label("Trực tiếp", systemImage: "video.fill") }
            MotionPreviewScreen()
                .tabItem { Label("Xem trước CĐ", systemImage: "figure.walk.motion") }
            EventsScreen()
                .tabItem { Label("Sự kiện", systemImage: "bell.fill") }
            SettingsScreen()
                .tabItem { Label("Cài đặt", systemImage: "gearshape.fill") }
        }
        .task {
            await api.fetchCameras()
        }
    }
}

struct LiveViewScreen: View {
    @EnvironmentObject var api: NVRClient
    @State private var selectedCam: NVRCamera?
    @State private var columnsCount: Int = 2

    var body: some View {
        NavigationStack {
            VStack(spacing: 8) {
                if api.cameras.isEmpty {
                    Text("Chưa có camera nào. Thêm camera trên Web NVR rồi kéo để làm mới.")
                        .foregroundColor(.gray).padding()
                } else {
                    let cols = Array(repeating: GridItem(.flexible(), spacing: 4), count: columnsCount)
                    ScrollView {
                        LazyVGrid(columns: cols, spacing: 4) {
                            ForEach(api.cameras.filter { $0.enabled == 1 }) { cam in
                                ZStack(alignment: .topLeading) {
                                    MJPEGWebView(url: api.liveStreamURL(cameraId: cam.id))
                                        .frame(height: columnsCount == 1 ? 260 : 140)
                                        .cornerRadius(6)
                                        .overlay(
                                            RoundedRectangle(cornerRadius: 6)
                                                .stroke(selectedCam?.id == cam.id ? Color.blue : Color.gray.opacity(0.3), lineWidth: 2)
                                        )
                                    HStack(spacing: 4) {
                                        Text("CH\(cam.channel) \(cam.name)")
                                            .font(.caption2.bold())
                                            .padding(.horizontal, 6).padding(.vertical, 2)
                                            .background(Color.black.opacity(0.7)).cornerRadius(4)
                                        if cam.is_recording == 1 {
                                            Text("● REC")
                                                .font(.caption2.bold())
                                                .padding(.horizontal, 5).padding(.vertical, 2)
                                                .background(Color.red.opacity(0.85)).cornerRadius(4)
                                        }
                                    }
                                    .padding(6)
                                }
                                .onTapGesture { selectedCam = cam }
                                .onTapGesture(count: 2) {
                                    selectedCam = cam
                                    columnsCount = (columnsCount == 1 ? 2 : 1)
                                }
                            }
                        }
                        .padding(6)
                    }

                    if let cam = selectedCam ?? api.cameras.first {
                        HStack(spacing: 12) {
                            Button("◀") { Task { await api.sendPTZ(cameraId: cam.id, action: "left") } }
                            Button("▲") { Task { await api.sendPTZ(cameraId: cam.id, action: "up") } }
                            Button("▼") { Task { await api.sendPTZ(cameraId: cam.id, action: "down") } }
                            Button("▶") { Task { await api.sendPTZ(cameraId: cam.id, action: "right") } }
                            Button("📷 Chụp") { Task { await api.takeSnapshot(cameraId: cam.id) } }
                        }
                        .buttonStyle(.bordered)
                        .padding(.bottom, 8)
                    }
                }
            }
            .navigationTitle("NVR Trực tiếp")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button(columnsCount == 1 ? "2x2" : "1x1") {
                        columnsCount = (columnsCount == 1 ? 2 : 1)
                    }
                }
                ToolbarItem(placement: .topBarLeading) {
                    Button(action: { Task { await api.fetchCameras() } }) {
                        Image(systemName: "arrow.clockwise")
                    }
                }
            }
        }
    }
}

struct MotionPreviewScreen: View {
    @EnvironmentObject var api: NVRClient

    var body: some View {
        NavigationStack {
            ScrollView {
                LazyVStack(spacing: 12) {
                    ForEach(api.previews) { ev in
                        VStack(alignment: .leading, spacing: 6) {
                            if let imgURL = api.snapshotURL(ev.snapshot_path) {
                                AsyncImage(url: imgURL) { img in
                                    img.resizable().scaledToFill()
                                } placeholder: {
                                    Color.black.opacity(0.5)
                                }
                                .frame(height: 180).clipped().cornerRadius(8)
                            }
                            HStack {
                                Text(ev.camera_name ?? "Camera").bold()
                                Spacer()
                                Text(ev.timestamp).font(.caption).foregroundColor(.gray)
                            }
                            Text(ev.message).font(.subheadline).foregroundColor(.secondary)
                        }
                        .padding(10)
                        .background(Color(white: 0.12)).cornerRadius(10)
                    }
                }
                .padding()
            }
            .navigationTitle("Xem trước Chuyển động")
            .task { await api.fetchMotionPreviews() }
            .refreshable { await api.fetchMotionPreviews() }
        }
    }
}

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
            .task { await api.fetchEvents() }
            .refreshable { await api.fetchEvents() }
        }
    }
}

struct SettingsScreen: View {
    @EnvironmentObject var api: NVRClient

    var body: some View {
        NavigationStack {
            Form {
                Section("Máy chủ NVR & P2P") {
                    Text("URL: \(api.cleanBaseURL)")
                    Text("Giao thức: \(api.useP2P ? "P2P (WebRTC/WS)" : "LAN trực tiếp")")
                    if api.useP2P {
                        Text("P2P SN: \(api.p2pSN.isEmpty ? "Chưa nhập" : api.p2pSN)")
                        Text("Trạng thái P2P: \(api.p2pConnected ? "● Online" : "○ Offline")")
                            .foregroundColor(api.p2pConnected ? .green : .orange)
                    }
                    Text("Tài khoản: \(api.username)")
                    Text("Tổng số camera: \(api.cameras.count)")
                }
                Section {
                    Button("Đăng xuất", role: .destructive) {
                        api.logout()
                    }
                }
            }
            .navigationTitle("Cài đặt")
        }
    }
}

