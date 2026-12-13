import AVKit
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
    private var buffer = Data()
    private let soi = Data([0xFF, 0xD8])
    private let eoi = Data([0xFF, 0xD9])

    func start(url: URL?) {
        stop()
        guard let url = url else { return }
        DispatchQueue.main.async {
            self.isConnecting = true
            self.hasError = false
        }
        let cfg = URLSessionConfiguration.default
        cfg.timeoutIntervalForRequest = 15
        cfg.requestCachePolicy = .reloadIgnoringLocalAndRemoteCacheData
        let sess = URLSession(configuration: cfg, delegate: self, delegateQueue: nil)
        self.session = sess
        let t = sess.dataTask(with: url)
        self.task = t
        t.resume()
    }

    func stop() {
        task?.cancel()
        task = nil
        session?.invalidateAndCancel()
        session = nil
        buffer.removeAll(keepingCapacity: false)
    }

    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        buffer.append(data)
        // Prevent unbounded memory growth
        if buffer.count > 2_000_000 {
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
        DispatchQueue.main.async {
            self.isConnecting = false
            self.hasError = true
        }
    }
}

struct NativeMJPEGView: View {
    let url: URL?
    let reloadToken: Int
    @StateObject private var stream = NativeMJPEGStream()

    var body: some View {
        ZStack {
            Color.black
            if let img = stream.frame {
                Image(uiImage: img)
                    .resizable()
                    .scaledToFit()
            } else if stream.hasError {
                VStack(spacing: 6) {
                    Image(systemName: "video.slash.fill").foregroundColor(.red)
                    Text("Mất tín hiệu").font(.caption2).foregroundColor(.gray)
                }
            } else {
                ProgressView().tint(.blue)
            }
        }
        .onAppear { stream.start(url: url) }
        .onDisappear { stream.stop() }
        .onChange(of: reloadToken) { _ in stream.start(url: url) }
    }
}

// MARK: - 100% Native Hardware H.265 (HEVC) / H.264 (AVC) AVPlayer
struct NativeHardwareVideoPlayer: View {
    let url: URL?
    @State private var player: AVPlayer?

    var body: some View {
        ZStack {
            Color.black
            if let player = player {
                VideoPlayer(player: player)
            } else {
                Text("Chọn đoạn video để phát (Giải mã phần cứng H.265/H.264)")
                    .font(.caption)
                    .foregroundColor(.gray)
                    .multilineTextAlignment(.center)
                    .padding()
            }
        }
        .onAppear { setupPlayer() }
        .onChange(of: url) { _ in setupPlayer() }
        .onDisappear {
            player?.pause()
            player = nil
        }
    }

    private func setupPlayer() {
        player?.pause()
        guard let url = url else {
            player = nil
            return
        }
        let p = AVPlayer(url: url)
        self.player = p
        p.play()
    }
}
