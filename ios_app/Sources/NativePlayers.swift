import AVFoundation
import LocalAuthentication
import SwiftUI
import UIKit

// MARK: - Face ID / Touch ID Biometric Authentication
enum BiometricAuth {
    static func biometricType() -> String {
        let ctx = LAContext()
        var err: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &err) else {
            return ""
        }
        switch ctx.biometryType {
        case .faceID: return "Face ID"
        case .touchID: return "Touch ID"
        default: return "Sinh trắc học"
        }
    }

    static func authenticate(reason: String = "Xác thực Face ID để truy cập NVR Pro") async -> Bool {
        let ctx = LAContext()
        var err: NSError?
        guard ctx.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &err) else {
            return false
        }
        return await withCheckedContinuation { cont in
            ctx.evaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, localizedReason: reason) { ok, _ in
                cont.resume(returning: ok)
            }
        }
    }
}

// MARK: - 100% Native MJPEG Stream Player (Zero WebView)
final class NativeMJPEGStream: NSObject, ObservableObject, URLSessionDataDelegate {
    @Published var frame: UIImage?
    @Published var isConnecting: Bool = false
    @Published var hasError: Bool = false

    private var session: URLSession?
    private var task: URLSessionDataTask?
    private var currentURL: URL?
    private var isStopped: Bool = false
    private var buffer = Data()
    private let soi = Data([0xFF, 0xD8])
    private let eoi = Data([0xFF, 0xD9])

    func start(url: URL?) {
        stop()
        guard let url = url else { return }
        self.currentURL = url
        self.isStopped = false
        connect(url: url)
    }

    private func connect(url: URL) {
        DispatchQueue.main.async {
            self.isConnecting = true
            self.hasError = false
        }
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 18
        cfg.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        let sess = URLSession(configuration: cfg, delegate: self, delegateQueue: nil)
        self.session = sess
        let t = sess.dataTask(with: url)
        self.task = t
        t.resume()
    }

    func stop() {
        isStopped = true
        task?.cancel()
        task = nil
        session?.invalidateAndCancel()
        session = nil
        buffer.removeAll(keepingCapacity: false)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        buffer.append(data)
        if buffer.count > 4_000_000 {
            buffer.removeAll(keepingCapacity: false)
            return
        }
        while let startRange = buffer.range(of: soi),
              let endRange = buffer.range(of: eoi, in: startRange.upperBound..<buffer.endIndex) {
            let jpgData = buffer.subdata(in: startRange.lowerBound..<endRange.upperBound)
            buffer.removeSubrange(buffer.startIndex..<endRange.upperBound)
            if let img = UIImage(data: jpgData) {
                DispatchQueue.main.async {
                    self.frame = img
                    self.isConnecting = false
                    self.hasError = false
                }
            }
        }
    }

    func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        if let err = error as NSError?, err.code == NSURLErrorCancelled { return }
        if isStopped { return }
        DispatchQueue.main.async {
            self.isConnecting = false
            self.hasError = true
        }
        // Auto-reconnect after 2.5s so live view self-heals on network/server hiccups
        DispatchQueue.global().asyncAfter(deadline: .now() + 2.5) { [weak self] in
            guard let self = self, !self.isStopped, let url = self.currentURL else { return }
            self.session?.invalidateAndCancel()
            self.buffer.removeAll(keepingCapacity: false)
            self.connect(url: url)
        }
    }
}

struct NativeMJPEGView: View {
    let url: URL?
    let reloadToken: Int
    var fillMode: Bool = false
    @StateObject private var stream = NativeMJPEGStream()

    var body: some View {
        ZStack {
            Color.black
            if let img = stream.frame {
                if fillMode {
                    Image(uiImage: img).resizable().scaledToFill()
                } else {
                    Image(uiImage: img).resizable().scaledToFit()
                }
            } else if stream.hasError {
                VStack(spacing: 6) {
                    Image(systemName: "video.slash.fill").foregroundColor(.red)
                    Text("Mất tín hiệu").font(.caption2).foregroundColor(.gray)
                }
            } else {
                ProgressView().tint(.blue)
            }
        }
        .clipped()
        .onAppear { stream.start(url: url) }
        .onDisappear { stream.stop() }
        .onChange(of: reloadToken) { _ in stream.start(url: url) }
    }
}

// MARK: - Custom AVPlayerLayer Surface (No Default AVKit VideoPlayer!)
final class PlayerSurfaceUIView: UIView {
    override static var layerClass: AnyClass { AVPlayerLayer.self }
    var playerLayer: AVPlayerLayer { layer as! AVPlayerLayer }
}

struct CustomAVPlayerSurface: UIViewRepresentable {
    let player: AVPlayer
    let fillMode: Bool

    func makeUIView(context: Context) -> PlayerSurfaceUIView {
        let v = PlayerSurfaceUIView()
        v.backgroundColor = .black
        v.playerLayer.player = player
        v.playerLayer.videoGravity = fillMode ? .resizeAspectFill : .resizeAspect
        return v
    }

    func updateUIView(_ uiView: PlayerSurfaceUIView, context: Context) {
        uiView.playerLayer.player = player
        uiView.playerLayer.videoGravity = fillMode ? .resizeAspectFill : .resizeAspect
    }
}

// MARK: - Custom Surveillance Video Player (Hardware H.265/H.264 + Custom HUD)
@MainActor
final class CustomVideoController: ObservableObject {
    let player = AVPlayer()
    @Published var isPlaying: Bool = false
    @Published var isMuted: Bool = false
    @Published var currentTime: Double = 0
    @Published var duration: Double = 1
    @Published var speed: Float = 1.0
    @Published var fillMode: Bool = false

    private var timeObserver: Any?

    func load(url: URL?) {
        cleanup()
        guard let url = url else { return }
        let item = AVPlayerItem(url: url)
        player.replaceCurrentItem(with: item)
        player.isMuted = isMuted
        player.play()
        player.rate = speed
        isPlaying = true

        let interval = CMTime(seconds: 0.25, preferredTimescale: 600)
        timeObserver = player.addPeriodicTimeObserver(forInterval: interval, queue: .main) { [weak self] t in
            guard let self = self else { return }
            self.currentTime = t.seconds.isFinite ? t.seconds : 0
            if let d = self.player.currentItem?.duration.seconds, d.isFinite, d > 0 {
                self.duration = d
            }
        }
    }

    func togglePlay() {
        if isPlaying {
            player.pause()
            isPlaying = false
        } else {
            player.play()
            player.rate = speed
            isPlaying = true
        }
    }

    func seek(to seconds: Double) {
        let clamped = max(0, min(duration, seconds))
        player.seek(to: CMTime(seconds: clamped, preferredTimescale: 600))
        currentTime = clamped
    }

    func step(by delta: Double) {
        seek(to: currentTime + delta)
    }

    func cycleSpeed() {
        let speeds: [Float] = [0.5, 1.0, 2.0, 4.0]
        if let idx = speeds.firstIndex(of: speed) {
            speed = speeds[(idx + 1) % speeds.count]
        } else {
            speed = 1.0
        }
        if isPlaying { player.rate = speed }
    }

    func toggleMute() {
        isMuted.toggle()
        player.isMuted = isMuted
    }

    func cleanup() {
        if let obs = timeObserver {
            player.removeTimeObserver(obs)
            timeObserver = nil
        }
        player.pause()
        isPlaying = false
        currentTime = 0
        duration = 1
    }
}

struct CustomHardwareVideoPlayer: View {
    let url: URL?
    @StateObject private var ctrl = CustomVideoController()
    @State private var showHUD: Bool = true

    private func fmt(_ sec: Double) -> String {
        let s = max(0, Int(sec))
        return String(format: "%02d:%02d", s / 60, s % 60)
    }

    var body: some View {
        ZStack {
            Color.black
            if url != nil {
                CustomAVPlayerSurface(player: ctrl.player, fillMode: ctrl.fillMode)
                    .onTapGesture { withAnimation(.easeInOut(duration: 0.2)) { showHUD.toggle() } }

                if showHUD {
                    VStack {
                        // Top HUD
                        HStack {
                            Text("H.265/H.264 HW")
                                .font(.caption2.bold())
                                .padding(.horizontal, 6).padding(.vertical, 3)
                                .background(Color.blue.opacity(0.8)).cornerRadius(4)
                            Spacer()
                            Button(action: { ctrl.fillMode.toggle() }) {
                                Image(systemName: ctrl.fillMode ? "arrow.down.right.and.arrow.up.left" : "arrow.up.left.and.arrow.down.right")
                                    .padding(6).background(Color.black.opacity(0.6)).clipShape(Circle())
                            }
                            Button(action: { ctrl.toggleMute() }) {
                                Image(systemName: ctrl.isMuted ? "speaker.slash.fill" : "speaker.wave.2.fill")
                                    .padding(6).background(Color.black.opacity(0.6)).clipShape(Circle())
                            }
                        }
                        .foregroundColor(.white)
                        .padding(8)

                        Spacer()

                        // Bottom Custom Scrubber & Controls
                        VStack(spacing: 6) {
                            Slider(
                                value: Binding(
                                    get: { ctrl.currentTime },
                                    set: { ctrl.seek(to: $0) }
                                ),
                                in: 0...max(1, ctrl.duration)
                            )
                            .tint(.blue)

                            HStack(spacing: 16) {
                                Text("\(fmt(ctrl.currentTime)) / \(fmt(ctrl.duration))")
                                    .font(.caption2.monospacedDigit())
                                    .foregroundColor(.white)
                                Spacer()
                                Button(action: { ctrl.step(by: -10) }) { Image(systemName: "gobackward.10") }
                                Button(action: { ctrl.togglePlay() }) {
                                    Image(systemName: ctrl.isPlaying ? "pause.fill" : "play.fill")
                                        .font(.title3)
                                }
                                Button(action: { ctrl.step(by: 10) }) { Image(systemName: "goforward.10") }
                                Button(action: { ctrl.cycleSpeed() }) {
                                    Text(String(format: "%.1fx", ctrl.speed))
                                        .font(.caption.bold())
                                        .padding(.horizontal, 6).padding(.vertical, 3)
                                        .background(Color.white.opacity(0.2)).cornerRadius(4)
                                }
                            }
                            .foregroundColor(.white)
                        }
                        .padding(10)
                        .background(LinearGradient(colors: [.clear, .black.opacity(0.85)], startPoint: .top, endPoint: .bottom))
                    }
                }
            } else {
                VStack(spacing: 8) {
                    Image(systemName: "film.stack").font(.title).foregroundColor(.gray)
                    Text("Chọn đoạn ghi hình để phát (Trình phát Custom H.265/H.264)")
                        .font(.caption).foregroundColor(.gray).multilineTextAlignment(.center)
                }
                .padding()
            }
        }
        .onAppear { ctrl.load(url: url) }
        .onChange(of: url) { newURL in ctrl.load(url: newURL) }
        .onDisappear { ctrl.cleanup() }
    }
}
